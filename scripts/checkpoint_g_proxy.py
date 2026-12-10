"""Disposable native nginx edge for owned loopback fixtures, never a deployment."""
import hashlib
import os
from pathlib import Path
import pwd
import re
import subprocess
import tempfile
from checkpoint_g_policy import WS_ROUTING

EDGE_API='http://127.0.0.1:8029'


def add_proxy_arguments(parser):
    parser.add_argument('--api-routing',choices=('shared','nginx'),default='shared')
    parser.add_argument('--nginx-bin',type=Path)
    parser.add_argument('--websocket-routing',choices=WS_ROUTING,default='round-robin')


def validate_proxy_arguments(parser,args):
    if args.websocket_routing=='room-hash' and args.api_routing!='nginx':
        parser.error('--websocket-routing room-hash requires --api-routing nginx')
    if args.api_routing=='nginx':
        if args.api_workers not in (4,8,10,16) or args.nginx_bin is None:
            parser.error('Owned nginx routing requires four/eight/ten/sixteen workers and explicit --nginx-bin')
        if not args.nginx_bin.is_absolute() or not args.nginx_bin.is_file() or not os.access(args.nginx_bin,os.X_OK):
            parser.error('Use an existing absolute executable nginx binary')
    elif args.nginx_bin is not None:parser.error('--nginx-bin requires --api-routing nginx')


class OwnedProxy:
    def __init__(self,binary,workers=4,*,websocket_routing='round-robin'):
        if websocket_routing not in WS_ROUTING:raise ValueError('Unknown WebSocket routing policy')
        self.websocket_routing=websocket_routing
        self.binary=Path(binary).resolve()
        if workers not in (4,8,10,16):raise ValueError('Owned edge experiment requires four/eight/ten/sixteen workers')
        self.workers=workers
        self.account=pwd.getpwnam('nobody')
        self.directory=Path(tempfile.mkdtemp(prefix='ma-soi-edge-'))
        os.chown(self.directory,self.account.pw_uid,self.account.pw_gid)
        self.config=self.directory/'nginx.conf'
        self.access=self.directory/'access.log'
        self.version=subprocess.run([str(self.binary),'-v'],capture_output=True,text=True,check=True).stderr.strip()
        servers='\n'.join('server 127.0.0.1:'+str(8031+i)+' max_fails=1 fail_timeout=1s;' for i in range(workers))
        ws_balance='hash $uri consistent;' if websocket_routing=='room-hash' else ''
        ws_methods='if ($request_method != GET) { return 405; }' if websocket_routing=='room-hash' else ''
        ws_retry=(f'proxy_next_upstream error timeout;\n            proxy_next_upstream_tries {workers};\n'
                  '            proxy_next_upstream_timeout 2s;' if websocket_routing=='room-hash' else 'proxy_next_upstream off;')
        common="""proxy_http_version 1.1;
            proxy_set_header Host $http_host;
            proxy_set_header Connection "";
            proxy_connect_timeout 1s;
            proxy_read_timeout 30s;
            proxy_buffering off;
            proxy_cache off;"""
        self.config.write_text(f"""daemon off;
master_process off;
worker_processes 1;
pid {self.directory}/nginx.pid;
lock_file {self.directory}/nginx.lock;
error_log /dev/null crit;
events {{ worker_connections 4096; }}
http {{
    client_body_temp_path {self.directory}/body;
    proxy_temp_path {self.directory}/proxy;
    fastcgi_temp_path {self.directory}/fastcgi;
    scgi_temp_path {self.directory}/scgi;
    uwsgi_temp_path {self.directory}/uwsgi;
    log_format audit '$request_method|$status|$upstream_status|$upstream_addr';
    access_log {self.access} audit;
    client_max_body_size 2m;
    upstream owned_http {{ least_conn; {servers} keepalive 100; keepalive_timeout 4s; }}
    upstream owned_ws {{ {ws_balance} {servers} }}
    server {{
        listen 127.0.0.1:8029;
        server_name localhost;
        {common}
        location / {{ return 404; }}
        location ~ ^/api/(v2/)?rooms/[^/]+/live$ {{
            {ws_methods}
            proxy_pass http://owned_ws;
            proxy_set_header Host $http_host;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_read_timeout 3600s;
            {ws_retry}
        }}
        location /api/ {{
            error_page 418 = @owned_read;
            if ($request_method ~ ^(GET|HEAD)$) {{ return 418; }}
            proxy_pass http://owned_http;
            proxy_next_upstream off;
        }}
        location @owned_read {{
            proxy_pass http://owned_http;
            proxy_next_upstream error timeout;
            proxy_next_upstream_tries {workers};
            proxy_next_upstream_timeout 2s;
        }}
    }}
}}
""")
        self.config.chmod(0o644)
        self.expected_config_sha256=hashlib.sha256(self.config.read_bytes()).hexdigest()

    def verify_config(self):
        actual=hashlib.sha256(self.config.read_bytes()).hexdigest()
        if actual!=self.expected_config_sha256:raise ValueError('Owned proxy config changed outside its declared policy')
        return actual

    def launch_kwargs(self):
        # Drop privileges even when the test parent runs as root. Do not pass
        # session/cursor/DB/Redis credentials to the proxy environment.
        kwargs={'cwd':'/tmp','env':{'PATH':'/usr/bin:/bin','LANG':'C'},'start_new_session':True}
        if os.getuid()==0:kwargs.update(user=self.account.pw_uid,group=self.account.pw_gid,extra_groups=[])
        elif os.getuid()!=self.account.pw_uid:
            raise ValueError('Owned proxy must run as nobody (or be launched by root to drop privileges)')
        return kwargs

    def verify_process(self,pid):
        status=Path('/proc/'+str(pid)+'/status').read_text()
        uids=next(row.split()[1:] for row in status.splitlines() if row.startswith('Uid:'))
        assert all(int(uid)==self.account.pw_uid for uid in uids),'Proxy did not drop privileges'
        assert not Path('/proc/'+str(pid)+'/task/'+str(pid)+'/children').read_text().strip(),'Proxy started unsampled children'
        self.actual_process={'pid':pid,'verified_uid':self.account.pw_uid,'children':[]}

    def argv(self):
        self.verify_config()
        return [str(self.binary),'-p',str(self.directory)+'/', '-c',str(self.config)]

    def report(self):
        actual_config=self.verify_config()
        methods={};statuses={};upstreams={};retries=0;mutation_retries=0;rows=0;ws_retries=0
        if self.access.exists():
            for line in self.access.read_text().splitlines():
                method,status,upstatus,address=line.split('|')
                if not re.fullmatch('[A-Z]+',method) or not re.fullmatch('[0-9]{3}',status):raise ValueError('Invalid edge audit row')
                methods[method]=methods.get(method,0)+1;statuses[status]=statuses.get(status,0)+1;rows+=1
                addresses=re.findall(r'127[.]0[.]0[.]1:[0-9]+',address)
                if not set(addresses)<={f'127.0.0.1:{8031+i}' for i in range(self.workers)}:
                    raise ValueError('Unexpected edge upstream address')
                for target in addresses:upstreams[target]=upstreams.get(target,0)+1
                if len(addresses)>1:
                    retries+=1
                    if method=='GET' and status=='101':ws_retries+=1
                    if method not in ('GET','HEAD'):mutation_retries+=1
        return {'routing':'nginx','front_url':EDGE_API,'version':self.version,
            'websocket_routing':self.websocket_routing,
            'websocket_allowed_methods':['GET'] if self.websocket_routing=='room-hash' else 'backend',
            'websocket_retry_policy':(f'GET handshake error/timeout, <={self.workers}tries and <=2s; none after101'
                if self.websocket_routing=='room-hash' else 'off'),
            'successful_WS_upgrades_with_retry':ws_retries,
            'binary_sha256':hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            'config_sha256':actual_config,'expected_config_sha256':self.expected_config_sha256,
            'actual_process':getattr(self,'actual_process',None),'single_process':True,'uid':self.account.pw_uid,'directory':str(self.directory),
            'methods':methods,'statuses':statuses,'requests':rows,'upstream_attempts':upstreams,
            'read_requests_with_retry':retries,'mutation_requests_with_retry':mutation_retries,
            'access_log_fields':['method','status','upstream_status','upstream_address'],
            'mutation_retry_policy':'off','upstream_workers':self.workers,'read_retry_policy':f'error/timeout, <={self.workers}tries and <=2s',
            'limits':['No URI/query/header/body logged; errors disabled to avoid cursor/session leakage.',
                'Test binary and routing are explicit; not a production nginx release recommendation.']}
