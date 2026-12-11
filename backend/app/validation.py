"""Validation errors never echo untrusted text or non-UTF-8 JSON values."""

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def safe_text(value):
    return value.encode('utf-8', 'backslashreplace').decode() if isinstance(value, str) else value


async def validation_error_response(request, error: RequestValidationError):
    # Keep FastAPI's detail array/loc/msg/type contract without echoing entire
    # private documents or invalid surrogate input into the response encoder.
    details = [
        {
            'loc': [safe_text(value) for value in item['loc']],
            'msg': safe_text(item['msg']),
            'type': item['type'],
        }
        for item in error.errors()
    ]
    return JSONResponse({'detail': details}, status_code=422)
