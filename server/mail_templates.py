"""Mail templates, server-owned event context, and scoped Agent delivery."""
import json
import re
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

CATALOG = json.loads((Path(__file__).parent.parent/'contracts/mail-template-catalog.json').read_text(encoding='utf-8'))
KINDS = [k for k in CATALOG if k != 'custom']

def get(c, kind, key, default=None):
    row = c.execute('SELECT data FROM records WHERE kind=? AND id=?', (kind, key)).fetchone()
    return json.loads(row[0]) if row else default

def put(c, kind, key, value):
    c.execute('INSERT OR REPLACE INTO records VALUES (?,?,?)', (kind,key,json.dumps(value)))

def rows(c, kind):
    return [json.loads(r[0]) for r in c.execute('SELECT data FROM records WHERE kind=? ORDER BY rowid DESC', (kind,))]

def stamp(at):
    return datetime.fromtimestamp(at,timezone(timedelta(hours=8))).strftime('%Y/%m/%d %H:%M:%S UTC+8')

def templates(c):
    saved={t['id']:t for t in rows(c,'mail-template')}
    defaults=[dict(id='default-'+kind,version=1,builtin=True,kind=kind,name=CATALOG[kind]['name'],subject=CATALOG[kind]['subject'],body=CATALOG[kind]['body']) for kind in KINDS]
    return [saved.pop(t['id'],t) for t in defaults]+list(saved.values())

def template(c, key):
    t=next((t for t in templates(c) if t['id']==key),None)
    if not t: raise ValueError('模板不存在或已删除')
    return t

def validate(t):
    if t.get('kind') not in CATALOG: raise ValueError('模板事件类型无效')
    if not isinstance(t.get('name'),str) or not 1<=len(t['name'].strip())<=80: raise ValueError('模板名称无效')
    for field,limit in [('subject',200),('body',20000)]:
        value=t.get(field)
        if not isinstance(value,str) or not value.strip() or len(value)>limit: raise ValueError('主题或正文长度无效')
        if field=='subject' and any(x in value for x in '\r\n\0'): raise ValueError('主题不能包含换行')
        allowed={v['key'] for v in CATALOG[t['kind']]['variables']}
        def check(m):
            if m[1].strip() not in allowed: raise ValueError('不支持的变量：'+m[1])
            return ''
        rest=re.sub(r'{{\s*([a-zA-Z0-9_.]+)\s*}}',check,value)
        if '{{' in rest or '}}' in rest: raise ValueError('变量格式应为 {{变量名}}')
    return {k:t[k] for k in ('name','kind','subject','body')}

def render(t, context):
    validate(t)
    def replace(m):
        key=m[1].strip()
        if key not in context: raise ValueError('缺少变量：'+key)
        return str(context[key])
    result={k:re.sub(r'{{\s*([a-zA-Z0-9_.]+)\s*}}',replace,t[k]) for k in ('subject','body')}
    if len(result['subject'])>200 or len(result['body'])>20000 or any(x in result['subject'] for x in '\r\n\0'): raise ValueError('渲染后主题或正文不符合长度和格式要求')
    return result

def bindings(c): return get(c,'mail-settings','bindings',{k:'default-'+k for k in KINDS})
def policy(c): return get(c,'mail-settings','agent',{'enabled':False,'templates':{},'recipients':[],'maxPerHour':5})

def observe(c, alerts, server, paused=False):
    """Record facts only; never starts an Agent or sends a message."""
    now=time.time(); active={a['id']:a for a in alerts} if not paused else {}
    offline='collector-offline' in active
    for key in set(active)|{r['id'] for r in rows(c,'mail-active')}:
        previous=get(c,'mail-active',key)
        if offline and key!='collector-offline':
            old=get(c,'mail-event',previous['eventId']) if previous else None
            if old: old['active']=False;put(c,'mail-event',old['id'],old)
            continue
        if key in active:
            for recovered in rows(c,'mail-event'):
                if recovered['kind']=='recovery' and recovered.get('alertId')==key and recovered.get('active'):
                    recovered['active']=False;put(c,'mail-event',recovered['id'],recovered)
            a=active[key];since=previous['since'] if previous else now
            event_id=previous['eventId'] if previous else str(uuid.uuid4())
            context={'server.name':server,'resource.name':a.get('resource',key),'event.time':stamp(since),'event.duration':str(int(now-since))+' 秒','metric.name':a.get('metric','采集状态'),'metric.value':a.get('value','未知'),'metric.unit':a.get('unit',''),'metric.threshold':a.get('threshold','未知')}
            put(c,'mail-event',event_id,{'id':event_id,'kind':'alert','at':now,'context':context,'active':True})
            put(c,'mail-active',key,{'id':key,'eventId':event_id,'since':since,'context':context})
        elif previous:
            old=get(c,'mail-event',previous['eventId'])
            if old: old['active']=False;put(c,'mail-event',old['id'],old)
            if not paused:
                event_id=str(uuid.uuid4());context={**previous['context'],'event.time':stamp(now),'event.duration':str(int(now-previous['since']))+' 秒'}
                put(c,'mail-event',event_id,{'id':event_id,'kind':'recovery','alertId':key,'at':now,'context':context,'active':True})
            c.execute('DELETE FROM records WHERE kind=? AND id=?',('mail-active',key))
    # Bound event storage; current episodes remain available even when old.
    for event in rows(c,'mail-event')[500:]:
        if event['kind']!='alert' or not event.get('active'): c.execute('DELETE FROM records WHERE kind=? AND id=?',('mail-event',event['id']))

def hold_events(c, server):
    now=time.time()
    for h in rows(c,'hold'):
        if h['status'] not in ('expired','released','failed'): continue
        key='hold-'+h['id']
        if get(c,'mail-event',key): continue
        at=h.get('endedAt',h['expiresAt'] if h['status']=='expired' else h['createdAt'])
        old_mail=get(c,'mail',key)
        if old_mail and not get(c,'mail-delivery',key): put(c,'mail-delivery',key,{'id':key,'at':old_mail.get('at',at)})
        context={'server.name':server,'resource.name':'GPU '+str(h['gpuId']),'event.time':stamp(at),'reservation.id':h['id'],'reservation.memory':str(h['memoryGiB'])+' GiB','reservation.startedAt':stamp(h['createdAt']),'reservation.endedAt':stamp(at),'reservation.note':h.get('note','') or '无','reservation.status':{'expired':'已到期','released':'已释放','failed':'失败'}[h['status']],'reservation.error':h.get('error','') or '无'}
        put(c,'mail-event',key,{'id':key,'kind':'reservation-failed' if h['status']=='failed' else 'reservation-ended','at':at,'active':True,'context':context})

def event_context(c, event_id, kind):
    event=get(c,'mail-event',event_id)
    if not event or event['kind']!=kind: raise ValueError('请选择匹配类型的真实事件')
    return event

def enqueue_event(c, event, t, recipients, source, request_id=None, max_per_hour=None, content=None):
    config=get(c,'config','smtp',{});now=time.time()
    last=get(c,'mail-delivery',event['id'])
    cooldown=max(60,config.get('cooldownSeconds',1800))
    if last and (event['kind']!='alert' or now-last['at']<cooldown):
        return {'id':last['id'],'status':'duplicate','message':'该事件已有邮件记录，未重复发送'}
    if max_per_hour is not None and sum(1 for m in rows(c,'mail') if m.get('source')=='agent-auto' and m.get('at',0)>now-3600)>=max_per_hour:
        return {'status':'confirmation_required','message':'已达到自动发送频率上限'}
    content=content or render(t,event['context']);key=request_id or str(uuid.uuid4())
    put(c,'mail',key,{'id':key,**content,'recipients':recipients,'at':now,'status':'queued','attempts':0,'source':source,'eventId':event['id'],'templateId':t['id'],'templateVersion':t['version']})
    put(c,'mail-delivery',event['id'],{'id':key,'at':now})
    return {'id':key,'status':'queued','source':source}

def notify(c, event, recipients):
    t=template(c,bindings(c)[event['kind']])
    try: return enqueue_event(c,event,t,recipients,'notification')
    except ValueError:
        # A malformed external value must not suppress other event delivery.
        fallback=dict(id='default-'+event['kind'],version=1,kind=event['kind'],**{k:CATALOG[event['kind']][k] for k in ('name','subject','body')})
        fallback['subject']='[Server Watch] '+CATALOG[event['kind']]['name']
        return enqueue_event(c,event,fallback,recipients,'notification-fallback')

def dispatch(c,q):
    action=q['action']
    if action=='mailTemplates':
        return {'templates':templates(c),'bindings':bindings(c),'policy':policy(c),'events':rows(c,'mail-event')[:100],'defaultRecipients':get(c,'config','smtp',{}).get('recipients',[])}
    if action=='mailTemplateSave':
        draft=validate(q['template']);key=q.get('id') or str(uuid.uuid4())
        c.execute('BEGIN IMMEDIATE')
        old=template(c,key) if q.get('id') else None
        if old and (q.get('version')!=old['version'] or old['kind']!=draft['kind']): raise ValueError('模板已更新或类型已变更，请重新加载')
        if not old and len(templates(c))>=50: raise ValueError('最多保存 50 个模板')
        value={**draft,'id':key,'version':old['version']+1 if old else 1,'builtin':old['builtin'] if old else False}
        with c: put(c,'mail-template',key,value)
        return value
    if action=='mailTemplateDelete':
        c.execute('BEGIN IMMEDIATE');t=template(c,q['id'])
        if t['builtin'] or q['id'] in bindings(c).values(): raise ValueError('内置模板或正在使用的模板不能删除')
        if t['version']!=q['version']: raise ValueError('模板已更新，请重新加载')
        with c: c.execute('DELETE FROM records WHERE kind=? AND id=?',('mail-template',q['id']))
        return {'ok':True}
    if action=='mailTemplateSettings':
        c.execute('BEGIN IMMEDIATE')
        for kind,key in q['bindings'].items():
            if kind not in KINDS or template(c,key)['kind']!=kind: raise ValueError('模板与通知类型不匹配')
        p=q['policy'];versions={key:template(c,key)['version'] for key in p['templateIds']}
        if any(template(c,key)['kind']=='custom' for key in versions): raise ValueError('自定义邮件需要逐次确认')
        recipients=get(c,'config','smtp',{}).get('recipients',[])
        if p['enabled'] and (not versions or not recipients): raise ValueError('请指定模板并保存默认收件人')
        with c:
            put(c,'mail-settings','bindings',q['bindings'])
            put(c,'mail-settings','agent',{'enabled':p['enabled'],'templates':versions,'recipients':recipients,'maxPerHour':p['maxPerHour']})
        return {'ok':True}
    if action in ('mailTemplatePreview','mailTemplateTest'):
        t=validate(q['template'])
        context=event_context(c,q['eventId'],t['kind'])['context'] if q.get('eventId') else {v['key']:v['example'] for v in CATALOG[t['kind']]['variables']}
        content=render(t,context)
        if action=='mailTemplatePreview': return {**content,'sample':not bool(q.get('eventId'))}
        if not get(c,'config','smtp',{}).get('host'): raise ValueError('请先保存 SMTP 配置')
        key=q['requestId']
        c.execute('BEGIN IMMEDIATE')
        with c:
            existing=get(c,'mail',key)
            if existing and any(existing[k]!=v for k,v in {**content,'recipients':[q['recipient']]}.items()): raise ValueError('测试请求 ID 已用于其他内容')
            if not existing: put(c,'mail',key,{'id':key,**content,'recipients':[q['recipient']],'at':time.time(),'status':'queued','attempts':0,'source':'template-test','sample':not bool(q.get('eventId'))})
        return {'id':key,'status':existing['status'] if existing else 'queued'}
    if action=='mailTemplatePrepare':
        t=template(c,q['templateId']);event=event_context(c,q['eventId'],t['kind']);config=get(c,'config','smtp',{})
        if not config.get('host') or not config.get('recipients'): raise ValueError('请先保存 SMTP 与默认收件人')
        return {'templateId':t['id'],'version':t['version'],'eventId':event['id'],'recipients':config['recipients'],'from':config['from'],**render(t,event['context'])}
    if action=='mailTemplateDeliver':
        c.execute('BEGIN IMMEDIATE');t=template(c,q['templateId']);event=event_context(c,q['eventId'],t['kind']);p=policy(c);config=get(c,'config','smtp',{})
        if not config.get('host'): raise ValueError('SMTP 尚未配置')
        if t['version']!=q['version']: raise ValueError('模板已修改，请重新发起发送')
        # Bind confirmation to the preview, even if a current alert changed while waiting.
        content={'subject':q['subject'],'body':q['body']}
        if q.get('automatic'):
            allowed=p['enabled'] and p['templates'].get(t['id'])==t['version'] and sorted(p['recipients'])==sorted(config.get('recipients',[])) and sorted(q['recipients'])==sorted(p['recipients'])
            allowed=allowed and event.get('active') and time.time()-event['at']<=120 and render(t,event['context'])==content
            if not allowed: c.rollback();return {'status':'confirmation_required'}
        with c: return enqueue_event(c,event,t,q['recipients'],'agent-auto' if q.get('automatic') else 'agent-confirmed',q['requestId'],p['maxPerHour'] if q.get('automatic') else None,content)
    raise ValueError('未知模板操作')
