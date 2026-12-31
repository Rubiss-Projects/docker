import copy
import errno
import io
import json
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import native_ups_guard as guard
import native_ups_restore as restore
from native_ups_restore import select_stopped


class RestoreSelectionTests(unittest.TestCase):
    def setUp(self):
        self.cid = 'a' * 64
        self.saved = {'id': self.cid, 'image': 'sha256:' + 'b' * 64,
                      'project': 'plex', 'service': 'plex'}
        self.manifest = {'version': 1, 'boot': 'previous-boot', 'containers': [self.saved]}
        self.current = [{'Id': self.cid, 'Image': self.saved['image'], 'State': {'Running': False},
                         'Config': {'Labels': {'com.docker.compose.project': 'plex',
                                               'com.docker.compose.service': 'plex'}}}]
        self.policy = {'stacks': {'plex': {'services': {'plex': {}}}}}

    def test_only_previously_running_exact_id_is_selected(self):
        dormant = copy.deepcopy(self.current[0]);dormant['Id'] = 'c' * 64
        self.assertEqual(select_stopped(self.manifest, self.current + [dormant], self.policy, 'new-boot'), [self.cid])
        self.current[0]['State']['Running'] = True
        self.assertEqual(select_stopped(self.manifest, self.current, self.policy, 'new-boot'), [])

    def test_missing_changed_or_unadmitted_identity_holds_recovery(self):
        for change in ['missing', 'image', 'owner', 'policy', 'same-boot', 'duplicate']:
            with self.subTest(change=change):
                rows=copy.deepcopy(self.current);manifest=copy.deepcopy(self.manifest);policy=copy.deepcopy(self.policy);boot='new-boot'
                if change=='missing':rows=[]
                if change=='image':rows[0]['Image']='sha256:'+'d'*64
                if change=='owner':rows[0]['Config']['Labels']['com.docker.compose.service']='other'
                if change=='policy':policy={'stacks':{}}
                if change=='same-boot':boot=manifest['boot']
                if change=='duplicate':manifest['containers'].append(copy.deepcopy(self.saved))
                with self.assertRaises(ValueError):select_stopped(manifest,rows,policy,boot)

    def test_manifest_does_not_restore_unmanaged_temporary_containers(self):
        unmanaged=copy.deepcopy(self.current[0]);unmanaged['Config']['Labels']={}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(guard, 'ROOT', Path(directory)), \
                patch.object(guard.subprocess, 'check_output', return_value=json.dumps(self.current+[unmanaged]).encode()), \
                patch.object(guard, 'write_state') as write:
            guard.capture_restore_manifest([self.cid,'c'*64],'old-boot')
            self.assertEqual(write.call_args.args[1]['containers'],[self.saved])

    def test_second_outage_keeps_identities_still_waiting_for_recovery(self):
        second = copy.deepcopy(self.current[0])
        second['Id'] = 'c' * 64
        with tempfile.TemporaryDirectory() as directory, patch.object(guard, 'ROOT', Path(directory)):
            with patch.object(guard.subprocess, 'check_output', return_value=json.dumps(self.current+[second]).encode()):
                guard.capture_restore_manifest([self.cid, second['Id']], 'first-outage-boot')
            with patch.object(guard.subprocess, 'check_output', return_value=json.dumps(self.current).encode()):
                guard.capture_restore_manifest([self.cid], 'interrupted-recovery-boot')
            saved = json.loads((Path(directory) / 'restore-pending.json').read_text())
            self.assertEqual(saved['boot'], 'interrupted-recovery-boot')
            self.assertEqual({row['id'] for row in saved['containers']}, {self.cid, second['Id']})
            self.assertEqual(select_stopped(saved, self.current+[second], self.policy, 'next-boot'),
                             [self.cid, second['Id']])

    def test_new_shutdown_intent_holds_recovery_even_after_power_returns(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(restore, 'ROOT', Path(directory)), \
                patch.object(restore, 'load_manifest', return_value={'boot': 'current-boot'}), \
                patch.object(restore, 'sample', return_value='OL') as sample:
            (Path(directory) / 'shutdown-intent.json').touch()
            with self.assertRaisesRegex(ValueError, 'already committed'):
                restore.require_online('current-boot')
            sample.assert_not_called()


class UpsReadinessTests(unittest.TestCase):
    def test_remote_and_local_endpoints_wait_through_transient_network_and_driver_errors(self):
        for host in ('192.168.50.216', '127.0.0.1'):
            with self.subTest(host=host), \
                    patch.dict(restore.os.environ, {'NATIVE_UPS_HOST': host}), \
                    patch.object(restore, 'require_no_shutdown_intent') as intent, \
                    patch.object(restore, 'sample', side_effect=[
                        OSError(errno.ENETUNREACH, 'Network is unreachable'),
                        ValueError('not ready'),
                        'OL CHRG',
                    ]), \
                    patch.object(restore.time, 'monotonic', side_effect=[0, 1, 2]), \
                    patch.object(restore.time, 'sleep') as sleep:
                restore.wait_for_ups_online('current-boot')
                self.assertEqual(sleep.call_count, 2)
                self.assertEqual(intent.call_count, 3)

    def test_unreachable_ups_times_out_preserving_cause_and_battery_holds_immediately(self):
        with patch.dict(restore.os.environ, {'NATIVE_UPS_HOST': '192.168.50.216'}), \
                patch.object(restore, 'require_no_shutdown_intent'), \
                patch.object(restore, 'sample', side_effect=OSError(errno.ENETUNREACH, 'Network is unreachable')), \
                patch.object(restore.time, 'monotonic', side_effect=[0, restore.INITIAL_UPS_WAIT_SECONDS]), \
                patch.object(restore.time, 'sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'timed out') as exc:
                restore.wait_for_ups_online('current-boot')
            self.assertIsInstance(exc.exception.__cause__, OSError)
            sleep.assert_not_called()
        with patch.dict(restore.os.environ, {'NATIVE_UPS_HOST': '192.168.50.216'}), \
                patch.object(restore, 'require_no_shutdown_intent'), \
                patch.object(restore, 'sample', return_value='OB'), \
                patch.object(restore.time, 'sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'not on utility'):
                restore.wait_for_ups_online('current-boot')
            sleep.assert_not_called()

    def test_tls_verification_failure_holds_immediately_without_retrying(self):
        with patch.dict(restore.os.environ, {'NATIVE_UPS_HOST': '192.168.50.216'}), \
                patch.object(restore, 'require_no_shutdown_intent'), \
                patch.object(restore, 'sample', side_effect=ssl.SSLCertVerificationError('bad cert')) as sample, \
                patch.object(restore.time, 'sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'TLS verification failed'):
                restore.wait_for_ups_online('current-boot')
            sample.assert_called_once()
            sleep.assert_not_called()

    def test_shutdown_intent_interrupts_readiness_before_any_next_probe(self):
        with patch.dict(restore.os.environ, {'NATIVE_UPS_HOST': '192.168.50.216'}), \
                patch.object(restore, 'require_no_shutdown_intent', side_effect=[None, ValueError('already committed')]), \
                patch.object(restore, 'sample', side_effect=OSError('starting')) as sample, \
                patch.object(restore.time, 'monotonic', side_effect=[0, 1]), \
                patch.object(restore.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, 'already committed'):
                restore.wait_for_ups_online('current-boot')
            sample.assert_called_once()

    def test_zero_timeout_recheck_does_not_sleep_on_failure(self):
        with patch.object(restore, 'require_no_shutdown_intent'), \
                patch.object(restore, 'sample', side_effect=OSError('unreachable')) as sample, \
                patch.object(restore.time, 'monotonic', side_effect=[10, 10]), \
                patch.object(restore.time, 'sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'timed out'):
                restore.require_online('current-boot', timeout=0)
            sample.assert_called_once()
            sleep.assert_not_called()


class StartResilienceTests(unittest.TestCase):
    def _container(self, hex_char, project, service=None):
        return {
            'id': hex_char * 64,
            'image': 'sha256:' + 'f' * 64,
            'project': project,
            'service': service or project,
        }

    def test_start_stopped_continues_after_container_failure_and_orders_monitors_last(self):
        items = [
            self._container('1', 'swag'),
            self._container('2', 'uptime-kuma'),
            self._container('3', 'sonarr'),
            self._container('4', 'plex'),
            self._container('5', 'socket-proxy'),
            self._container('6', 'channels-dvr'),
        ]
        saved_by_id = {item['id']: item for item in items}
        started = []

        def fake_run(cmd, **_kwargs):
            cid = cmd[2]
            started.append(saved_by_id[cid]['project'])
            if cid == '4' * 64:
                raise subprocess.CalledProcessError(1, cmd)
            if cid == '6' * 64:
                raise subprocess.TimeoutExpired(cmd, 30)

        stderr = io.StringIO()
        with patch.object(restore, 'require_online') as online, \
                patch.object(restore.subprocess, 'run', side_effect=fake_run), \
                patch.object(restore.sys, 'stderr', stderr):
            failures = restore.start_stopped(list(saved_by_id), saved_by_id, 'new-boot')

        self.assertEqual(started, ['socket-proxy', 'plex', 'channels-dvr', 'sonarr', 'uptime-kuma', 'swag'])
        self.assertEqual(failures, ['plex/plex', 'channels-dvr/channels-dvr'])
        self.assertEqual(online.call_count, len(items))
        self.assertIn('plex/plex', stderr.getvalue())
        self.assertIn('channels-dvr/channels-dvr', stderr.getvalue())

    def test_start_stopped_aborts_immediately_when_power_is_lost(self):
        items = [
            self._container('1', 'socket-proxy'),
            self._container('2', 'sonarr'),
            self._container('3', 'swag'),
        ]
        saved_by_id = {item['id']: item for item in items}
        started = []

        with patch.object(restore, 'require_online', side_effect=[None, ValueError('UPS is not on utility power')]), \
                patch.object(restore.subprocess, 'run', side_effect=lambda cmd, **_kw: started.append(saved_by_id[cmd[2]]['project'])):
            with self.assertRaisesRegex(ValueError, 'not on utility power'):
                restore.start_stopped(list(saved_by_id), saved_by_id, 'new-boot')

        self.assertEqual(started, ['socket-proxy'])

    def test_main_retains_pending_manifest_after_partial_start_failure(self):
        plex = self._container('a', 'plex')
        sonarr = self._container('b', 'sonarr')
        manifest = {'version': 1, 'boot': 'old-boot', 'containers': [plex, sonarr]}
        policy = {
            'schemaVersion': 1,
            'released': True,
            'stacks': {
                'plex': {'services': {'plex': {}}},
                'sonarr': {'services': {'sonarr': {}}},
            },
        }
        before = [
            {'Id': plex['id'], 'Image': plex['image'], 'State': {'Running': False},
             'Config': {'Labels': {'com.docker.compose.project': 'plex', 'com.docker.compose.service': 'plex'}}},
            {'Id': sonarr['id'], 'Image': sonarr['image'], 'State': {'Running': False},
             'Config': {'Labels': {'com.docker.compose.project': 'sonarr', 'com.docker.compose.service': 'sonarr'}}},
        ]
        after = copy.deepcopy(before)
        after[1]['State']['Running'] = True

        def fake_run(cmd, **_kwargs):
            if cmd[0] == 'docker' and cmd[2] == plex['id']:
                raise subprocess.CalledProcessError(1, cmd)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / 'restore-pending.json'
            pending.write_text(json.dumps(manifest))
            boot_file = root / 'boot_id'
            boot_file.write_text('new-boot\n')

            def fake_load(path, *, private=True):
                return manifest if path == pending else policy

            with patch.object(restore, 'ROOT', root), \
                    patch.object(restore.os, 'geteuid', return_value=0), \
                    patch.object(restore.socket, 'gethostname', return_value='ben-server'), \
                    patch.object(restore, 'load_manifest', side_effect=fake_load), \
                    patch.object(restore, 'wait_for_ups_online'), \
                    patch.object(restore, 'require_online'), \
                    patch.object(restore, 'Path', side_effect=lambda p: boot_file if p == '/proc/sys/kernel/random/boot_id' else Path(p)), \
                    patch.object(restore.subprocess, 'check_output', side_effect=[json.dumps(before).encode(), json.dumps(after).encode()]), \
                    patch.object(restore.subprocess, 'run', side_effect=fake_run) as run_mock, \
                    patch.object(restore.sys, 'stderr', io.StringIO()):
                with self.assertRaisesRegex(ValueError, 'plex/plex'):
                    restore.main()

            self.assertTrue(pending.exists())
            self.assertFalse((root / 'restore-result.json').exists())
            docker_starts = [call.args[0][2] for call in run_mock.call_args_list if call.args[0][0] == 'docker']
            self.assertEqual(docker_starts, [plex['id'], sonarr['id']])


if __name__ == '__main__':
    unittest.main()
