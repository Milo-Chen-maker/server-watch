"""Linux tests: only signal disposable sleep processes created here; sudo is mocked."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import operations as op
import sudo_signal as helper

class SudoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='sudo-tests-')
        self.previous=op.ROOT
        op.ROOT=Path(self.tmp.name)
        self.child=subprocess.Popen(['sleep','60'])
        self.target=op.identity(self.child.pid)

    def tearDown(self):
        if self.child.poll() is None:self.child.terminate()
        self.child.wait(timeout=5)
        op.ROOT=self.previous
        self.tmp.cleanup()

    def prepare(self,foreign=True):
        identity={**self.target,'uid':self.target['uid']+1} if foreign else self.target
        with patch.object(op,'identity',return_value=identity),patch.object(op,'snapshot',return_value={'processes':[{'pid':self.child.pid,'gpuId':0,'user':'fixture','command':'sleep'}]}):
            return op.dispatch({'action':'prepare','pid':self.child.pid})

    def test_missing_password_preserves_confirmation(self):
        prepared=self.prepare()
        self.assertTrue(prepared['requiresSudo'])
        self.assertTrue(prepared['sudoUser'])
        with self.assertRaises(helper.SudoError) as error:
            op.dispatch({'action':'terminate','confirmation':prepared['confirmation'],'signal':'TERM'})
        self.assertEqual(error.exception.code,'SUDO_REQUIRED')
        self.assertIsNotNone(op.get(op.db(),'confirmation',prepared['confirmation']))
        self.assertIsNone(self.child.poll())

    def test_wrong_password_retry_is_bounded_and_not_persisted(self):
        prepared=self.prepare();password='test-only-never-persist-123'
        with patch.object(helper.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'',password)):
            for _ in range(3):
                with self.assertRaises(helper.SudoError) as error:
                    op.dispatch({'action':'terminate','confirmation':prepared['confirmation'],'signal':'TERM','sudoPassword':password})
                self.assertEqual(error.exception.code,'SUDO_AUTH_FAILED')
                self.assertNotIn(password,str(error.exception))
        self.assertIsNone(op.get(op.db(),'confirmation',prepared['confirmation']))
        self.assertNotIn(password.encode(),(op.ROOT/'operations.sqlite').read_bytes())
        self.assertIsNone(self.child.poll())

    def test_sudo_password_uses_stdin_only(self):
        password='test-only-password'
        with patch.object(helper.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'SIGNAL_SENT\n','')) as run:
            helper.sudo_signal(self.target,signal.SIGTERM,password)
            args,kwargs=run.call_args
            self.assertEqual(kwargs['input'],password+'\n')
            self.assertNotIn(password,json.dumps(args))
            self.assertNotIn(password,json.dumps(kwargs['env']))
            self.assertFalse(kwargs.get('shell',False))
            self.assertIn('-I',args[0]);self.assertIn('-k',args[0])

    def test_permission_denied_prompts_then_retries(self):
        prepared=self.prepare(foreign=False)
        with patch.object(op,'send_signal',side_effect=PermissionError()):
            with self.assertRaises(helper.SudoError) as error:
                op.dispatch({'action':'terminate','confirmation':prepared['confirmation'],'signal':'TERM'})
        self.assertEqual(error.exception.code,'SUDO_REQUIRED')
        self.assertTrue(op.get(op.db(),'confirmation',prepared['confirmation'])['requiresSudo'])
        with patch.object(op,'sudo_signal') as send,patch.object(op,'alive',return_value=False):
            result=op.dispatch({'action':'terminate','confirmation':prepared['confirmation'],'signal':'TERM','sudoPassword':'test-only'})
        send.assert_called_once_with(self.target,signal.SIGTERM,'test-only')
        self.assertEqual(result['status'],'exited')
        self.assertIsNone(op.get(op.db(),'confirmation',prepared['confirmation']))

    def test_helper_rechecks_identity_and_signals_only_fixture(self):
        def invoke(target,sig=signal.SIGTERM):
            return subprocess.run(['/usr/bin/python3','-I','-c',helper.SIGNAL_PROGRAM,json.dumps(target),str(int(sig)),json.dumps([os.getpid()])],capture_output=True,text=True)
        self.assertEqual(invoke({**self.target,'startTicks':'0'}).returncode,62)
        self.assertIsNone(self.child.poll())
        self.assertEqual(invoke(self.target,signal.SIGSTOP).returncode,61)
        self.assertEqual(invoke(op.identity(os.getpid())).returncode,61)
        self.assertEqual(invoke(self.target).stdout.strip(),'SIGNAL_SENT')
        self.child.wait(timeout=5)

if __name__=='__main__':unittest.main(verbosity=2)
