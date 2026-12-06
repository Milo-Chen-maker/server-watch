"""Run on an NVIDIA Linux host; only signal workers created by this test."""
import json
import os
from pathlib import Path
import signal
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch
import operations as op

class OperationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='ops-tests-',dir=os.environ['SERVER_WATCH_TEST_ROOT'])
        op.ROOT=Path(cls.tmp.name);os.environ['SERVER_WATCH_DATA_DIR']=cls.tmp.name
        cls.gpu=max(op.snapshot()['gpus'],key=lambda g:g['memoryTotal']-g['memoryUsed'])
        cls.created=[]

    @classmethod
    def tearDownClass(cls):
        c=op.db()
        for h in op.listing(c,'hold'):
            if h.get('identity') and op.alive(h['identity']):op.send_signal(h['identity'],signal.SIGTERM)
        time.sleep(1);c.close();cls.tmp.cleanup()

    def hold(self,seconds=30):
        q={'action':'hold','requestId':str(uuid.uuid4()),'gpuUuid':self.gpu['uuid'],'memoryGiB':.0625,'seconds':seconds,'note':'automated isolated test'}
        h=op.dispatch(q)
        for _ in range(100):
            h=op.get(op.db(),'hold',h['id'])
            if h['status']!='starting':break
            time.sleep(.1)
        self.assertEqual(h['status'],'running',h)
        return q,h

    def wait_stopped(self,h):
        for _ in range(150):
            state=op.dispatch({'action':'state'});current=next(x for x in state['holds'] if x['id']==h['id'])
            if current['status'] not in ('starting','running','releasing'):return current
            time.sleep(.1)
        self.fail('worker failed to stop')

    def test_01_allocation_identity_and_release(self):
        q,h=self.hold()
        self.assertEqual(op.dispatch(q)['id'],h['id'])
        with self.assertRaises(ValueError):op.dispatch({**q,'requestId':str(uuid.uuid4())})
        sample=op.snapshot();rows=[p for p in sample['processes'] if p['pid']==h['identity']['pid']]
        self.assertTrue(rows);self.assertGreaterEqual(sum(p['memoryUsed'] for p in rows),.0625)
        invalid={**h['identity'],'startTicks':'0'}
        with self.assertRaises(ValueError):op.send_signal(invalid,signal.SIGTERM)
        self.assertTrue(op.alive(h['identity']))
        op.dispatch({'action':'release','id':h['id']})
        self.assertEqual(self.wait_stopped(h)['status'],'released')
        self.assertFalse(any(p['pid']==h['identity']['pid'] for p in op.snapshot()['processes']))

    def test_02_expiry_survives_api_process_exit(self):
        # Each CLI call exits, while the detached CUDA worker must keep its deadline.
        q={'action':'hold','requestId':str(uuid.uuid4()),'gpuUuid':self.gpu['uuid'],'memoryGiB':.0625,'seconds':10,'note':'expiry test'}
        result=subprocess.run([sys.executable,op.__file__],input=json.dumps(q),text=True,capture_output=True,check=True)
        h=json.loads(result.stdout)
        self.assertEqual(self.wait_stopped(h)['status'],'expired')

    def test_03_terminate_own_gpu_worker(self):
        _,h=self.hold();confirmation=op.dispatch({'action':'prepare','pid':h['identity']['pid']})
        self.assertIn(self.gpu['id'],confirmation['gpus'])
        result=op.dispatch({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'TERM'})
        self.assertEqual(result['status'],'exited')
        with self.assertRaises(ValueError):op.dispatch({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'KILL'})
        self.wait_stopped(h)

    def test_04_tls_smtp_and_alert_dedup(self):
        cert=op.ROOT/'cert.pem';key=op.ROOT/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
        messages=[]
        class SMTP(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(b'220 localhost test\r\n')
                while True:
                    line=self.rfile.readline()
                    if not line:return
                    verb=line.split()[0].upper()
                    if verb==b'DATA':
                        self.wfile.write(b'354 send data\r\n');body=b''
                        while True:
                            line=self.rfile.readline()
                            if line==b'.\r\n' or not line:break
                            body+=line
                        messages.append(body);self.wfile.write(b'250 accepted\r\n')
                    elif verb==b'QUIT':self.wfile.write(b'221 bye\r\n');return
                    else:self.wfile.write(b'250 OK\r\n')
        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address=True
            def get_request(self):
                sock,address=super().get_request();return context.wrap_socket(sock,server_side=True),address
        server=Server(('127.0.0.1',0),SMTP);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        config={'host':'localhost','port':server.server_address[1],'tls':'tls','from':'server@example.test','recipients':['test@example.test'],'enabled':True,'durationSeconds':15,'cooldownSeconds':60,'recovery':True,'holdEvents':False}
        try:
            with patch.dict(os.environ,{'SSL_CERT_FILE':str(cert)}):
                queued=op.dispatch({'action':'mailTest','recipient':'test@example.test'})
                op.dispatch({'action':'tick','config':config,'alerts':[]})
                self.assertEqual(op.get(op.db(),'mail',queued['id'])['status'],'accepted');self.assertEqual(len(messages),1)
                alert={'id':'gpu-test','resource':'GPU test'}
                op.dispatch({'action':'tick','config':config,'alerts':[alert]})
                c=op.db();r=op.get(c,'alert','gpu-test');r['since']-=20
                with c:op.put(c,'alert','gpu-test',r)
                op.dispatch({'action':'tick','config':config,'alerts':[alert]})
                op.dispatch({'action':'tick','config':config,'alerts':[alert]})
                self.assertEqual(len(messages),2)
                op.dispatch({'action':'tick','config':config,'alerts':[{'id':'collector-offline','resource':'offline'}]})
                self.assertEqual(len(messages),2,'offline must not cause false recovery')
                op.dispatch({'action':'tick','config':config,'alerts':[]})
                self.assertEqual(len(messages),3)
        finally:server.shutdown();server.server_close()

    def test_05_interrupted_delivery_is_unknown(self):
        c=op.db();key=str(uuid.uuid4())
        with c:op.put(c,'mail',key,{'id':key,'at':time.time()-200,'status':'sending'})
        op.dispatch({'action':'tick','config':{},'alerts':[]})
        self.assertEqual(op.get(c,'mail',key)['status'],'unknown')
        with self.assertRaises(ValueError):op.dispatch({'action':'mailRetry','id':key})

    def test_06_force_kill_and_permission_guard(self):
        _,h=self.hold()
        with self.assertRaises(ValueError):op.send_signal({**h['identity'],'uid':-1},signal.SIGKILL)
        confirmation=op.dispatch({'action':'prepare','pid':h['identity']['pid']})
        result=op.dispatch({'action':'terminate','confirmation':confirmation['confirmation'],'signal':'KILL'})
        self.assertEqual(result['status'],'exited')
        self.assertEqual(self.wait_stopped(h)['status'],'failed')

if __name__=='__main__':unittest.main(verbosity=2)
