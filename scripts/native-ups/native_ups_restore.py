"""Restore the exact admitted containers drained by a previous UPS shutdown."""
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys
import time

from native_ups_guard import ROOT, decision, manifest_lock, sample, write_state

INITIAL_UPS_WAIT_SECONDS = 60
RECHECK_UPS_WAIT_SECONDS = 30
START_PRIORITY = {'socket-proxy': 0, 'plex': 1, 'uptime-kuma': 3, 'swag': 4}


def select_stopped(manifest, current, policy, boot):
    """Validate the whole snapshot before returning any container to start."""
    saved_boot = manifest.get('boot')
    if (manifest.get('version') != 1 or not isinstance(saved_boot, str)
            or not re.fullmatch('[a-z0-9-]{1,64}', saved_boot) or saved_boot == boot):
        raise ValueError('UPS recovery requires a previous-boot manifest')
    saved = manifest.get('containers')
    if not isinstance(saved, list) or len(saved) > 1000:
        raise ValueError('Invalid UPS recovery container list')
    by_id = {c['Id']: c for c in current}
    seen = set()
    stopped = []
    for item in saved:
        cid = item.get('id', '')
        if not re.fullmatch('[0-9a-f]{64}', cid) or cid in seen:
            raise ValueError('Invalid or duplicate saved container identity')
        seen.add(cid)
        project, service = item.get('project'), item.get('service')
        if service not in policy.get('stacks', {}).get(project, {}).get('services', {}):
            raise ValueError('Saved service is no longer admitted')
        c = by_id.get(cid)
        if c is None or c.get('Image') != item.get('image'):
            raise ValueError('Saved container is missing or its image changed')
        labels = c.get('Config', {}).get('Labels') or {}
        if (labels.get('com.docker.compose.project') != project
                or labels.get('com.docker.compose.service') != service):
            raise ValueError('Saved Compose ownership changed')
        if not c['State']['Running']:
            stopped.append(cid)
    return stopped


def load_manifest(path, *, private=True):
    parent = path.parent.stat()
    if path.parent.resolve() != path.parent or parent.st_uid != 0 or parent.st_mode & 0o022:
        raise ValueError('UPS recovery requires a root-controlled state/policy directory')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor) as stream:
        info = os.fstat(stream.fileno())
        forbidden = 0o077 if private else 0o022
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & forbidden or info.st_size > 1024 * 1024:
            raise ValueError('UPS manifest must be a private root-owned regular file')
        return json.load(stream)


def require_no_shutdown_intent(boot):
    """Hold if this boot has already committed to a protective shutdown."""
    intent = ROOT / 'shutdown-intent.json'
    if intent.exists() and load_manifest(intent).get('boot') == boot:
        raise ValueError('UPS shutdown is already committed on this boot')


def wait_for_ups_online(boot, *, timeout=INITIAL_UPS_WAIT_SECONDS):
    """Wait up to timeout seconds for the configured UPS endpoint to confirm utility power.

    Retries transient boot-time network flaps or driver startup delays until the
    deadline, while immediately holding on battery/critical status, TLS
    verification errors, or a current-boot shutdown intent.
    """
    deadline = time.monotonic() + timeout
    last_error = None
    while True:
        require_no_shutdown_intent(boot)
        try:
            outcome = decision(sample(), 0)
            last_error = None
        except ssl.SSLCertVerificationError as error:
            raise ValueError('UPS TLS verification failed; retain recovery manifest') from error
        except (OSError, ValueError) as error:
            outcome = 'unknown'
            last_error = error
        if outcome == 'online':
            return
        if outcome != 'unknown':
            raise ValueError('UPS recovery held: UPS is not on utility power')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            message = 'UPS readiness timed out; retain recovery manifest'
            if last_error is not None:
                raise ValueError(message) from last_error
            raise ValueError(message)
        time.sleep(min(1, remaining))


def require_online(boot, *, timeout=RECHECK_UPS_WAIT_SECONDS):
    """Confirm utility power, tolerating brief transient probe failures up to timeout."""
    wait_for_ups_online(boot, timeout=timeout)


def order_stopped(stopped, saved_by_id):
    """Order stopped containers so services start before monitors and SWAG."""
    return sorted(
        stopped,
        key=lambda cid: (
            START_PRIORITY.get(saved_by_id[cid]['project'], 2),
            saved_by_id[cid]['project'],
            saved_by_id[cid]['service'],
            cid,
        ),
    )


def start_stopped(stopped, saved_by_id, boot):
    """Start each stopped container while utility power remains confirmed.

    Per-container Docker start failures are logged and collected so one broken
    container cannot block unrelated services from recovering. Utility-power or
    shutdown-intent errors still abort immediately.
    """
    failures = []
    for cid in order_stopped(stopped, saved_by_id):
        require_online(boot)
        item = saved_by_id[cid]
        label = f"{item['project']}/{item['service']}"
        try:
            subprocess.run(['docker', 'start', cid], check=True, timeout=30,
                           stdout=subprocess.DEVNULL)
        except subprocess.SubprocessError as error:
            print(f'UPS recovery failed to start {label} ({cid[:12]}): {error}',
                  file=sys.stderr, flush=True)
            failures.append(label)
    return failures


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'ben-server' or ROOT.resolve() != ROOT:
        raise ValueError('UPS recovery is restricted to the admitted native host')
    path = ROOT / 'restore-pending.json'
    if not path.exists():
        return
    lock_fd = os.open(ROOT / 'restore.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = load_manifest(path)
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        wait_for_ups_online(boot)
        ids = [c['id'] for c in manifest['containers']]
        if not ids or any(not re.fullmatch('[0-9a-f]{64}', cid) for cid in ids):
            raise ValueError('UPS recovery requires exact saved container IDs')
        current = json.loads(subprocess.check_output(['docker', 'inspect', *ids], timeout=15))
        # The same root-controlled policy and mount admission used by deployment
        # must pass before an existing container can regain writer ownership.
        policy = load_manifest(Path('/etc/docker-ops/native-policy.json'), private=False)
        if policy.get('schemaVersion') != 1 or policy.get('released') is not True:
            raise ValueError('Native deployment policy has not been released')
        stopped = select_stopped(manifest, current, policy, boot)
        projects = sorted({c['project'] for c in manifest['containers']})
        subprocess.run(['runuser', '-u', 'rubiss', '--', 'python3', '-B',
                        '/srv/Docker/scripts/native-deploy/compose.py', '--repo', '/srv/Docker',
                        '--admit', *projects], check=True, timeout=120)
        saved_by_id = {c['id']: c for c in manifest['containers']}
        failures = start_stopped(stopped, saved_by_id, boot)
        after = json.loads(subprocess.check_output(['docker', 'inspect', *ids], timeout=15))
        remaining = select_stopped(manifest, after, policy, boot)
        if failures or remaining:
            unresolved = list(dict.fromkeys([
                *failures,
                *(f"{saved_by_id[cid]['project']}/{saved_by_id[cid]['service']}" for cid in remaining),
            ]))
            raise ValueError('UPS recovery incomplete; containers still stopped or failed: '
                             + ', '.join(unresolved))
        require_online(boot)
        with manifest_lock():
            require_online(boot, timeout=0)
            if load_manifest(path) != manifest:
                raise ValueError('Pending UPS recovery changed; retain it for reconciliation')
            write_state(ROOT / 'restore-result.json',
                        {'boot': boot, 'shutdownBoot': manifest['boot'],
                         'startedContainers': len(stopped), 'recreatedContainers': 0})
            path.rename(ROOT / ('restore-completed-' + manifest['boot'] + '.json'))


if __name__ == '__main__':
    main()
