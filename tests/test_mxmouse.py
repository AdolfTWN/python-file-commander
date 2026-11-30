import argparse
import ast
import configparser
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock,patch

from pycommander.mxmouse import (MXButtonRouter,MXMouseService,default_mx_settings,
    validate_mx_settings,read_mx_settings,write_mx_settings)
from pycommander.mxnative import MX_NATIVE_WORKER


class MouseConfigRouterTests(unittest.TestCase):
    def setUp(self):
        self.settings=default_mx_settings();self.settings['enabled']=True
        self.router=MXButtonRouter(self.settings);self.focus=(100,1)

    def test_defaults_opt_in_and_independent(self):
        value=default_mx_settings();self.assertFalse(value['enabled']);self.assertFalse(value['native_inverted'])
        self.assertEqual([(r['button'],r['target']) for r in value['bindings']],
                         [('Middle','Ctrl+W'),('Back','Escape'),('Forward','Right Arrow')])
        value['bindings'][0]['target']='Escape'
        self.assertEqual(default_mx_settings()['bindings'][0]['target'],'Ctrl+W')

    def test_config_roundtrip(self):
        config=configparser.ConfigParser();self.assertEqual(read_mx_settings(config),default_mx_settings())
        write_mx_settings(config,self.settings);self.assertEqual(read_mx_settings(config),self.settings)
        config['mx_mouse']['bindings']='{}'
        with self.assertRaises(ValueError):read_mx_settings(config)

    def test_rejects_corrupt_data_instead_of_enabling(self):
        for key,value in [('enabled',1),('native_inverted','true'),('bindings',None)]:
            bad=copy.deepcopy(self.settings);bad[key]=value
            with self.assertRaises(ValueError):validate_mx_settings(bad)
        for key,value in [('button','Left'),('target','Alt+F4'),('enabled',1)]:
            bad=copy.deepcopy(self.settings);bad['bindings'][0][key]=value
            with self.assertRaises(ValueError):validate_mx_settings(bad)
        bad=copy.deepcopy(self.settings);bad['bindings'][1]['button']='Middle'
        with self.assertRaises(ValueError):validate_mx_settings(bad)

    def test_release_once_for_all_buttons(self):
        for button,target in enumerate(('Ctrl+W','Escape','Right Arrow')):
            for _ in range(20):self.assertEqual(self.router.event(button,True,self.focus),(True,None))
            self.assertEqual(self.router.event(button,False,self.focus),(True,(target,self.focus)))
            self.assertEqual(self.router.event(button,False,self.focus),(False,None))

    def test_modified_injected_disabled_and_other_buttons_pass(self):
        for kw in ({'modifiers':True},{'injected':True}):
            self.assertEqual(self.router.event(0,True,self.focus,**kw),(False,None))
            self.assertEqual(self.router.event(0,False,self.focus,**kw),(False,None))
        for button in (-1,3,4):self.assertEqual(self.router.event(button,True,self.focus),(False,None))
        self.settings['bindings'][0]['enabled']=False
        self.assertEqual(MXButtonRouter(self.settings).event(0,True,self.focus),(False,None))

    def test_focus_epoch_modifiers_and_stop_cancel(self):
        for focus,modifiers,cancel in (((101,1),False,False),((100,2),False,False),
                                       (self.focus,True,False),(self.focus,False,True)):
            self.router.accepting=True;self.router.event(0,True,self.focus)
            if cancel:self.router.accepting=False
            self.assertEqual(self.router.event(0,False,focus,modifiers),(True,None))

    def test_off_never_constructs_windows_api_or_worker(self):
        service=MXMouseService()
        with patch('pycommander.mxmouse.WinMouseAPI',side_effect=AssertionError('unexpected API')):
            service.start(default_mx_settings(),Path('unused'))
        self.assertEqual((service.button_state,service.wheel_state),('off','off'))
        self.assertIsNone(service._thread)

    def test_sender_checks_focus_age_modifiers_and_failure(self):
        for age,focus,modified in ((1,self.focus,False),(0,(101,1),False),(0,self.focus,True)):
            service=MXMouseService();service.button_state='on';service._api=Mock()
            service._api.foreground_token.return_value=focus;service._api.modifiers_down.return_value=modified
            service._queue.put((time.monotonic()-age,('Ctrl+W',self.focus)))
            thread=threading.Thread(target=service._send);thread.start();time.sleep(.02);service._stop.set();thread.join(.2)
            service._api.send_keys.assert_not_called()
        service=MXMouseService();service._router=self.router;service.button_state='on';service._api=Mock()
        service._api.foreground_token.return_value=self.focus;service._api.modifiers_down.return_value=False
        service._api.send_keys.side_effect=OSError(13,'fixture')
        service._queue.put((time.monotonic(),('Ctrl+W',self.focus)))
        thread=threading.Thread(target=service._send);thread.start();time.sleep(.02);service._stop.set();thread.join(.2)
        self.assertEqual(service.button_state,'send-error');self.assertFalse(self.router.accepting)
        self.assertEqual(service.error_code,13)

    def test_failed_thread_start_does_not_break_shutdown(self):
        with patch('pycommander.mxmouse.os.name','nt'),patch.object(threading.Thread,'start',side_effect=RuntimeError('fixture')):
            service=MXMouseService();service.start(self.settings,Path('unused'));service.stop()
        self.assertEqual(service.button_state,'off')

    def test_native_child_deadline_cancel_and_return_codes(self):
        with tempfile.TemporaryDirectory() as raw:
            service=MXMouseService();service._backup=Path(raw)/'original.json';service._restore=False
            service._api=Mock();service._api.options_running.return_value=False
            child=Mock();child.poll.return_value=0;child.returncode=77
            with patch('pycommander.mxmouse.subprocess.Popen',return_value=child) as launch:
                self.assertEqual(service._native_attempt(),'backup-error')
                args=launch.call_args.args[0];self.assertIn(MX_NATIVE_WORKER,args)
                self.assertEqual(args[0],sys.executable)
                self.assertNotIn('--install',args)
            child.poll.return_value=None;service._stop.set()
            with patch('pycommander.mxmouse.subprocess.Popen',return_value=child):
                self.assertEqual(service._native_attempt(),'off')
            child.kill.assert_called_once();child.wait.assert_called_once()
            service._api.options_running.return_value=True
            with patch('pycommander.mxmouse.subprocess.Popen') as launch:
                self.assertEqual(service._native_attempt(),'options-conflict');launch.assert_not_called()


class NativeWheelProtocolTests(unittest.TestCase):
    """Execute the shipping worker policy against an isolated fake HID endpoint.

    Only Win32 I/O is replaced; main/backup/identity/readback code is unchanged.
    """
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.backup=Path(self.temp.name)/'original.json'
        tree=ast.parse(MX_NATIVE_WORKER)
        definitions=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and
                     n.name in ('BackupError','checked_backup','main')]
        self.state=[1,0];self.writes=[];self.endpoints=[{'path':'FAKE_RECEIVER','product':0xc548}]
        self.name='MX Master 3S';self.feature=9;self.mismatch=False;self.closed=0
        owner=self
        class Device:
            def __init__(self,path):self.path=path
            def feature(self,index,feature):
                owner.assertEqual(index,5);owner.assertEqual(feature,0x2150);return owner.feature
            def name(self,index):return owner.name
            def request(self,index,feature,function,params=b''):
                owner.assertEqual(index,5)
                if function==0x20:
                    owner.assertTrue(owner.backup.is_file(),'Write preceded backup')
                    owner.writes.append(tuple(params));owner.state[:]=params[:2]
                    if owner.mismatch:owner.state[1]=0
                return bytes(owner.state)
            def close(self):owner.closed+=1
        self.scope={'argparse':argparse,'Path':Path,'json':json,'os':os,'hashlib':hashlib,
                    'interfaces':lambda:self.endpoints,'Hidpp':Device}
        exec(compile(ast.Module(body=definitions,type_ignores=[]),'shipping-native-policy','exec'),self.scope)

    def tearDown(self):self.temp.cleanup()

    def run_policy(self,restore=False):
        with patch.object(sys,'argv',['worker','--restore' if restore else '--native-inverted','--backup',str(self.backup)]):
            self.scope['main']()

    def test_backup_precedes_write_restore_and_idempotent_reconnect(self):
        self.run_policy();original=self.backup.read_bytes();self.assertEqual(self.writes,[(0,1,0)])
        self.run_policy();self.assertEqual(self.writes,[(0,1,0)]);self.assertEqual(self.backup.read_bytes(),original)
        self.state[:]=[1,0];self.run_policy();self.assertEqual(self.backup.read_bytes(),original)
        self.run_policy(restore=True);self.assertEqual(self.state,[1,0]);self.assertEqual(self.closed,4)
        self.assertNotIn('FAKE_RECEIVER',self.backup.read_text())

    def test_already_inverted_captures_pre_pfc_state_not_factory_defaults(self):
        self.state[:]=[0,1];self.run_policy();self.assertFalse(self.writes)
        saved=json.loads(self.backup.read_text());self.assertEqual((saved['mode'],saved['inverted']),(0,True))

    def test_identity_mismatch_corrupt_backup_and_invalid_mode_never_write(self):
        self.run_policy();saved=json.loads(self.backup.read_text());self.writes.clear();self.state[:]=[1,0]
        for key,value in (('receiver_id','other'),('index',2),('mode',True),('inverted',1),('format',2)):
            bad=dict(saved);bad[key]=value;self.backup.write_text(json.dumps(bad))
            with self.assertRaises(self.scope['BackupError']):self.run_policy()
            self.assertFalse(self.writes)
        self.backup.write_text('{bad')
        with self.assertRaises(self.scope['BackupError']):self.run_policy()
        self.assertFalse(self.writes)

    def test_missing_backup_blocks_restore(self):
        with self.assertRaises(self.scope['BackupError']):self.run_policy(restore=True)
        self.assertFalse(self.writes)

    def test_save_failure_blocks_device_write(self):
        with patch.object(Path,'open',side_effect=OSError(13,'fixture')):
            with self.assertRaises(self.scope['BackupError']):self.run_policy()
        self.assertFalse(self.writes)

    def test_no_receiver_other_product_multiple_wrong_name_or_feature(self):
        cases=(([],None),([{'path':'other','product':1}],None),
               (self.endpoints*2,None),(self.endpoints,'MX Master 3'),(self.endpoints,'MX Master 3S Extra'))
        for endpoints,name in cases:
            self.endpoints=endpoints
            if name:self.name=name
            with self.assertRaises(SystemExit) as stopped:self.run_policy()
            self.assertIn(stopped.exception.code,(75,76));self.assertFalse(self.writes)
        self.endpoints=[{'path':'FAKE_RECEIVER','product':0xc548}];self.name='MX Master 3S';self.feature=0
        with self.assertRaises(SystemExit) as stopped:self.run_policy()
        self.assertEqual(stopped.exception.code,76)

    def test_readback_failure_preserves_original(self):
        self.mismatch=True
        with self.assertRaises(SystemExit) as stopped:self.run_policy()
        self.assertEqual(stopped.exception.code,78);self.assertTrue(self.backup.is_file())


if __name__=='__main__':unittest.main()
