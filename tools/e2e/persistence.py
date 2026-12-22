"""Start the desktop backend from source, write data, kill it, restart, verify it is all still there."""
import json, os, re, subprocess, sys, tempfile, time, urllib.request, uuid
ROOT=''+os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))+'/backend'
data=tempfile.mkdtemp(prefix='fxl-e2e-')
env=dict(os.environ,FIXITLAB_CATALOG_DB=''+os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))+'/build/catalog/catalog.sqlite3.gz',FIXITLAB_DATA_DIR=data,FIXITLAB_PORT='8977',DJANGO_SETTINGS_MODULE='config.settings_desktop')
def start():
    p=subprocess.Popen([ROOT+'/.venv/bin/python','-m','desktop.run_server'],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    port=None;t=time.time();buf=[]
    while time.time()-t<240:
        line=p.stdout.readline()
        if not line: break
        buf.append(line)
        m=re.search(r'FIXITLAB_READY port=(\d+)',line)
        if m: port=int(m.group(1));break
    assert port,'no ready line:\n'+''.join(buf[-20:])
    for _ in range(60):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/api/desktop/status/',timeout=3).read();break
        except Exception: time.sleep(1)
    return p,port
def call(port,method,path,body=None,tok=None):
    req=urllib.request.Request(f'http://127.0.0.1:{port}{path}',method=method,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json',**({'Authorization':'Bearer '+tok} if tok else {})})
    try:
        with urllib.request.urlopen(req,timeout=60) as r: return r.status,json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e: return e.code,e.read()[:300]
def stop(p):
    p.terminate()
    try: p.wait(15)
    except Exception: p.kill()
p,port=start()
s,sess=call(port,'POST','/api/desktop/session/'); assert s==200,sess
tok=sess['access']
st,sl=call(port,'GET','/api/scenarios/?page_size=3',tok=tok); print('scenarios list',st, (list(sl)[:3] if isinstance(sl,dict) else type(sl)))
slug=None
if st==200:
    rows=sl.get('results',sl) if isinstance(sl,dict) else sl
    slug=rows[0]['slug']; print('first slug',slug)
b=call(port,'PUT',f'/api/account/bookmarks/{slug}/',{},tok); print('bookmark',b[0])
nid=str(uuid.uuid4())
n=call(port,'PUT',f'/api/account/notes/{nid}/',{'scenario_slug':slug,'body':'remember me','client_ts':time.time()},tok); print('note',n)
stop(p); print('--- backend stopped; restarting ---')
p,port=start()
s,sess=call(port,'POST','/api/desktop/session/'); tok=sess['access']
bm=call(port,'GET','/api/account/bookmarks/',tok=tok); print('bookmarks after restart',bm[1])
nt=call(port,'GET','/api/account/notes/',tok=tok); print('notes after restart',str(nt[1])[:200])
pf=call(port,'GET','/api/account/preferences/',tok=tok); print('prefs after restart',str(pf[1])[:200])
ok=slug in json.dumps(bm[1]) and 'remember me' in json.dumps(nt[1])
stop(p); print('PERSISTENCE', 'OK' if ok else 'FAILED'); sys.exit(0 if ok else 1)
