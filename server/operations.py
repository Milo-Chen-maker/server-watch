"""Restricted Linux GPU operations and transactional notification outbox. JSON stdin/stdout."""
import mail_templates as mt
import ctypes
import json
import os
import pwd
from pathlib import Path
import signal
import smtplib
import sqlite3
import ssl
import subprocess
import sys
import time
import uuid
from email.message import EmailMessage
from collector import snapshot
from sudo_signal import sudo_signal, SudoError

ROOT = Path(os.environ.get('SERVER_WATCH_DATA_DIR', 'server-data')).resolve()

def db():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(ROOT / 'operations.sqlite', timeout=20)
    os.chmod(ROOT / 'operations.sqlite', 0o600)
    conn.execute('CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))')
    return conn

def get(c, kind, key, default=None):
    row = c.execute('SELECT data FROM records WHERE kind=? AND id=?', (kind,key)).fetchone()
    return json.loads(row[0]) if row else default

def put(c, kind, key, value):
    c.execute('INSERT OR REPLACE INTO records VALUES (?,?,?)', (kind,key,json.dumps(value)))

def listing(c, kind):
    return [json.loads(r[0]) for r in c.execute('SELECT data FROM records WHERE kind=? ORDER BY rowid DESC', (kind,))]

def identity(pid):
    p = Path('/proc') / str(pid)
    stat = (p/'stat').read_text()
    return {'pid':pid, 'startTicks':stat[stat.rfind(')')+2:].split()[19], 'bootId':Path('/proc/sys/kernel/random/boot_id').read_text().strip(), 'uid':p.stat().st_uid}

def alive(target):
    try:
        stat=(Path('/proc')/str(target['pid'])/'stat').read_text()
        return stat[stat.rfind(')')+2:].split()[0]!='Z' and identity(target['pid']) == target
    except (FileNotFoundError, ProcessLookupError):
        return False

def send_signal(target, sig):
    if target['uid'] != os.getuid() or target['pid'] in (1,os.getpid(),os.getppid()):
        raise ValueError('只能管理当前服务账号所属的 GPU 进程')
    fd = os.pidfd_open(target['pid'])
    try:
        if identity(target['pid']) != target:
            raise ValueError('进程身份已变化，请刷新')
        signal.pidfd_send_signal(fd, sig)
    finally:
        os.close(fd)

def audit(c, action, target, result):
    key = str(uuid.uuid4())
    put(c,'audit',key,{'id':key,'at':time.time(),'actor':'admin','action':action,'target':target,'result':result})

def enqueue(c, key, subject, body, recipients):
    if not get(c,'mail',key):
        put(c,'mail',key,{'id':key,'subject':subject,'body':body,'recipients':recipients,'at':time.time(),'status':'queued','attempts':0})

def reconcile(c):
    for h in listing(c,'hold'):
        if h['status'] in ('starting','running','releasing'):
            if h.get('identity') and alive(h['identity']):
                continue
            if time.time()-h['createdAt'] < 15 and h['status']=='starting':
                continue
            h['status']='released' if h['status']=='releasing' else ('expired' if time.time()>=h['expiresAt'] else 'failed')
            h['error']=h.get('error','显存预留进程已退出') if h['status']=='failed' else ''
            h['endedAt']=time.time()
            put(c,'hold',h['id'],h)

def worker(key):
    # A worker owns its own monotonic deadline; API restarts cannot extend its lease.
    c=db(); h=get(c,'hold',key)
    if not h or h['status']!='starting': return
    deadline=time.monotonic()+max(0,h['expiresAt']-time.time())
    def stop(*_): raise SystemExit()
    signal.signal(signal.SIGTERM,stop)
    h['identity']=identity(os.getpid())
    with c: put(c,'hold',key,h)
    ptr=ctypes.c_uint64(); ctx=ctypes.c_void_p(); cuda=None
    try:
        os.environ['CUDA_VISIBLE_DEVICES']=h['gpuUuid']
        cuda=ctypes.CDLL('libcuda.so.1')
        def call(name,*args):
            code=getattr(cuda,name)(*args)
            if code: raise RuntimeError('CUDA 操作失败，代码 '+str(code))
        call('cuInit',0)
        device=ctypes.c_int();call('cuDeviceGet',ctypes.byref(device),0)
        call('cuCtxCreate_v2',ctypes.byref(ctx),0,device)
        free=ctypes.c_size_t();total=ctypes.c_size_t()
        call('cuMemGetInfo_v2',ctypes.byref(free),ctypes.byref(total))
        size=int(h['memoryGiB']*2**30)
        if size+512*2**20>free.value: raise ValueError('剩余显存不足，需保留至少 512 MiB')
        call('cuMemAlloc_v2',ctypes.byref(ptr),ctypes.c_size_t(size))
        call('cuMemsetD8_v2',ptr,0,ctypes.c_size_t(size));call('cuCtxSynchronize')
        h.update(identity=identity(os.getpid()),status='running')
        with c: put(c,'hold',key,h)
        while time.monotonic()<deadline: time.sleep(min(1,max(0,deadline-time.monotonic())))
        h['status']='expired'
    except SystemExit:
        h['status']='released'
    except Exception as e:
        h.update(status='failed',error=str(e))
    finally:
        if cuda and ctx.value: cuda.cuCtxDestroy_v2(ctx)
        h['endedAt']=time.time()
        with c: put(c,'hold',key,h)

def dispatch(q):
    c=db(); action=q['action']
    if action.startswith('mailTemplate'): return mt.dispatch(c,q)
    if action=='privateConfig': return get(c,'config','smtp',{})
    if action=='saveConfig':
        with c: put(c,'config','smtp',q['config']);audit(c,'smtp','config','saved')
        return {'ok':True}
    if action=='state':
        with c: reconcile(c)
        config=get(c,'config','smtp',{})
        config['hasPassword']=bool(config.pop('passwordEncrypted',None))
        return {'holds':listing(c,'hold')[:500],'audit':listing(c,'audit')[:500],'mail':listing(c,'mail')[:500],'config':config}
    if action=='prepare':
        before=identity(q['pid']); sample=snapshot(); rows=[p for p in sample['processes'] if p['pid']==q['pid']]
        if not rows or identity(q['pid'])!=before: raise ValueError('GPU 进程已退出或身份发生变化')
        if before['pid'] in (1,os.getpid(),os.getppid()):raise ValueError('不能终止管理服务自身')
        key=str(uuid.uuid4()); value={'identity':before,'gpus':[p['gpuId'] for p in rows],'user':rows[0]['user'],'command':rows[0]['command'],'expiresAt':time.time()+60,
            'requiresSudo':before['uid']!=os.getuid(),'sudoUser':pwd.getpwuid(os.getuid()).pw_name}
        with c: put(c,'confirmation',key,value)
        return {**value,'confirmation':key}
    if action=='terminate':
        c.execute('BEGIN IMMEDIATE')
        target=get(c,'confirmation',q['confirmation'])
        if not target or target['expiresAt']<time.time(): raise ValueError('确认已过期，请重新选择进程')
        password=q.pop('sudoPassword',None)
        if target.get('requiresSudo') and not password:
            c.rollback()
            raise SudoError('当前权限不足，请输入服务账号的 sudo 密码','SUDO_REQUIRED')
        c.execute('DELETE FROM records WHERE kind=? AND id=?',('confirmation',q['confirmation']));c.commit()
        try:
            sig=signal.SIGKILL if q['signal']=='KILL' else signal.SIGTERM
            if target.get('requiresSudo'):
                sudo_signal(target['identity'],sig,password)
            else:
                try:send_signal(target['identity'],sig)
                except PermissionError:
                    target['requiresSudo']=True
                    raise SudoError('当前权限不足，请输入服务账号的 sudo 密码','SUDO_REQUIRED') from None
            end=time.monotonic()+3
            while alive(target['identity']) and time.monotonic()<end: time.sleep(.1)
            result='signal_sent' if alive(target['identity']) else 'exited'
        except Exception as e:
            with c:
                if isinstance(e,SudoError) and e.code in ('SUDO_REQUIRED','SUDO_AUTH_FAILED') and target.get('attempts',0)<2:
                    target['attempts']=target.get('attempts',0)+1;put(c,'confirmation',q['confirmation'],target)
                audit(c,'terminate',target,str(e))
            raise
        finally:
            password=None
        with c: audit(c,'terminate',target,result)
        return {'status':result}
    if action=='hold':
        c.execute('BEGIN IMMEDIATE');reconcile(c)
        existing=get(c,'hold',q['requestId'])
        if existing:return existing
        if any(h['gpuUuid']==q['gpuUuid'] and h['status'] in ('starting','running','releasing') for h in listing(c,'hold')):raise ValueError('该 GPU 已有显存预留任务')
        gpu=next((g for g in snapshot()['gpus'] if g['uuid']==q['gpuUuid']),None)
        if not gpu or q['memoryGiB']+.5>gpu['memoryTotal']-gpu['memoryUsed']:raise ValueError('显存不足或 GPU 不存在')
        h={**q,'id':q['requestId'],'gpuId':gpu['id'],'createdAt':time.time(),'expiresAt':time.time()+q['seconds'],'status':'starting'}
        put(c,'hold',h['id'],h);audit(c,'hold',h['id'],'starting');c.commit()
        # A separate systemd unit escapes the API service's cgroup. setsid alone
        # would still be killed by systemctl restart of the API service.
        try:
            subprocess.run(['systemd-run','--user','--quiet','--collect',
                '--unit=server-watch-hold-'+h['id'],
                '--property=RuntimeMaxSec='+str(q['seconds']+30),
                '--property=Environment=SERVER_WATCH_DATA_DIR='+str(ROOT),
                sys.executable,str(Path(__file__).resolve()),'worker',h['id']],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=10)
        except Exception:
            with c:
                current=get(c,'hold',h['id'])
                if current['status']=='starting' and not current.get('identity'):
                    current.update(status='failed',error='无法启动独立显存预留服务，请检查 systemd 用户服务');put(c,'hold',h['id'],current)
            raise ValueError('显存预留服务启动失败，请刷新核对状态')
        return h
    if action=='release':
        c.execute('BEGIN IMMEDIATE');h=get(c,'hold',q['id'])
        if not h:raise ValueError('显存预留任务不存在')
        if h['status']=='starting':raise ValueError('任务正在启动，请稍后刷新再释放')
        if h['status']=='running' and alive(h['identity']):
            send_signal(h['identity'],signal.SIGTERM);h['status']='releasing';put(c,'hold',h['id'],h)
        audit(c,'release',h['id'],h['status']);c.commit();return h
    if action=='mailSend':
        key=q['requestId'];c.execute('BEGIN IMMEDIATE')
        config=get(c,'config','smtp',{})
        if not config.get('host'):raise ValueError('请先配置 SMTP')
        existing=get(c,'mail',key)
        if existing and any(existing[k]!=q[k] for k in ('subject','body','recipients')):
            raise ValueError('邮件请求 ID 已用于其他内容')
        if not existing:
            enqueue(c,key,q['subject'],q['body'],q['recipients']);record=get(c,'mail',key);record['source']=q.get('source','manual');put(c,'mail',key,record);audit(c,'mailSend',key,'queued')
        c.commit()
        return {'id':key,'status':existing['status'] if existing else 'queued'}
    if action=='mailTest':
        key=str(uuid.uuid4())
        with c:enqueue(c,key,'[Server Watch] 测试邮件','SMTP 测试发送。',[q['recipient']])
        return {'id':key,'status':'queued'}
    if action=='mailRetry':
        with c:
            m=get(c,'mail',q['id'])
            if not m or m['status']!='failed':raise ValueError('仅明确失败的邮件可重试')
            m['status']='queued';put(c,'mail',m['id'],m)
        return {'ok':True}
    if action=='tick':
        config=q.get('config',{});now=time.time()
        with c:
            reconcile(c)
            mt.observe(c,q.get('alerts',[]),q.get('server','服务器'),q.get('alertsPaused',False))
            mt.hold_events(c,q.get('server','服务器'))
            for m in listing(c,'mail'):
                if m['status']=='sending' and now-m.get('sendingAt',m['at'])>120:
                    m.update(status='unknown',error='发送中断，需核对收件结果');put(c,'mail',m['id'],m)
            if not config.get('enabled'):
                c.execute('DELETE FROM records WHERE kind=?',('alert',))
            if config.get('enabled'):
                if q.get('alertsPaused'):c.execute('DELETE FROM records WHERE kind=?',('alert',))
                active={} if q.get('alertsPaused') else {a['id']:a for a in q.get('alerts',[])}
                for key in set(active)|{r['id'] for r in listing(c,'alert')}:
                    if 'collector-offline' in active and key!='collector-offline':continue
                    r=get(c,'alert',key,{'id':key,'since':now,'lastSent':0,'notified':False})
                    if key in active:
                        if now-r['since']>=config['durationSeconds'] and now-r['lastSent']>=config['cooldownSeconds']:
                            event=mt.get(c,'mail-event',mt.get(c,'mail-active',key)['eventId'])
                            mt.notify(c,event,config['recipients']);r.update(lastSent=now,notified=True)
                        put(c,'alert',key,r)
                    else:
                        if r['notified'] and config['recovery']:
                            event=next((e for e in mt.rows(c,'mail-event') if e['kind']=='recovery' and e.get('alertId')==key),None)
                            if event: mt.notify(c,event,config['recipients'])
                        c.execute('DELETE FROM records WHERE kind=? AND id=?',('alert',key))
                if config.get('holdEvents'):
                    for h in listing(c,'hold'):
                        if h['status'] in ('expired','released','failed'):
                            event=mt.get(c,'mail-event','hold-'+h['id'])
                            if event: mt.notify(c,event,config['recipients'])
        if not config.get('host'):return {'ok':True}
        for m in listing(c,'mail'):
            if m['status']!='queued':continue
            with c:m.update(status='sending',sendingAt=now,attempts=m['attempts']+1);put(c,'mail',m['id'],m)
            smtp=None;submitted=False
            try:
                context=ssl.create_default_context()
                smtp=smtplib.SMTP_SSL(config['host'],config['port'],timeout=8,context=context) if config['tls']=='tls' else smtplib.SMTP(config['host'],config['port'],timeout=8)
                if config['tls']=='starttls':smtp.starttls(context=context)
                if config.get('user'):smtp.login(config['user'],config.get('password',''))
                msg=EmailMessage();msg['From']=config['from'];msg['To']=', '.join(m['recipients']);msg['Subject']=m['subject'];msg['Message-ID']='<'+m['id']+'@server-watch>';msg.set_content(m['body'])
                submitted=True;refused=smtp.send_message(msg)
                m['status']='partial' if refused else 'accepted';m['error']='部分收件人被拒绝' if refused else ''
            except Exception as e:
                m['status']='unknown' if submitted and not isinstance(e,smtplib.SMTPResponseException) else 'failed'
                m['error']=type(e).__name__
            finally:
                if smtp:
                    try:smtp.close()
                    except Exception:pass
            with c:put(c,'mail',m['id'],m)
            break
        return {'ok':True}
    raise ValueError('不支持的操作')

if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)>1 and sys.argv[1]=='worker':worker(sys.argv[2])
    else:
        try:print(json.dumps(dispatch(json.load(sys.stdin)),ensure_ascii=False))
        except Exception as e:print(json.dumps({'error':str(e),'code':getattr(e,'code','OPERATION_FAILED')},ensure_ascii=False));sys.exit(1)
