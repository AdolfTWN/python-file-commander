import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from pycommander.debuglog import DiagnosticLog,diagnostic_records,diagnostic_summary
from pycommander.filelaunch import ExternalOpenJobs
from pycommander.nativecrash import ProcessSessionJournal


class FileLaunchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.log=DiagnosticLog('test',self.root,automatic=True)
        self.journal=ProcessSessionJournal(self.root,'test',self.log.session,self.log._recover_native_record)
        self.assertTrue(self.journal.start());self.log._session_journal=self.journal
        self.jobs=None

    def tearDown(self):
        if self.jobs:self.jobs.close()
        self.log.close();self.temp.cleanup()

    def broker(self,body,timeout=2):
        worker='import sys,json,time,os\nfrom pathlib import Path\nr=json.loads(sys.stdin.readline())\n'+body
        self.jobs=ExternalOpenJobs(self.log,timeout=timeout,worker=worker);return self.jobs

    def until(self):
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            result=self.jobs.poll()
            if result:return result
            time.sleep(.01)
        self.fail('Open fixture did not finish')

    def test_request_is_durable_before_child_can_exit_and_paths_never_logged(self):
        jobs=self.broker('Path(r["result"]).write_text(json.dumps({"status":"dispatched"}))')
        private=self.root/'PRIVATE-NDA.docx'
        self.assertTrue(jobs.start(private));result=self.until()
        self.assertEqual(result['status'],'dispatched')
        records=diagnostic_records(self.log.snapshot(automatic=True))
        self.assertEqual([r['event'] for r in records],['session.started','file.open.requested','file.open.dispatched'])
        self.assertNotIn('PRIVATE',self.log.snapshot(automatic=True)+self.journal.path.read_text())
        self.assertIsNone(self.journal.state['pending_open'])
        self.assertIn('not confirmed',diagnostic_summary(records[-1]))

    def test_lost_helper_and_bad_result_are_explicit_errors_not_pfc_exit(self):
        jobs=self.broker('os._exit(17)');self.assertTrue(jobs.start(self.root/'fake.docx'))
        self.assertEqual(self.until()['exit_code'],17)
        self.assertIn('file.open.helper-exited',self.log.snapshot(automatic=True))

    def test_timeout_and_cancel_stop_only_owned_helper(self):
        jobs=self.broker('time.sleep(10)',timeout=.06)
        self.assertTrue(jobs.start(self.root/'fake.docx'));child=jobs.job['process']
        self.assertEqual(self.until()['status'],'timeout');child.wait(timeout=2)
        self.assertTrue(jobs.start(self.root/'fake.docx'));child=jobs.job['process'];jobs.close()
        child.wait(timeout=2);self.assertIsNone(jobs.job)
        self.assertIn('file.open.cancelled',self.log.snapshot(automatic=True))

    def test_slow_records_once_and_duplicate_open_not_replayed(self):
        jobs=self.broker('time.sleep(10)',timeout=20);self.assertTrue(jobs.start(self.root/'fake.docx'))
        self.assertFalse(jobs.start(self.root/'another.docx'))
        jobs.job['started']-=6;jobs.poll();jobs.poll()
        rows=diagnostic_records(self.log.snapshot(automatic=True))
        self.assertEqual(sum(r['event']=='file.open.slow' for r in rows),1)
        self.assertEqual(self.journal.state['pending_open']['suffix'],'.docx')

    def test_native_crash_dump_not_required_for_recovery(self):
        # A raw exit bypasses exception handlers/faulthandler, like an OS kill.
        script='''
from pycommander.debuglog import DiagnosticLog
from pycommander.nativecrash import ProcessSessionJournal
import sys,os
log=DiagnosticLog('old-version',sys.argv[1],automatic=True)
j=ProcessSessionJournal(sys.argv[1],'old-version',log.session,log._recover_native_record)
assert j.start()
j.activity(action={'action':'Open associated document','phase':'shell-dispatch','suffix':'.docx'},pending={'phase':'shell-dispatch','suffix':'.docx'})
os._exit(23)
'''
        child_dir=self.root/'child'
        result=subprocess.run([sys.executable,'-c',script,str(child_dir)])
        self.assertEqual(result.returncode,23)
        observer=DiagnosticLog('new-version',child_dir,automatic=True)
        try:
            j=ProcessSessionJournal(child_dir,'new-version',observer.session,observer._recover_native_record)
            j.recover();j.recover()
            rows=[r for r in diagnostic_records(observer.snapshot(automatic=True)) if r['event']=='process.unclean_exit']
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['version'],'old-version')
            self.assertEqual(rows[0]['pending_open']['suffix'],'.docx')
            self.assertIn('unknown',diagnostic_summary(rows[0]))
            self.assertNotIn('process.native_crash',observer.snapshot(automatic=True))
        finally:observer.close()

    def test_live_session_excluded_clean_exit_removed_and_torn_last_line_safe(self):
        observed=[]
        other=ProcessSessionJournal(self.root,'other','abcdef123456',lambda row:observed.append(row) or True)
        other.recover();self.assertFalse(observed)
        self.journal.close();other.recover();self.assertFalse(observed)
        path=self.root/'pfc-session-ffffffffffff.jsonl'
        path.write_text(json.dumps({'version':'old','session':'ffffffffffff','started_at':'2026-12-02T13:05:00+00:00'})+'\n'+
            json.dumps({'updated_at':'2026-12-02T13:05:05+00:00','pending_open':{'suffix':'.docx'}})+'\n{"broken":')
        other.recover();self.assertEqual(len(observed),1);self.assertFalse(path.exists())


if __name__=='__main__':unittest.main()
