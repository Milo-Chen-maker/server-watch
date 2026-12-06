"""End-to-end sandbox delivery test; only the isolated preview's thresholds are changed."""
import email
from email import policy
import imaplib
import json
import math
from pathlib import Path
import ssl
import subprocess
import time
import urllib.request

ROOT=Path('/data/czy/server-watch-gpu-mail-test')
BASE='http://127.0.0.1:3031'
ENV=dict(line.split('=',1) for line in (ROOT/'preview.env').read_text().splitlines())
assert ENV['SERVER_WATCH_DATA_DIR']==str(ROOT/'data') and ENV['PORT']=='3031'

def request(path,body=None):
    req=urllib.request.Request(BASE+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+ENV['SERVER_WATCH_ADMIN_TOKEN']})
    with urllib.request.urlopen(req,timeout=50) as response:return json.load(response)

def operation(body):return request('/api/operations',body)

def state():return operation({'action':'state'})

def account():
    script=r"""
const fs=require('node:fs'),crypto=require('node:crypto');
const root='/data/czy/server-watch-gpu-mail-test';
const env=Object.fromEntries(fs.readFileSync(root+'/preview.env','utf8').trim().split('\n').map(l=>{const p=l.indexOf('=');return[l.slice(0,p),l.slice(p+1)];}));
const b=fs.readFileSync(root+'/ethereal-account.enc');
const d=crypto.createDecipheriv('aes-256-gcm',Buffer.from(env.AI_CONFIG_ENCRYPTION_KEY,'base64'),b.subarray(0,12));d.setAuthTag(b.subarray(12,28));
process.stdout.write(Buffer.concat([d.update(b.subarray(28)),d.final()]));
"""
    return json.loads(subprocess.check_output(['/data/czy/server-watch/runtime/node/bin/node','-e',script],text=True))

def wait_mail(predicate,seconds=150):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        messages=[m for m in state()['mail'] if predicate(m)]
        accepted=next((m for m in messages if m['status']=='accepted'),None)
        if accepted:return accepted
        failures=[{'status':m['status'],'error':m.get('error')} for m in messages if m['status'] in ('failed','unknown','partial')]
        assert not failures,failures
        time.sleep(2)
    raise AssertionError('Timed out waiting for mail: '+json.dumps(messages,ensure_ascii=False))

def verify_inbox(a,message):
    # Test-only inbox inspection. The application remains send-only.
    with imaplib.IMAP4_SSL(a['imap']['host'],a['imap']['port'],ssl_context=ssl.create_default_context(),timeout=15) as client:
        assert client.login(a['user'],a['pass'])[0]=='OK'
        assert client.select('INBOX',readonly=True)[0]=='OK'
        status,data=client.search(None,'HEADER','Message-ID','"<'+message['id']+'@server-watch>"')
        assert status=='OK' and data[0],('Message missing from Ethereal inbox',message['id'])
        status,raw=client.fetch(data[0].split()[-1],'(BODY.PEEK[])');assert status=='OK'
        parsed=email.message_from_bytes(next(item[1] for item in raw if isinstance(item,tuple)),policy=policy.default)
        assert str(parsed['Subject'])==message['subject']
        text=parsed.get_body(preferencelist=('plain',)).get_content() if parsed.is_multipart() else parsed.get_content()
        assert message['body'].replace('\r\n','\n').strip()==text.replace('\r\n','\n').strip()
        return {'id':message['id'],'subject':message['subject'],'smtpStatus':message['status'],'inboxVerified':True}

def main():
    a=account();assert a['smtp']['host']=='smtp.ethereal.email'
    original=request('/api/thresholds');initial=state();config=initial['config'];config.pop('hasPassword',None)
    assert config['host']=='smtp.ethereal.email' and not config['enabled']
    prior_ids={m['id'] for m in initial['mail']};results=[]
    try:
        test=operation({'action':'mailTest','recipient':'alerts@server-watch.test'})
        message=wait_mail(lambda m:m['id']==test['id']);results.append(verify_inbox(a,message))
        print('PASS: application outbox -> Ethereal SMTP -> inbox content verified',flush=True)
        sample=request('/api/monitor');disk=max(sample['disks'],key=lambda d:d['used']/d['total'])
        threshold=max(1,min(99,math.floor(disk['used']/disk['total']*100)-1))
        trial={'gpu':100,'memory':100,'disk':threshold,'temperature':110,'enabled':True}
        request('/api/thresholds',trial)
        operation({'action':'mailConfig','config':{**config,'enabled':True,'durationSeconds':15,'cooldownSeconds':1800,'recovery':True,'holdEvents':False}})
        target=disk['mount'];alert_id='disk-'+target
        message=wait_mail(lambda m:m['id'] not in prior_ids and m.get('templateId')=='default-alert' and '资源：'+target+'\n' in m['body'])
        results.append(verify_inbox(a,message));print('PASS: real sampled disk alert received in Ethereal',flush=True)
        end=time.monotonic()+32
        while time.monotonic()<end:time.sleep(2)
        matching=[m for m in state()['mail'] if m['id'] not in prior_ids and m.get('templateId')=='default-alert' and '资源：'+target+'\n' in m['body']]
        assert len(matching)==1,matching
        print('PASS: repeated real samples did not duplicate the disk alert during cooldown',flush=True)
        request('/api/thresholds',{**trial,'disk':100})
        recovery=wait_mail(lambda m:m['id'] not in prior_ids and m.get('templateId')=='default-recovery' and '资源：'+target+'\n' in m['body'])
        results.append(verify_inbox(a,recovery));print('PASS: threshold recovery notice received in Ethereal',flush=True)
    finally:
        operation({'action':'mailConfig','config':{**config,'enabled':False}})
        request('/api/thresholds',original)
        assert request('/api/thresholds')==original
        report={'completedAt':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'provider':'Ethereal','realRecipientDelivery':False,'messages':results,'thresholdsRestored':True,'automaticNotificationsEnabled':False}
        (ROOT/'ethereal-test-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print('Restored original thresholds; SMTP remains configured; automatic notifications disabled',flush=True)
        print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
