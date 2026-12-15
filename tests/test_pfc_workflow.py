import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

TOOLS = Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0, str(TOOLS))
import pfc_workflow as workflow
import pfc_vm_runner as vm
import pfc_windows_worker as worker


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = workflow.Store(self.temp.name)

    def complete(self, seconds=10, kind='bugfix', scope='same', status='passed'):
        run = self.store.start(kind)
        self.store.stage(run['id'], 'test', status, seconds, scope=scope)
        run.update(started=run['started']-seconds, ended=run['started'], status=status)
        self.store.save(run)
        return run

    def test_unknown_tokens_and_empty_run_not_passed(self):
        run = self.store.start('bugfix')
        self.assertIsNone(self.store.report(run['id'])['usage'])
        with self.assertRaises(ValueError): self.store.finish(run['id'], 'passed')

    def test_phase_transitions_and_bootstrap_compatibility(self):
        run = self.store.start('maintenance')
        for key in ('phases', 'active_phase', 'phase_started'):
            del run[key]
        self.store.save(run)
        self.store.mark(run['id'], 'validation')
        self.store.stage(run['id'], 'test', 'passed', 1)
        result = self.store.finish(run['id'], 'passed')
        self.assertEqual([p['phase'] for p in result['phases']], ['unclassified', 'validation'])
        self.assertTrue(all(p['seconds'] >= 0 for p in result['phases']))
        with self.assertRaises(ValueError): self.store.finish(run['id'], 'passed')
        with self.assertRaises(ValueError): self.store.mark(run['id'], 'release')

    def test_only_matching_success_compares(self):
        self.complete(seconds=50, status='blocked')
        self.complete(seconds=30, scope='different')
        self.complete(seconds=20)
        current = self.complete(seconds=10)
        report = self.store.report(current['id'])
        self.assertEqual(report['comparison']['samples'], 1)
        self.assertEqual(report['comparison']['elapsed_change_percent'], -50)
        self.assertEqual(report['comparison']['tokens'], 'unknown or incomparable')

    def test_environment_mismatch_excluded(self):
        prior = self.complete()
        prior['environment']['host'] = 'different'
        self.store.save(prior)
        result = self.store.report(self.complete()['id'])
        self.assertEqual(result['comparison']['status'], 'no comparable baseline')

    def test_retry_recovered_but_unresolved_block_prevents_pass(self):
        run = self.store.start('bugfix')
        self.store.stage(run['id'], 'test', 'failed', 1)
        self.store.stage(run['id'], 'test', 'passed', 1)
        self.assertEqual(self.store.finish(run['id'], 'passed')['retries'], 1)
        run = self.store.start('bugfix')
        self.store.stage(run['id'], 'windows', 'blocked', 1)
        with self.assertRaises(ValueError): self.store.finish(run['id'], 'passed')

    def test_stage_compare_even_when_vm_blocks(self):
        prior = self.complete(seconds=20)
        current = self.store.start('bugfix')
        self.store.stage(current['id'], 'test', 'passed', 10, scope='same')
        self.store.stage(current['id'], 'windows', 'blocked', 1)
        result = self.store.finish(current['id'], 'blocked')
        self.assertEqual(result['stage_comparisons'][0]['change_percent'], -50)
        self.assertEqual(result['comparison']['status'], 'no comparable baseline')

    def test_official_usage_only_and_subset_not_double_counted(self):
        events = [json.dumps({'type':'turn.completed','usage':{
            'input_tokens':100,'cached_input_tokens':80,'output_tokens':10}}),
            json.dumps({'type':'event_msg','payload':{'info':{'total_token_usage':999}}}), 'bad']
        result = workflow.parse_usage(events)
        self.assertEqual(result['input_tokens'], 100)
        self.assertEqual(result['cached_input_tokens'], 80)
        self.assertEqual(result['output_tokens'], 10)
        self.assertIsNone(result['reasoning_output_tokens'])
        self.assertIsNone(workflow.parse_usage(['{}']))
        with self.assertRaises(ValueError):
            workflow.parse_usage([json.dumps({'type':'turn.completed','usage':{'input_tokens':1,'cached_input_tokens':5,'output_tokens':0}})])

    def test_usage_requires_full_same_model_effort(self):
        old = self.complete()
        old.update(model='fixture', effort='fixture', coverage='full', usage={'input_tokens':100, 'output_tokens':50})
        self.store.save(old)
        new = self.complete()
        new.update(model='fixture', effort='fixture', coverage='partial', usage={'input_tokens':50, 'output_tokens':25})
        self.store.save(new)
        self.assertIsInstance(self.store.report(new['id'])['comparison']['tokens'], str)
        new['coverage'] = 'full'; self.store.save(new)
        self.assertEqual(self.store.report(new['id'])['comparison']['tokens']['output_tokens']['change_percent'], -50)

    def test_command_output_is_private_and_timeout_is_failure(self):
        run = self.store.start('validation')
        result = workflow.run_command(self.store, run['id'], 'fixture',
                                      [sys.executable, '-c', 'print("private-fixture")'])
        self.assertEqual(result['status'], 'passed')
        self.assertNotIn('private-fixture', json.dumps(result))
        result = workflow.run_command(self.store, run['id'], 'timeout',
                                      [sys.executable, '-c', 'import time; time.sleep(10)'], timeout=.05)
        self.assertEqual(result['status'], 'timeout')

    def test_profiles_include_source_portable_and_no_shell(self):
        selected = workflow.checks('tooltip')
        self.assertIn('tooltip-source', [label for label, _ in selected])
        self.assertIn('tooltip-portable', [label for label, _ in selected])
        self.assertEqual(selected[1][1][2], sys.executable)
        self.assertGreater(len(workflow.checks('full')), len(selected))

    def test_release_gate_requires_mirror_proof(self):
        import re
        from pycommander import app
        version = re.search(r'__version__ = "([0-9.]+)"', (workflow.ROOT/'pycommander/__init__.py').read_text())[1]
        portable = (workflow.ROOT/'pfc.py').read_bytes()
        for proof, expected in [('missing proof', 'blocked'),
                                ('Verified: GitHub and GitLab branch/tag references match.', 'passed')]:
            run = self.store.start('release')
            responses = [b'', b'fixture-head',
                         ('fixture-head\trefs/heads/main\nfixture-head\trefs/tags/v'+version).encode(),
                         b'[{"databaseId":1,"status":"completed","conclusion":"success"}]', proof.encode()]
            with patch.object(workflow.subprocess, 'check_output', side_effect=responses), \
                    patch.object(app, 'fetch_pfc_update', return_value=(version, portable)):
                self.assertEqual(workflow.release_check(self.store, run['id'])['status'], expected)

    def test_live_usage_is_partial_and_not_accumulated_twice(self):
        events = Path(self.temp.name)/'events.jsonl'
        events.write_text(json.dumps({'type':'turn.completed','usage':{'input_tokens':8,'output_tokens':2}})+'\n')
        run = self.store.start('maintenance')
        run['events_path'] = str(events)
        self.store.save(run)
        first = self.store.report(run['id'])
        second = self.store.report(run['id'])
        self.assertEqual(first['usage'], second['usage'])
        self.assertEqual(second['usage_coverage'], 'partial')

    def test_changing_source_during_suite_fails(self):
        run = self.store.start('maintenance')
        with patch.object(workflow, 'source_fingerprint', side_effect=['before','after']), \
                patch.object(workflow, 'run_command', return_value={'status':'passed'}):
            result = workflow.run_tests(self.store, run['id'], 'workflow', 1, 5)
        self.assertEqual(result['status'], 'failed')


class VmRunnerTests(unittest.TestCase):
    def test_scheduled_task_limit_covers_explicit_endurance_but_remains_bounded(self):
        from xml.etree import ElementTree
        namespace={'t':'http://schemas.microsoft.com/windows/2004/02/mit/task'}
        for duration,expected in ((100,1200),(3930,3930),(999999,11280)):
            root=ElementTree.fromstring(vm.task_xml('C:\\PFC-Test\\fixture',duration))
            self.assertEqual(root.find('t:Settings/t:ExecutionTimeLimit',namespace).text,f'PT{expected}S')

    def test_endurance_arguments_are_fixed_bounded_and_do_not_enable_arbitrary_flags(self):
        checks=['interaction_soak_check.py']
        valid={'interaction_soak_check.py':['--seconds','3600']}
        self.assertEqual(worker.validate_check_arguments(checks,valid),valid)
        for arguments in ({'other.py':['--seconds','10']},
                          {'interaction_soak_check.py':['--stop-file','somewhere']},
                          {'interaction_soak_check.py':['--seconds','10801']},
                          {'interaction_soak_check.py':['--seconds','-1']},
                          {'interaction_soak_check.py':['--seconds','1e4']},
                          {'interaction_soak_check.py':['--seconds',10]},[],):
            with self.subTest(arguments=arguments),self.assertRaises(ValueError):
                worker.validate_check_arguments(checks,arguments)
        self.assertEqual(worker.validate_check_arguments(checks),{})

    def test_atomic_report_retries_transient_sharing_and_preserves_old_json(self):
        with tempfile.TemporaryDirectory() as raw:
            path=Path(raw)/'result.json';worker.atomic_report(path,{'status':'running'})
            original=Path.replace;attempts=[]
            def replace(source,target):
                attempts.append(1)
                if len(attempts)<3:
                    self.assertEqual(json.loads(path.read_text()),{'status':'running'})
                    raise PermissionError('sharing violation')
                return original(source,target)
            with patch.object(Path,'replace',autospec=True,side_effect=replace),patch.object(worker.time,'sleep'):
                worker.atomic_report(path,{'status':'passed'})
            self.assertEqual(len(attempts),3)
            self.assertEqual(json.loads(path.read_text()),{'status':'passed'})

    def test_atomic_report_permanent_permission_failure_is_bounded(self):
        with tempfile.TemporaryDirectory() as raw:
            path=Path(raw)/'result.json';worker.atomic_report(path,{'status':'running'})
            with patch.object(Path,'replace',side_effect=PermissionError) as replace,patch.object(worker.time,'sleep'):
                with self.assertRaises(PermissionError):worker.atomic_report(path,{'status':'passed'})
            self.assertEqual(replace.call_count,8)
            self.assertEqual(json.loads(path.read_text()),{'status':'running'})

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = workflow.Store(self.temp.name)
        self.run = self.store.start('validation')['id']
        self.leases = MagicMock()
        self.leases.request_lease.return_value = {'result':'granted', 'lease':{'lease_id':'fixture','vm_id':'vm2'}}
        self.leases.release.return_value = {'result':'released'}
        self.leases.wait_for_lease.return_value = {'result':'waiting'}
        self.leases.cancel.return_value = {'result':'cancelled'}
        self.specs = MagicMock(); self.specs.VM_SPECS = {'vm2':MagicMock(vm_id='vm2')}
        self.desktop = MagicMock()
        self.desktop.inspect_login_screen.return_value = ('unknown', None, None)
        modules = {'vm_lease': self.leases, 'vm_pool_config': self.specs, 'vm_desktop': self.desktop}
        self.modules = patch.object(vm.importlib, 'import_module', side_effect=modules.__getitem__)
        self.modules.start(); self.addCleanup(self.modules.stop)

    def test_qga_failure_blocks_before_deploy_and_releases(self):
        with patch.object(vm, 'Guest') as guest, patch.object(vm.subprocess, 'run') as command:
            guest.return_value.execute.side_effect = vm.Blocked('guest-exec-unavailable')
            command.return_value.returncode = 0
            result = vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            self.assertEqual(result['status'], 'blocked')
            self.assertEqual(result['reason'], 'guest-exec-unavailable')
            guest.return_value.put.assert_not_called()
            self.desktop.prepare_desktop.assert_not_called()
            self.leases.release.assert_called_once_with('fixture')
            self.assertEqual(guest.call_args.args[1].vm_id, 'vm2')

    def test_queue_never_touches_guest(self):
        self.leases.request_lease.return_value = {'result':'waiting','request':{'request_id':'queued'}}
        with patch.object(vm, 'Guest') as guest:
            result = vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            guest.assert_not_called()
            self.leases.cancel.assert_called_once_with('queued')
            self.leases.wait_for_lease.assert_called_once_with('queued', 60)
            self.leases.release.assert_not_called()
            self.assertEqual(result['reason'], 'vm-pool-busy')

    def test_queue_promotion_racing_cancel_is_released_without_guest_input(self):
        self.leases.request_lease.return_value = {'result':'waiting','request':{'request_id':'queued'}}
        self.leases.cancel.return_value = {'result':'missing'}
        self.leases.wait_for_lease.side_effect = [
            {'result':'waiting'}, {'result':'granted','lease':{'lease_id':'late','vm_id':'vm2'}}]
        with patch.object(vm, 'Guest') as guest, patch.object(vm.subprocess, 'run') as command:
            command.return_value.returncode = 0
            result = vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            guest.assert_not_called()
            self.leases.release.assert_called_once_with('late')
            self.assertEqual(result['cleanup'], [])

    def test_queue_promotion_uses_assigned_vm(self):
        self.leases.request_lease.return_value = {'result':'waiting','request':{'request_id':'queued'}}
        self.leases.wait_for_lease.return_value = {'result':'granted','lease':{'lease_id':'fixture','vm_id':'vm2'}}
        with patch.object(vm, 'Guest') as guest, patch.object(vm.subprocess, 'run') as command:
            guest.return_value.execute.side_effect = vm.Blocked('guest-exec-unavailable')
            command.return_value.returncode = 0
            vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            self.assertEqual(guest.call_args.args[1].vm_id, 'vm2')
            self.leases.release.assert_called_once_with('fixture')
            self.leases.cancel.assert_not_called()

    def test_cleanup_failure_not_pass_and_release_still_attempted(self):
        with patch.object(vm, 'Guest'), patch.object(vm, 'windows_checks', return_value={'status':'passed'}), patch.object(vm.subprocess, 'run', side_effect=OSError):
            result = vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            self.assertEqual(result['status'], 'blocked')
            self.assertIn('network-disable-unconfirmed', result['cleanup'])
            self.leases.release.assert_called_once()

    def test_reused_lease_not_released_or_touched(self):
        self.leases.request_lease.return_value['reused'] = True
        with patch.object(vm, 'Guest') as guest:
            vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            guest.assert_not_called(); self.leases.release.assert_not_called()

    def test_stale_and_incomplete_result_rejected(self):
        for result in ({'request_id':'old','status':'passed'}, {'request_id':'new','status':'passed','tests':[]}):
            with self.assertRaises(vm.Blocked): vm.validate_result(result, 'new', ['tooltip_check.py'])
        for result in (None,[],{'request_id':'new','status':'passed','tests':[None]}):
            with self.assertRaises(vm.Blocked):vm.validate_result(result,'new',['tooltip_check.py'])

    def test_report_retry_is_bounded_read_only_and_keeps_validation(self):
        guest=MagicMock();valid={'request_id':'new','status':'passed','tests':[{'check':'tooltip_check.py','exit_code':0}]}
        guest.read.side_effect=[b'',b'{',json.dumps(valid).encode()]
        with patch.object(vm.time,'sleep'):
            self.assertEqual(vm.read_test_result(guest,'result.json','new',['tooltip_check.py']),valid)
        self.assertEqual(guest.read.call_count,3);guest.execute.assert_not_called();guest.put.assert_not_called()
        guest.read.side_effect=None;guest.read.return_value=b''
        with patch.object(vm.time,'sleep'),self.assertRaisesRegex(vm.Blocked,'guest-result-invalid-json'):
            vm.read_test_result(guest,'result.json','new',['tooltip_check.py'])
        guest.read.return_value=json.dumps(dict(valid,request_id='old')).encode()
        guest.read.reset_mock()
        with patch.object(vm.time,'sleep'), self.assertRaisesRegex(vm.Blocked,'stale-result'):
            vm.read_test_result(guest,'result.json','new',['tooltip_check.py'])
        self.assertEqual(guest.read.call_count, 3)

    def test_wrong_request_never_passes_and_retry_only_reads_current_path(self):
        guest = MagicMock()
        checks = ['interaction_soak_check.py']
        stale = dict(request_id='old', status='passed', tests=[dict(check=checks[0], exit_code=0)])
        current = dict(request_id='new', status='running', tests=[])
        guest.read.side_effect = [json.dumps(stale), json.dumps(current)]
        with patch.object(vm.time, 'sleep'):
            result = vm.read_test_result(guest, 'new/result.json', 'new', checks)
        self.assertEqual(result, current)
        self.assertEqual([c.args for c in guest.read.call_args_list], [('new/result.json',)]*2)
        guest.close.assert_called_once()
        guest.execute.assert_not_called()
        guest.put.assert_not_called()

    def test_report_retry_never_masks_lease_loss_or_incomplete_success(self):
        for error, response in [('lease-lost', vm.Blocked('lease-lost')),
                                ('incomplete-test-results', json.dumps(dict(
                                    request_id='new', status='passed', tests=[dict(check='a', exit_code=False)])))]:
            guest = MagicMock()
            guest.read.side_effect = [json.dumps({'request_id':'old'}), response]
            with patch.object(vm.time, 'sleep'), self.assertRaisesRegex(vm.Blocked, error):
                vm.read_test_result(guest, 'new/result.json', 'new', ['a'])
            self.assertEqual(guest.read.call_count, 2)

    def test_lost_lease_prevents_socket_access(self):
        self.leases.snapshot.return_value = {'vms':{'vm2':{'active':{'lease_id':'other'}}}}
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(vm.socket, 'socket') as sock, self.assertRaises(vm.Blocked):
            guest.call('guest-ping')
        sock.assert_not_called()

    def test_compressed_image_transfer_checks_original_bytes(self):
        import base64
        import zlib
        data = b'BM'+bytes(range(256))*100
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        payload = dict(size=len(data), sha256=workflow.digest(data),
                       data=base64.b64encode(zlib.compress(data)).decode())
        def reply(): return dict(**{'out-data':base64.b64encode(json.dumps(payload).encode()).decode()})
        with patch.object(guest, 'execute', return_value=reply()):
            self.assertEqual(guest.image_data('fixture.bmp'), data)
        payload['sha256'] = 'wrong'
        with patch.object(guest, 'execute', return_value=reply()), self.assertRaises(vm.Blocked):
            guest.image_data('fixture.bmp')
        with patch.object(guest, 'execute', return_value={'out-truncated':True}), self.assertRaises(vm.Blocked):
            guest.image_data('fixture.bmp')

    def test_no_credentials_in_interactive_task(self):
        xml = vm.task_xml('C:\\PFC-Test\\workflow\\fixture').decode('utf-16')
        self.assertIn('InteractiveToken', xml)
        self.assertIn('LeastPrivilege', xml)
        self.assertNotIn('Password', xml)

    def test_qga_matches_reply_id_and_discards_stale_frames(self):
        self.leases.snapshot.return_value = {'vms':{'vm2':{'active':{'lease_id':'fixture'}}}}
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(vm.socket, 'socket') as sock, patch.object(vm.uuid, 'uuid4') as uid, patch.object(vm.time, 'time_ns', return_value=7):
            uid.return_value.hex = 'expected'
            client = sock.return_value
            client.recv.side_effect = [b'partial stale\xff{"id":"expected-sync","return":7}\n',
                                      b'{"id":"old","return":{}}\n',
                                      b'{"id":"expected","return":{"pid":42}}\n']
            self.assertEqual(guest.call('guest-exec', path='fixture'), {'pid':42})
            request = json.loads(client.sendall.call_args.args[0])
            self.assertEqual(request['id'], 'expected')
            self.assertEqual(client.sendall.call_count, 2)

    def test_qga_timeout_never_replays_execution(self):
        self.leases.snapshot.return_value = {'vms':{'vm2':{'active':{'lease_id':'fixture'}}}}
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(vm.socket, 'socket') as sock, patch.object(vm.uuid, 'uuid4') as uid, patch.object(vm.time, 'time_ns', return_value=7):
            uid.return_value.hex = 'expected'
            client = sock.return_value
            client.recv.side_effect = [b'\xff{"id":"expected-sync","return":7}\n', TimeoutError]
            with self.assertRaisesRegex(vm.Blocked, 'qga-response-timeout: guest-exec'):
                guest.call('guest-exec', path='fixture')
            self.assertEqual(client.sendall.call_count, 2)

    def test_only_undispatched_sync_timeout_is_retried(self):
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(vm.time, 'sleep'), patch.object(guest, '_call', side_effect=[
                vm.Blocked('qga-response-timeout: guest-sync-delimited'), {'pid':42}]) as call:
            self.assertEqual(guest.call('guest-exec', path='fixture'), {'pid':42})
            self.assertEqual(call.call_count, 2)
        with patch.object(guest, '_call', side_effect=vm.Blocked('qga-response-timeout: guest-exec')) as call:
            with self.assertRaises(vm.Blocked):guest.call('guest-exec', path='fixture')
            self.assertEqual(call.call_count, 1)

    def test_report_read_uses_bounded_read_only_execution_channel(self):
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(guest, 'execute', return_value={'out-data':'YWJj'}) as execute:
            self.assertEqual(guest.read('fixture.json'), b'abc')
            self.assertEqual(execute.call_count, 1)
            self.assertEqual(execute.call_args.args[1][-3:], ['fixture.json','0',str(256*1024)])
        with patch.object(guest, 'execute', return_value={'out-data':'YWJj','out-truncated':True}):
            with self.assertRaisesRegex(vm.Blocked,'guest-report-truncated'):guest.read('fixture.json')
        with patch.object(guest, 'execute', return_value={'out-data':'YWJj'}):
            with self.assertRaisesRegex(vm.Blocked,'guest-report-too-large'):guest.read('fixture.json',limit=2)

    def test_staging_is_chunked_below_windows_command_line_limit(self):
        guest = vm.Guest({'lease_id':'fixture'}, self.specs.VM_SPECS['vm2'], self.leases)
        with patch.object(guest, 'execute') as execute:
            guest.put(b'x'*(12*1024+1), 'fixture.py')
            args = [c.args[1] for c in execute.call_args_list]
            self.assertEqual([a[-2] for a in args], ['0', str(12*1024)])
            self.assertLessEqual(max(len(a[-1]) for a in args), 16*1024)
        with patch.object(guest, 'execute') as execute:
            guest.put(b'', 'empty.py')
            self.assertEqual(execute.call_args.args[1][-2:], ['0',''])

    def test_desktop_preparation_failure_blocks_staging_and_releases(self):
        self.desktop.prepare_desktop.side_effect = RuntimeError('desktop-owned-by-other-account')
        with patch.object(vm, 'Guest') as guest, patch.object(vm.subprocess, 'run') as command:
            command.return_value.returncode = 0
            result = vm.run_vm(self.store, self.run, ['tooltip_check.py'])
            self.assertEqual(result['status'], 'blocked')
            self.assertIn('desktop-owned-by-other-account', result['reason'])
            self.desktop.prepare_desktop.assert_called_once_with(guest.return_value, timeout=120)
            guest.return_value.put.assert_not_called()
            self.leases.release.assert_called_once_with('fixture')

    def test_task_registration_failure_preserves_cleanup_errors(self):
        guest = MagicMock()
        def execute(path, args, **kwargs):
            if path == vm.SCHTASKS:
                raise vm.Blocked('guest-command-failed')
        guest.execute.side_effect = execute
        cleanup = []
        with self.assertRaises(vm.Blocked):
            vm.windows_checks(guest, ['tooltip_check.py'], 5, 5, cleanup)
        self.assertEqual(cleanup, ['task-stop-unconfirmed','task-removal-unconfirmed'])

    def test_child_cleanup_is_bound_to_exact_request_commands(self):
        guest = MagicMock()
        vm.stop_request_checks(guest, r'C:\PFC-Test\workflow\fixture', ['review_compare_check.py'])
        args = guest.execute.call_args.args[1]
        script = args[-1]
        self.assertIn(r'C:\PFC-Test\workflow\fixture\review_compare_check.py pfc', script)
        self.assertIn('$expected -contains $_.CommandLine', script)
        self.assertNotIn('/IM', script)
        self.assertNotIn('Stop-Process -Name', script)

    def test_endurance_cleanup_matches_exact_duration(self):
        guest = MagicMock()
        name = 'interaction_soak_check.py'
        vm.stop_request_checks(guest, r'C:\PFC-Test\workflow\fixture', [name], {name:['--seconds','10800']})
        script = guest.execute.call_args.args[1][-1]
        self.assertIn(r"C:\PFC-Test\workflow\fixture\interaction_soak_check.py pfc --seconds 10800'", script)
        self.assertIn('$expected -contains $_.CommandLine', script)

    def test_blank_display_does_not_wake_an_unverified_desktop(self):
        guest = MagicMock()
        self.desktop.inspect_login_screen.return_value = ('blank', None, None)
        self.desktop.session_status.return_value = {'ready':False, 'account':'other'}
        with self.assertRaisesRegex(vm.Blocked, 'desktop-not-ready-for-display-wake'):
            vm.windows_checks(guest, ['tooltip_check.py'], 5, 5)
        self.desktop.Keyboard.assert_not_called()
        guest.put.assert_not_called()

    def test_persistently_blank_display_blocks_before_staging(self):
        guest = MagicMock()
        self.desktop.inspect_login_screen.return_value = ('blank', None, None)
        self.desktop.session_status.return_value = {'ready':True, 'account':'test'}
        with patch.object(vm.time, 'sleep'), self.assertRaisesRegex(vm.Blocked, 'desktop-display-remains-blank'):
            vm.windows_checks(guest, ['tooltip_check.py'], 5, 5)
        self.desktop.Keyboard.return_value.__enter__.return_value.press.assert_called_once_with(0xffe1)
        guest.put.assert_not_called()

    def test_worker_blocks_before_importing_pfc(self):
        directory = Path(self.temp.name)
        request = directory/'request.json'
        request.write_text(json.dumps({'request_id':'fixture','files':{},'checks':['tooltip_check.py']}))
        with patch.object(worker, 'desktop_ready', return_value=False), patch.object(worker.subprocess, 'Popen') as process:
            self.assertEqual(worker.execute(request), 2)
            process.assert_not_called()
        self.assertEqual(json.loads((directory/'result.json').read_text())['reason'], 'interactive-desktop-unavailable')

    def test_worker_file_error_is_not_mislabeled_as_a_display_failure(self):
        from contextlib import nullcontext
        directory=Path(self.temp.name);request=directory/'request.json'
        request.write_text(json.dumps({'request_id':'fixture','files':{},'checks':['ux_walkthrough_check.py']}))
        with patch.object(worker,'desktop_ready',return_value=True),patch.object(worker,'visible_test_display',return_value=nullcontext()),patch.object(worker,'run_checks',side_effect=PermissionError):
            self.assertEqual(worker.execute(request),2)
        result=json.loads((directory/'result.json').read_text())
        self.assertEqual(result['stage'],'worker-io')
        self.assertEqual(result['reason'],'worker-file-io-unavailable')

    def test_display_request_is_temporary_even_when_test_fails(self):
        setter=MagicMock(return_value=0x80000000)
        with self.assertRaisesRegex(ValueError,'test failure'):
            with worker.visible_test_display(setter):raise ValueError('test failure')
        self.assertEqual([c.args[0] for c in setter.call_args_list],[0x80000002,0x80000000])

    def test_failed_display_request_does_not_run_test(self):
        setter=MagicMock(return_value=0)
        with self.assertRaises(OSError):
            with worker.visible_test_display(setter):self.fail('must not enter')
        setter.assert_called_once_with(0x80000002)


if __name__ == '__main__': unittest.main()
