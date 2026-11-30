import configparser
import copy
import threading
import time
import unittest
from unittest.mock import Mock,patch

from pycommander.outlookkeys import (OUTLOOK_TRIGGER_KEYS,OutlookForeground,OutlookKeyRouter,
    OutlookKeyService,default_outlook_settings,read_outlook_settings,write_outlook_settings,
    validate_outlook_settings,outlook_trigger_vk)


class OutlookKeyTests(unittest.TestCase):
    def setUp(self):
        self.settings=default_outlook_settings();self.settings['enabled']=True
        self.router=OutlookKeyRouter(self.settings)
        self.target=OutlookForeground(100,10,'OUTLOOK.EXE','rctrl_renwnd32')
        self.other=OutlookForeground(200,20,'editor.exe','Editor')

    def press(self,key='F1',context=None,**kw):
        return self.router.event(OUTLOOK_TRIGGER_KEYS[key],True,context or self.target,**kw)

    def release(self,key='F1',context=None,**kw):
        return self.router.event(OUTLOOK_TRIGGER_KEYS[key],False,context or self.target,**kw)

    def test_defaults_are_opt_in_and_match_requested_keys(self):
        value=default_outlook_settings();self.assertFalse(value['enabled'])
        self.assertEqual([(r['key'],r['target'][-1],r['enabled']) for r in value['bindings']],
            [('F1','5',True),('F2','6',True),('F3','3',True),('F4','4',False),('`','9',True)])
        self.assertEqual(OUTLOOK_TRIGGER_KEYS['`'],0xc0)

    def test_default_objects_are_independent(self):
        a=default_outlook_settings();a['bindings'][0]['target']='Ctrl+Shift+1'
        self.assertEqual(default_outlook_settings()['bindings'][0]['target'],'Ctrl+Shift+5')

    def test_below_escape_uses_physical_scan_code_not_layout_character(self):
        self.assertEqual(outlook_trigger_vk(0xde,0x29,0),0xc0)
        self.assertEqual(outlook_trigger_vk(0xc0,0x28,0),0)
        self.assertEqual(outlook_trigger_vk(0x70,0x3b,0),0x70)

    def test_send_failure_pauses_without_replaying_the_action(self):
        service=OutlookKeyService();service.state='on';service._router=self.router
        service._api=Mock();service._api.foreground.return_value=self.target
        service._api.modifiers_down.return_value=False
        service._api.chord.side_effect=OSError(13,'synthetic fixture')
        service._queue.put((time.monotonic(),(self.target,'Ctrl+Shift+5')))
        worker=threading.Thread(target=service._send);worker.start()
        worker.join(.04);service._stop.set();worker.join(.2)
        self.assertEqual(service.state,'send-error');self.assertEqual(service.error_code,13)
        self.assertFalse(self.router.accepting);self.assertEqual(service._api.chord.call_count,1)

    def test_config_round_trip(self):
        config=configparser.ConfigParser();write_outlook_settings(config,self.settings)
        self.assertEqual(read_outlook_settings(config),self.settings)
        self.assertEqual(read_outlook_settings(configparser.ConfigParser()),default_outlook_settings())

    def test_malformed_config_fails_instead_of_enabling_defaults(self):
        config=configparser.ConfigParser();config['outlook_hotkeys']={'enabled':'true','bindings':'{'}
        with self.assertRaises(ValueError):read_outlook_settings(config)
        config['outlook_hotkeys']={'enabled':'not-a-bool'}
        with self.assertRaises(ValueError):read_outlook_settings(config)

    def test_invalid_and_duplicate_bindings_rejected(self):
        for key,value in [('key','A'),('target','Alt+F4'),('enabled','true')]:
            settings=copy.deepcopy(self.settings);settings['bindings'][0][key]=value
            with self.assertRaises(ValueError):validate_outlook_settings(settings)
        self.settings['bindings'].append(dict(self.settings['bindings'][0]))
        with self.assertRaisesRegex(ValueError,'unique'):validate_outlook_settings(self.settings)

    def test_scope_requires_process_and_class_not_just_class_or_title(self):
        self.assertTrue(self.target.allowed())
        self.assertTrue(OutlookForeground(100,10,'olk.exe','Outlook Host').allowed())
        for exe,cls in [('editor.exe','rctrl_renwnd32'),('outlook.exe','#32770'),
                        ('msedge.exe','Outlook Host'),('ApplicationFrameHost.exe','Outlook Host')]:
            self.assertFalse(OutlookForeground(100,10,exe,cls).allowed())
        self.assertFalse(OutlookForeground(0,0,'outlook.exe','rctrl_renwnd32').allowed())

    def test_runs_once_after_release_not_down(self):
        self.assertEqual(self.press(),(True,None))
        self.assertEqual(self.release(),(True,(self.target,'Ctrl+Shift+5')))
        self.assertEqual(self.release(),(False,None))

    def test_long_press_never_repeats_quick_steps(self):
        for _ in range(100):self.assertEqual(self.press(),(True,None))
        self.assertEqual(self.release()[1],(self.target,'Ctrl+Shift+5'))

    def test_non_outlook_is_never_suppressed(self):
        self.assertEqual(self.press(context=self.other),(False,None))
        self.assertEqual(self.release(context=self.other),(False,None))

    def test_outside_down_then_focus_inside_repeat_is_not_captured(self):
        self.press(context=self.other)
        self.assertEqual(self.press(),(False,None))
        self.assertEqual(self.release(),(False,None))
        self.assertEqual(self.press(),(True,None))

    def test_focus_change_cancels_action_but_swallows_matched_key_up(self):
        self.press();self.assertEqual(self.release(context=self.other),(True,None))

    def test_leave_and_return_foreground_epoch_cancels_action(self):
        self.press()
        returned=OutlookForeground(100,10,'OUTLOOK.EXE','rctrl_renwnd32',2)
        self.assertEqual(self.release(context=returned),(True,None))

    def test_modifier_and_other_key_cancel_pending_action(self):
        self.press();self.router.event(0x10,True,self.target)
        self.assertEqual(self.release(),(True,None))
        self.press();self.router.event(ord('X'),True,self.target)
        self.assertEqual(self.release(),(True,None))

    def test_overlapping_triggers_do_not_archive_twice(self):
        self.press();self.press('F2')
        self.assertEqual(self.release(),(True,None));self.assertEqual(self.release('F2'),(True,None))

    def test_modified_keys_and_tilde_pass_through(self):
        self.assertEqual(self.press(modifiers=True),(False,None));self.release()
        self.assertEqual(self.press('`',modifiers=True),(False,None));self.release('`')
        self.assertEqual(self.press('`'),(True,None))
        self.assertEqual(self.release('`')[1][1],'Ctrl+Shift+9')

    def test_disabled_and_unknown_keys_pass_through(self):
        self.assertEqual(self.press('F4'),(False,None))
        self.assertEqual(self.router.event(65,True,self.target),(False,None))

    def test_injected_input_is_not_captured_or_retained(self):
        self.assertEqual(self.press(injected=True),(False,None))
        self.assertEqual(self.router.pressed,set());self.assertEqual(self.router.captured,{})

    def test_disabled_global_and_cancel_drop_actions(self):
        self.router=OutlookKeyRouter(default_outlook_settings())
        self.assertEqual(self.press(),(False,None))
        self.router=OutlookKeyRouter(self.settings);self.press();self.router.cancel()
        self.assertEqual(self.release(),(True,None))

    def test_service_import_and_disabled_start_do_not_touch_windows(self):
        service=OutlookKeyService()
        with patch('pycommander.outlookkeys.WinOutlookAPI') as api:
            service.start(default_outlook_settings());service.stop();api.assert_not_called()
        self.assertEqual(service.state,'off')

    def test_non_windows_does_not_install_hook(self):
        service=OutlookKeyService()
        with patch('pycommander.outlookkeys.os.name','posix'),patch('pycommander.outlookkeys.WinOutlookAPI') as api:
            service.start(self.settings);api.assert_not_called()
        self.assertEqual(service.state,'windows-only');service.stop()

    def test_thread_start_failure_does_not_break_startup_or_shutdown(self):
        service=OutlookKeyService()
        with patch('pycommander.outlookkeys.os.name','nt'),patch.object(threading.Thread,'start',side_effect=RuntimeError('fixture')):
            service.start(self.settings)
        self.assertEqual(service.state,'hook-error')
        self.assertFalse(service._thread.is_alive());service.stop()
        self.assertEqual(service.state,'off')

    def test_dispatch_rechecks_focus_age_modifiers_and_stop(self):
        for changed,age,modified,stopped in [(True,0,False,False),(False,1,False,False),
                                            (False,0,True,False),(False,0,False,True),
                                            (False,0,False,False)]:
            service=OutlookKeyService();service.state='on';service._router=self.router
            api=service._api=Mock();api.foreground.return_value=self.other if changed else self.target
            api.modifiers_down.return_value=modified
            api.chord.side_effect=lambda _key:service._stop.set()
            service._queue.put((time.monotonic()-age,(self.target,'Ctrl+Shift+5')))
            if stopped:service._stop.set()
            worker=threading.Thread(target=service._send);worker.start()
            worker.join(.04);service._stop.set();worker.join(.2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(api.chord.call_count,int(not(changed or age or modified or stopped)))


if __name__=='__main__':unittest.main()
