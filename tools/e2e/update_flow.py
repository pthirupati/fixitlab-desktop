import json, os, re, shutil, subprocess, sys, tempfile, time, threading, hashlib, http.server, socketserver, functools, urllib.request
sys.path.insert(0,''+os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))+'/backend')
REPO=''+os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))+''; ROOT=REPO+'/backend'
work=tempfile.mkdtemp(prefix='fxl-upd-'); web=work+'/web'; os.makedirs(web); src=work+'/src'
# a brand-new scenario that is not in the shipped catalog
base=REPO+'/scenarios/ai-infra/academy-ai-infra-001-learn-maas'
newslug='e2e-new-scenario-from-update'
dst=f'{src}/ai-infra/{newslug}'; shutil.copytree(base,dst)
y=open(dst+'/scenario.yaml').read()
y=re.sub(r'^slug: .*$','slug: '+newslug,y,flags=re.M); y=re.sub(r"^title: .*$","title: 'E2E scenario delivered by an update'",y,flags=re.M)
open(dst+'/scenario.yaml','w').write(y)
subprocess.check_call([sys.executable,REPO+'/tools/release/make_pack.py','--id','e2e-pack','--version','2026.12.1','--title','E2E pack','--src',src,'--out',web,'--url','https://example.invalid/e2e-pack-2026.12.1.zip'],stdout=open(work+'/pack.json','w'))
entry=json.loads(re.search(r'\{.*\}',open(work+'/pack.json').read(),re.S).group(0))
entry['url']='http://127.0.0.1:8978/e2e-pack-2026.12.1.zip'
# signed with a throwaway key that only an unpackaged engine in test mode accepts
sys.path.insert(0,REPO+'/tools/release')
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import base64, sign_manifest
key=Ed25519PrivateKey.generate()
pub=base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
json.dump(sign_manifest.sign({'schema':1,'min_app_version':'0.1.0','app':{'version':'0.1.0'},'packs':[entry]},key),open(web+'/manifest.json','w'))
H=functools.partial(http.server.SimpleHTTPRequestHandler,directory=web)
class Q(H.func):
    def log_message(self,*a): pass
srv=socketserver.TCPServer(('127.0.0.1',8978),functools.partial(Q,directory=web)); threading.Thread(target=srv.serve_forever,daemon=True).start()
data=work+'/data'
env=dict(os.environ,FIXITLAB_DATA_DIR=data,FIXITLAB_PORT='8979',FIXITLAB_CATALOG_DB=REPO+'/build/catalog/catalog.sqlite3.gz',FIXITLAB_UPDATE_URL='http://127.0.0.1:8978/manifest.json',FIXITLAB_ALLOW_INSECURE_TEST_URLS='1',FIXITLAB_TEST_PUBLIC_KEY=pub)
def start():
    p=subprocess.Popen([ROOT+'/.venv/bin/python','-m','desktop.run_server'],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    for line in p.stdout:
        m=re.search(r'FIXITLAB_READY port=(\d+)',line)
        if m: port=int(m.group(1));break
    for _ in range(60):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/desktop/status/',timeout=3).read();break
        except Exception: time.sleep(1)
    return p,port
def call(port,m,path,body=None,tok=None):
    r=urllib.request.Request(f'http://127.0.0.1:{port}{path}',method=m,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json',**({'Authorization':'Bearer '+tok} if tok else {})})
    try:
        with urllib.request.urlopen(r,timeout=120) as x: return x.status,json.loads(x.read() or b'null')
    except urllib.error.HTTPError as e: return e.code,e.read()[:300]
p,port=start(); tok=call(port,'POST','/api/desktop/session/')[1]['access']
print('before update:',call(port,'GET',f'/api/scenarios/{newslug}/',tok=tok)[0])
s,u=call(port,'POST','/api/desktop/updates/'); print('check',s,[ (x['id'],x['update_available']) for x in u.get('packs',[])], u.get('error'))
s,j=call(port,'POST','/api/desktop/updates/install-pack/',{'id':'e2e-pack'}); print('install',s,str(j)[:120])
jid=j.get('job_id') or j.get('id')
for _ in range(120):
    s,jj=call(port,'GET',f'/api/desktop/jobs/{jid}/'); 
    if jj.get('state') in ('done','error'): break
    time.sleep(1)
print('job',jj.get('state'),jj.get('error'))
r1=call(port,'GET',f'/api/scenarios/{newslug}/',tok=tok); print('after update:',r1[0],str(r1[1])[:80])
p.terminate(); p.wait(20); p,port=start(); tok=call(port,'POST','/api/desktop/session/')[1]['access']
r2=call(port,'GET',f'/api/scenarios/{newslug}/',tok=tok); print('after restart:',r2[0])
s,u=call(port,'POST','/api/desktop/updates/'); print('second check pack update_available:',[x['update_available'] for x in u.get('packs',[])])
p.terminate(); srv.shutdown()
ok=r1[0]==200 and r2[0]==200
print('UPDATE FLOW','OK' if ok else 'FAILED'); sys.exit(0 if ok else 1)
