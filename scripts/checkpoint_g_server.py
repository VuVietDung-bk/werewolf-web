"""Run one owned Uvicorn worker on a shared listener plus a pinned test listener."""
import argparse
import asyncio
import json
import os
import re
import socket
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from checkpoint_g_shutdown import POLICY, capture_slow_shutdown


class OwnedServer(uvicorn.Server):
    """Observe shutdown without cancelling ASGI work or shortening its drain."""
    async def shutdown(self, sockets=None):
        directory = Path(os.environ['CHECKPOINT_G_OWNED_DIR'])
        monitor = asyncio.create_task(capture_slow_shutdown(directory, self))
        try:
            await super().shutdown(sockets)
        finally:
            monitor.cancel()
            diagnostic = (await asyncio.gather(monitor, return_exceptions=True))[0]
        lifespan = self.lifespan
        marker = {'pid': os.getpid(), 'policy': POLICY, 'forced_exit': self.force_exit,
                  'remaining_asgi_tasks': len(self.server_state.tasks),
                  'shutdown_task_capture_error': type(diagnostic).__name__ if isinstance(diagnostic, Exception) else None,
                  'shutdown_complete': (not self.force_exit and lifespan.shutdown_event.is_set()
                                        and not lifespan.shutdown_failed and not lifespan.error_occurred)}
        with (directory / ('api-shutdown-' + str(os.getpid()) + '.json')).open('x') as sink:
            json.dump(marker, sink)
            sink.write('\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shared-fd',type=int,required=True)
    parser.add_argument('--control-fd',type=int,required=True)
    parser.add_argument('--index',type=int,choices=tuple(range(1,17)),required=True)
    args=parser.parse_args()
    token=os.environ.get('CHECKPOINT_G_LOAD_RUN_ID','');db=urlsplit(os.environ.get('DATABASE_URL',''))
    directory=Path(os.environ.get('CHECKPOINT_G_OWNED_DIR',''))
    if (not re.fullmatch('[0-9a-f]{12}',token) or db.hostname not in ('localhost','127.0.0.1')
        or db.port!=55432 or db.path!='/ma_soi_load_g_'+token or directory.parent!=Path('/tmp')
        or not directory.name.startswith('ma-soi-g-load-')):
        parser.error('Only the owned checkpoint-G fixture may launch this worker')
    listeners=[]
    try:
        for fd,port in ((args.shared_fd,8028),(args.control_fd,8030+args.index)):
            if fd<3:parser.error('Expected an inherited listener descriptor')
            listener=socket.fromfd(fd,socket.AF_INET,socket.SOCK_STREAM)
            os.close(fd)
            listeners.append(listener)
            if listener.getsockname()!=('127.0.0.1',port) or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN):
                parser.error('Unexpected listener; refusing to serve')
            listener.setblocking(False)
        config=uvicorn.Config('checkpoint_g_diagnostics:owned_app',factory=True,
            host='127.0.0.1',port=8028,workers=1,ws='websockets-sansio',access_log=False)
        OwnedServer(config).run(sockets=listeners)
    finally:
        for listener in listeners:listener.close()


if __name__=='__main__':main()
