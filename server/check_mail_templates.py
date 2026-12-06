"""Deterministic template and authorization regression; no GPU or SMTP access."""
import sqlite3
import time
import unittest
import uuid
import mail_templates as mt

class Templates(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.execute('CREATE TABLE records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id))')
        with self.c:
            mt.put(self.c,'config','smtp',{'host':'fixture','from':'from@example.test','recipients':['to@example.test'],'cooldownSeconds':60})
            mt.observe(self.c,[{'id':'gpu-0-memory','resource':'GPU 0','metric':'显存使用率','value':92,'threshold':90,'unit':'%'}],'fixture-server')
        self.event=mt.rows(self.c,'mail-event')[0]
        self.t=mt.template(self.c,'default-alert')
    def tearDown(self): self.c.close()
    def allow(self,limit=5):
        mt.dispatch(self.c,{'action':'mailTemplateSettings','bindings':mt.bindings(self.c),'policy':{'enabled':True,'templateIds':[self.t['id']],'maxPerHour':limit}})
    def prepared(self):
        return dict(mt.dispatch(self.c,{'action':'mailTemplatePrepare','templateId':self.t['id'],'eventId':self.event['id']}),action='mailTemplateDeliver',requestId=str(uuid.uuid4()),automatic=True)
    def test_render_and_validation(self):
        actual=mt.render(self.t,self.event['context']);self.assertIn('92%',actual['body']);self.assertIn('fixture-server',actual['subject'])
        with self.assertRaises(ValueError): mt.validate({**self.t,'body':'{{password}}'})
        with self.assertRaises(ValueError): mt.validate({**self.t,'body':'{{broken'})
        with self.assertRaises(ValueError): mt.validate({**self.t,'subject':'bad\r\nBcc: x'})
        with self.assertRaises(ValueError): mt.render(self.t,{})
        context={**self.event['context'],'resource.name':'<script>{{metric.value}}</script>'}
        self.assertIn('{{metric.value}}',mt.render(self.t,context)['subject'],'event values are never recursively rendered')
    def test_policy_and_dedup(self):
        q=self.prepared();self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
        self.allow();first=mt.dispatch(self.c,q);self.assertEqual(first['status'],'queued')
        duplicate=mt.dispatch(self.c,{**q,'requestId':str(uuid.uuid4())});self.assertEqual(duplicate['status'],'duplicate');self.assertEqual(duplicate['id'],first['id'])
        with self.c: self.assertEqual(mt.notify(self.c,self.event,['to@example.test'])['status'],'duplicate')
        self.assertEqual(len(mt.rows(self.c,'mail')),1)
    def test_version_and_recipient_scope(self):
        self.allow();q=self.prepared()
        with self.c: mt.put(self.c,'config','smtp',{'host':'fixture','recipients':['changed@example.test']})
        self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
        updated=mt.dispatch(self.c,{'action':'mailTemplateSave','id':self.t['id'],'version':1,'template':{**mt.validate(self.t),'subject':'changed'}})
        self.assertEqual(updated['version'],2)
        with self.assertRaises(ValueError):mt.dispatch(self.c,q)
        self.c.rollback()
        with self.assertRaises(ValueError):mt.dispatch(self.c,{'action':'mailTemplateSave','id':self.t['id'],'version':1,'template':mt.validate(self.t)})
        self.c.rollback()
        self.assertFalse(mt.rows(self.c,'mail'))
    def test_recovery_and_stale(self):
        self.allow();q=self.prepared()
        with self.c: mt.observe(self.c,[],'fixture-server')
        self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
        recovery=next(e for e in mt.rows(self.c,'mail-event') if e['kind']=='recovery')
        self.assertEqual(recovery['context']['metric.value'],92)
        with self.c: mt.observe(self.c,[{'id':'new','resource':'GPU 1'}],'fixture-server')
        self.event=next(e for e in mt.rows(self.c,'mail-event') if e['kind']=='alert' and e['active'])
        q=self.prepared()
        with self.c: mt.put(self.c,'mail-event',self.event['id'],{**self.event,'at':time.time()-121})
        self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
    def test_offline_does_not_authorize_old_alert_or_false_recovery(self):
        self.allow();q=self.prepared()
        with self.c:mt.observe(self.c,[{'id':'collector-offline','resource':'采集离线'}],'fixture-server')
        self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
        self.assertFalse(any(e['kind']=='recovery' for e in mt.rows(self.c,'mail-event')))
    def test_limit_and_confirmed_snapshot(self):
        self.allow(1);q=self.prepared();self.assertEqual(mt.dispatch(self.c,q)['status'],'queued')
        with self.c: mt.observe(self.c,[{'id':'second','resource':'GPU 2'}],'fixture-server')
        self.event=next(e for e in mt.rows(self.c,'mail-event') if e['kind']=='alert' and e['active'])
        q=self.prepared();self.assertEqual(mt.dispatch(self.c,q)['status'],'confirmation_required')
        with self.c:mt.put(self.c,'mail-event',self.event['id'],{**self.event,'context':{**self.event['context'],'metric.value':99}})
        sent=mt.dispatch(self.c,{**q,'automatic':False});record=mt.get(self.c,'mail',sent['id'])
        self.assertEqual(record['body'],q['body']);self.assertEqual(record['source'],'agent-confirmed')
    def test_crud_binding_and_test_idempotency(self):
        new=mt.dispatch(self.c,{'action':'mailTemplateSave','template':{**mt.validate(self.t),'name':'custom alert'}})
        bind={**mt.bindings(self.c),'alert':new['id']}
        mt.dispatch(self.c,{'action':'mailTemplateSettings','bindings':bind,'policy':{'enabled':False,'templateIds':[],'maxPerHour':5}})
        with self.assertRaises(ValueError):mt.dispatch(self.c,{'action':'mailTemplateDelete','id':new['id'],'version':1})
        self.c.rollback()
        q={'action':'mailTemplateTest','template':mt.validate(new),'recipient':'test@example.test','requestId':str(uuid.uuid4())}
        self.assertEqual(mt.dispatch(self.c,q),mt.dispatch(self.c,q));self.assertEqual(len(mt.rows(self.c,'mail')),1)

if __name__=='__main__': unittest.main()
