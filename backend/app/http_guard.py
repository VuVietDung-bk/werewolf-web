"""HTTP origin/header/metrics guard without an extra response-stream task bridge."""
from time import perf_counter

from starlette.datastructures import Headers, MutableHeaders, URL
from starlette.responses import Response, JSONResponse
from starlette.exceptions import HTTPException


class RequestGuardMiddleware:
    def __init__(self, app, *, origin_check, metrics, logger, timer=perf_counter):
        self.app = app
        self.origin_check = origin_check
        self.metrics = metrics
        self.logger = logger
        self.timer = timer

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        start = self.timer()
        path = URL(scope=scope).path
        method = scope['method']
        status = 500
        recorded = False
        started = False
        complete = False
        downstream_error = None

        def record():
            nonlocal recorded
            if recorded:
                return
            recorded = True
            if path == '/internal/metrics':
                return
            route = scope.get('route')
            template = getattr(route, 'path', 'unmatched')
            self.metrics.record(method, template, status, self.timer() - start)
            log = self.logger.error if status >= 500 else self.logger.warning if status >= 400 else self.logger.debug
            log('HTTP %s %s %d', method, template, status)

        async def guarded_send(message):
            nonlocal status, started, complete, downstream_error
            if message['type'] == 'http.response.start':
                # Preserve upstream Response objects, duplicate Set-Cookie and
                # explicit header overrides. Only this outgoing list is changed.
                message = {**message, 'headers': list(message.get('headers', []))}
                headers = MutableHeaders(scope=message)
                headers.setdefault('X-Content-Type-Options', 'nosniff')
                headers.setdefault('Referrer-Policy', 'no-referrer')
                if path.startswith('/api/'):
                    headers.setdefault('Cache-Control', 'no-store')
                status = message['status']
                # Same headers-ready observation as the former call_next guard;
                # stream duration/errors after headers do not rewrite this metric.
                record()
            try:
                await send(message)
            except BaseException as error:
                downstream_error = error
                raise
            if message['type'] == 'http.response.start':
                started = True
            if message['type'] == 'http.response.pathsend' or (
                    message['type'] == 'http.response.body' and not message.get('more_body', False)):
                complete = True

        original_receive=receive
        body_limit=None
        if path.startswith('/api/role-library/') and method in {'POST','PUT','PATCH','DELETE'}:
            body_limit=(34 if path=='/api/role-library/imports/preview' else 1 if path=='/api/role-library/icons' else 2)*1024*1024
        received=0
        async def bounded_receive():
            nonlocal received
            message=await original_receive()
            if message['type']=='http.request':
                received+=len(message.get('body',b''))
                if body_limit is not None and received>body_limit:
                    raise HTTPException(413,'Nội dung thư viện vượt giới hạn kích thước')
            return message

        try:
            if method not in {'GET', 'HEAD', 'OPTIONS'} and not self.origin_check(Headers(scope=scope).get('origin')):
                await Response(status_code=403, content='Origin không được phép')(scope, receive, guarded_send)
            else:
                length=Headers(scope=scope).get('content-length')
                if body_limit is not None and length and length.isdecimal() and (len(length)>20 or int(length)>body_limit):
                    await JSONResponse({'detail':'Nội dung thư viện vượt giới hạn kích thước'},status_code=413)(scope,receive,guarded_send)
                else:
                    await self.app(scope, bounded_receive if body_limit else receive, guarded_send)
            if downstream_error is not None:
                raise downstream_error
        except BaseException as error:
            if downstream_error is not None:
                # StreamingResponse can wrap a failed socket send; retain the
                # original send failure, as the old outer response bridge did.
                raise downstream_error
            if started and not complete and isinstance(error, Exception):
                # Match the old bridge on application errors after headers:
                # close the body, then propagate the original exception. Do
                # not complete caller cancellation or a failed downstream send.
                await guarded_send({'type': 'http.response.body', 'body': b'', 'more_body': False})
            raise
        finally:
            # Exception/cancellation before response.start is recorded as500,
            # propagated unchanged, and never logged a second time after headers.
            record()
