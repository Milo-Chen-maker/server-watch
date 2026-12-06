"""Real HTTP/CUDA tests against the isolated 26-server preview. No production jobs are signalled."""
import concurrent.futures
import csv
import ctypes
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT=Path('/data/czy/server-watch-gpu-mail-test')
BASE='http://127.0.0.1:3031'
CREATED=[]
RESULTS=[]
TOKEN=''

def fixture():
    # Every fixture self-exits within 90 seconds even if the test runner dies.
    cuda=ctypes.CDLL('libcuda.so.1');contexts=[]
    def call(name,*args):
        code=getattr(cuda,name)(*args)
        if code:raise RuntimeError('CUDA status '+str(code))
    signal.signal(signal.SIGTERM,signal.SIG_IGN if '--ignore-term' in sys.argv else lambda *_:sys.exit(0))
    try:
        call('cuInit',0)
        for index in range(int(sys.argv[2])):
            device=ctypes.c_int();ctx=ctypes.c_void_p();ptr=ctypes.c_uint64()
            call('cuDeviceGet',ctypes.byref(device),index)
            call('cuCtxCreate_v2',ctypes.byref(ctx),0,device);contexts.append(ctx)
            free=ctypes.c_size_t();total=ctypes.c_size_t();call('cuMemGetInfo_v2',ctypes.byref(free),ctypes.byref(total))
            if free.value<1024**3:raise RuntimeError('Insufficient headroom for test')
            call('cuMemAlloc_v2',ctypes.byref(ptr),ctypes.c_size_t(64*1024**2))
            call('cuMemsetD8_v2',ptr,0,ctypes.c_size_t(64*1024**2));call('cuCtxSynchronize')
        print(json.dumps({'ready':True,'pid':os.getpid()}),flush=True)
        end=time.monotonic()+90
        while time.monotonic()<end:time.sleep(.25)
    finally:
        for ctx in reversed(contexts):cuda.cuCtxDestroy_v2(ctx)

def api(body=None,path='/api/operations',token=True):
    headers={'Content-Type':'application/json'}
    if token:headers['Authorization']='Bearer '+TOKEN
    req=urllib.request.Request(BASE+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=45) as response:return response.status,json.load(response)
    except urllib.error.HTTPError as e:return e.code,json.load(e)

def ok(body):
    code,data=api(body)
    assert code==200,(code,data)
    return data

def state():return ok({'action':'state'})

def current(key):return next(h for h in state()['holds'] if h['id']==key)

def wait_status(key,statuses,seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        h=current(key)
        if h['status'] in statuses:return h
        time.sleep(.25)
    raise AssertionError(h)

def allocations(pid):
    text=subprocess.check_output(['nvidia-smi','--query-compute-apps=gpu_uuid,pid,used_memory','--format=csv,noheader,nounits'],text=True)
    return [{'gpu':row[0].strip(),'pid':int(row[1]),'memoryMiB':float(row[2])} for row in csv.reader(io.StringIO(text)) if int(row[1])==pid]

def request_hold(gpu,seconds=60):
    key=str(uuid.uuid4());CREATED.append(key)
    return {'action':'hold','requestId':key,'gpuUuid':gpu['uuid'],'memoryGiB':.0625,'seconds':seconds,'note':'live-http-test '+RUN_ID}

def release(key):
    h=current(key)
    if h['status']=='starting':h=wait_status(key,{'running','failed','expired'})
    if h['status']=='running':ok({'action':'release','id':key})
    return wait_status(key,{'released','failed','expired'})

def run(name,fn):
    started=time.monotonic()
    try:
        details=fn();RESULTS.append({'name':name,'status':'passed','seconds':round(time.monotonic()-started,2),'details':details})
        print('PASS '+name,flush=True)
    except Exception as e:
        RESULTS.append({'name':name,'status':'failed','error':str(e)});raise

def main():
    global TOKEN,RUN_ID
    RUN_ID=str(uuid.uuid4())
    assert ROOT.is_dir()
    env=dict(line.split('=',1) for line in (ROOT/'preview.env').read_text().splitlines())
    assert env['SERVER_WATCH_DATA_DIR']==str(ROOT/'data') and env['PORT']=='3031'
    TOKEN=env['SERVER_WATCH_ADMIN_TOKEN']
    status,sample=api(path='/api/monitor');assert status==200 and sample['source']=='script'
    existing=state();assert not existing['config'].get('enabled'),'Disable automatic external notifications before isolated tests'
    active={h['gpuUuid'] for h in existing['holds'] if h['status'] in ('starting','running','releasing')}
    gpus=sorted([g for g in sample['gpus'] if g['memoryTotal']-g['memoryUsed']>2 and g['uuid'] not in active],key=lambda g:g['memoryTotal']-g['memoryUsed'],reverse=True)
    assert len(gpus)>=2,'Need two GPUs with at least 2 GiB free'
    a,b=gpus[:2]

    def rejected_requests():
        assert api({'action':'state'},token=False)[0]==401
        q=request_hold(a);q['memoryGiB']=1024
        code,response=api(q);assert code==400 and '显存不足' in response['error'],response
        assert not any(h['id']==q['requestId'] for h in state()['holds'])
        q=request_hold(a);q['gpuUuid']='GPU-00000000-0000-0000-0000-000000000000'
        assert api(q)[0]==400
        return 'Unauthorized, impossible allocation and missing GPU rejected before worker launch'

    def concurrency():
        q=request_hold(a)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:api(q),range(4)))
        assert all(code==200 and result['id']==q['requestId'] for code,result in results),results
        h=wait_status(q['requestId'],{'running'});rows=allocations(h['identity']['pid'])
        assert len(rows)==1 and rows[0]['gpu']==a['uuid'] and rows[0]['memoryMiB']>=64,rows
        release(q['requestId']);assert not allocations(h['identity']['pid'])
        requests=[request_hold(a) for _ in range(4)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(api,requests))
        assert sorted(code for code,_ in results)==[200,400,400,400],results
        winner=next(result for code,result in results if code==200)
        release(winner['id'])
        return '4 identical requests produced one worker; 4 competing requests admitted exactly one'

    def multi_gpu():
        child=subprocess.Popen([sys.executable,__file__,'fixture','2'],env={**os.environ,'CUDA_VISIBLE_DEVICES':a['uuid']+','+b['uuid']},stdout=subprocess.PIPE,text=True)
        try:
            ready=json.loads(child.stdout.readline());assert ready['ready']
            rows=allocations(child.pid);assert {r['gpu'] for r in rows}=={a['uuid'],b['uuid']},rows
            confirmation=ok({'action':'prepare','pid':child.pid})
            assert set(confirmation['gpus'])=={a['id'],b['id']},confirmation
            result=ok({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'TERM'})
            child.wait(timeout=10);assert result['status']=='exited' and not allocations(child.pid),result
            assert api({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'KILL'})[0]==400
            return {'gpuIndices':confirmation['gpus'],'requestedMiBPerGPU':64,'remainingAllocations':0}
        finally:
            if child.poll() is None:child.kill();child.wait()

    def escalation():
        child=subprocess.Popen([sys.executable,__file__,'fixture','1','--ignore-term'],env={**os.environ,'CUDA_VISIBLE_DEVICES':a['uuid']},stdout=subprocess.PIPE,text=True)
        try:
            assert json.loads(child.stdout.readline())['ready']
            confirmation=ok({'action':'prepare','pid':child.pid})
            result=ok({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'TERM'})
            assert result['status']=='signal_sent' and child.poll() is None,result
            confirmation=ok({'action':'prepare','pid':child.pid})
            result=ok({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'KILL'})
            child.wait(timeout=10);assert result['status']=='exited' and not allocations(child.pid),result
            return 'TERM-resistant fixture remained alive until a new confirmation and SIGKILL'
        finally:
            if child.poll() is None:child.kill();child.wait()

    def stale_confirmation():
        q=request_hold(a);ok(q);h=wait_status(q['requestId'],{'running'})
        confirmation=ok({'action':'prepare','pid':h['identity']['pid']})
        release(q['requestId'])
        q2=request_hold(a);ok(q2);h2=wait_status(q2['requestId'],{'running'})
        assert api({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'KILL'})[0]==400
        assert allocations(h2['identity']['pid']),'New unrelated worker must remain alive'
        release(q2['requestId'])
        return 'Exited-target confirmation rejected; subsequently created worker untouched'

    def restart():
        q=request_hold(a,30);ok(q);h=wait_status(q['requestId'],{'running'});identity=h['identity']
        subprocess.run(['systemctl','--user','restart','server-watch-gpu-mail-preview'],check=True)
        end=time.monotonic()+15
        while True:
            try:after=current(q['requestId']);break
            except Exception:
                if time.monotonic()>end:raise
                time.sleep(.5)
        assert after['status']=='running' and after['identity']==identity and after['expiresAt']==h['expiresAt'],after
        wait_status(q['requestId'],{'expired'},40);assert not allocations(identity['pid'])
        return 'Actual systemd API restart preserved PID, identity and deadline; expiration freed allocation'

    try:
        for name,fn in [('http_input_rejection',rejected_requests),('real_concurrent_holds',concurrency),('real_multi_gpu_pid_termination',multi_gpu),('term_to_kill_escalation',escalation),('stale_confirmation_isolation',stale_confirmation),('restart_and_expiry',restart)]:run(name,fn)
    finally:
        known={h['id']:h for h in state()['holds']}
        for key in CREATED:
            if key in known and known[key]['status'] in ('starting','running','releasing'):release(key)
        remaining=[h['id'] for h in state()['holds'] if h['id'] in CREATED and h['status'] in ('starting','running','releasing')]
        report={'runId':RUN_ID,'completedAt':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'host':sample['server'],'baseUrl':BASE,'results':RESULTS,'remainingTestHolds':remaining}
        (ROOT/'live-test-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        assert not remaining,remaining
        print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='fixture':fixture()
    else:main()
