"""Administrative v1 installer, sent over SSH with the host probes."""

import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .project import project_report
from .proxy import (
    ENGINE,
    HANDLER,
    REGISTRATION,
    STATE,
    protected,
    trusted_handler,
)
from .runtime import GIT_KEY, run

BITBUCKET = 'ssh.bitbucket.org'
RECOVERY = (
    'Inspect sudo /usr/local/libexec/reverse-proxy status. '
    'Use recover only with a reviewed revision and fresh confirmation.'
)


class InstallError(Exception):
    """Only reviewed, credential-free diagnostics cross SSH."""


def stage(message):
    print(message, file=sys.stderr, flush=True)


def git_environment(directory, pin):
    # Only the transport drops privileges. The owner cannot write Git
    # objects, configuration, known_hosts or any part of the snapshot.
    known = directory / 'known_hosts'
    known.write_text(f'{BITBUCKET} ssh-ed25519 {pin}\n', encoding='ascii')
    known.chmod(0o644)
    directory.chmod(0o711)
    ssh = (
        '/usr/bin/setpriv --reuid=deployer --regid=deployer --clear-groups '
        '/usr/bin/ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes '
        f'-i {GIT_KEY} -o UserKnownHostsFile={known} '
        '-o GlobalKnownHostsFile=/dev/null -o HostKeyAlgorithms=ssh-ed25519 '
        '-o StrictHostKeyChecking=yes -o UpdateHostKeys=no '
        '-o ClearAllForwardings=yes -o ControlPath=none -o ConnectTimeout=15'
    )
    return {
        'PATH': '/usr/bin:/bin', 'HOME': str(directory), 'LC_ALL': 'C',
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_REPLACE_OBJECTS': '1',
        'GIT_ALLOW_PROTOCOL': 'ssh', 'GIT_SSH_VARIANT': 'ssh',
        'GIT_SSH_COMMAND': ssh,
    }


def snapshot_git(repo, env, *args):
    return subprocess.run(
        ['/usr/bin/git', '-c', 'core.hooksPath=/dev/null',
         '-c', 'fetch.fsckObjects=true', *args],
        env=env, cwd=str(repo), stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, stdout=subprocess.PIPE,
        timeout=300, check=True,
    ).stdout


def materialize(repo, env, revision, tree):
    entries = snapshot_git(repo, env, 'ls-tree', '-rz', revision)
    tree.mkdir(mode=0o700)
    for entry in entries.split(b'\0'):
        if not entry:
            continue
        meta, name = entry.decode('utf-8').split('\t', 1)
        mode, kind, blob = meta.split()
        if (kind != 'blob' or mode not in ('100644', '100755')
                or not re.fullmatch('[0-9a-f]{40}', blob)
                or not re.fullmatch(r'[a-zA-Z0-9_. /+-]+', name)
                or any(p.lower() in ('', '.', '..', '.git')
                       for p in name.split('/'))):
            raise InstallError('Unsafe path or entry in trusted master.')
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(snapshot_git(repo, env, 'cat-file', 'blob', blob))
            os.fchmod(stream.fileno(), int(mode, 8) & 0o777)
    script = tree / 'install.sh'
    if not script.is_file() or not script.lstat().st_mode & stat.S_IXUSR:
        raise InstallError('Missing executable install.sh in master.')


def snapshot(directory, repository, pin):
    repo = directory / 'objects.git'
    repo.mkdir(mode=0o700)
    env = git_environment(directory, pin)
    snapshot_git(repo, env, 'init', '--bare', '--template=')
    snapshot_git(repo, env, 'fetch', '--no-tags', '--no-recurse-submodules',
                 '--depth=1', '--', repository, 'refs/heads/master')
    sha = snapshot_git(repo, env, 'rev-parse', '--verify',
                       'FETCH_HEAD^{commit}').decode('ascii').strip()
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise InstallError('Invalid master revision.')
    tree = directory / 'source'
    materialize(repo, env, sha, tree)
    return tree, sha


def docker_probe(*args):
    result = run(*ENGINE, *args)
    if result.returncode:
        raise InstallError('Cannot establish Docker state.')
    return result.stdout.strip()


def proxy_volumes():
    existing = set(docker_probe('volume', 'ls', '-q').split())
    names = {}
    for role in ('caddy_data', 'caddy_config'):
        name = 'reverse-proxy_' + role
        if name not in existing:
            continue
        info, = json.loads(docker_probe('volume', 'inspect', name))
        labels = info.get('Labels') or {}
        if (labels.get('com.docker.compose.project') != 'reverse-proxy'
                or labels.get('com.docker.compose.volume') != role
                or info['Driver'] != 'local' or info.get('Options')):
            raise InstallError('Foreign Caddy volume or driver options.')
        names[name] = info['CreatedAt']
    if len(names) == 1:
        raise InstallError('Incomplete pair of Caddy volumes.')
    return names


def inspection_lock(path):
    fd = os.open(str(path), os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise InstallError('Installation or deployment lock is busy.') from exc
    finally:
        os.close(fd)


def installation_state():
    journal = STATE / 'current.json'
    if os.path.lexists(STATE):
        if not protected(STATE) or stat.S_IMODE(STATE.stat().st_mode) != 0o700:
            raise InstallError('Unsafe deployment state directory.')
        inspection_lock(STATE)
    if os.path.lexists(journal):
        if not protected(journal) or not journal.is_file():
            raise InstallError('Unsafe deployment journal.')
        record = json.loads(journal.read_text('utf-8'))
        if record['stage'] in ('ci', 'ci-failed'):
            raise InstallError('Partial installation. CI pending. ' + RECOVERY)
        if record['stage'] != 'verified':
            raise InstallError('Unfinished operation. ' + RECOVERY)
        if not trusted_handler():
            raise InstallError('Untrusted installed handler. ' + RECOVERY)
        return record['requested']
    if os.path.lexists(HANDLER) or os.path.lexists(REGISTRATION):
        raise InstallError('Handler without verified state. ' + RECOVERY)
    return None


def check_empty(volumes):
    if docker_probe('ps', '-aq', '--filter',
                    'label=com.docker.compose.project=reverse-proxy'):
        raise InstallError(
            'Existing Caddy project. Review legacy --preview and --migrate.',
        )
    if docker_probe('ps', '-aq', '--filter',
                    'name=^/reverse-proxy[-_]caddy[-_]1$') or any(
        docker_probe('ps', '-aq', '--filter', 'volume=' + name)
        for name in volumes
    ):
        raise InstallError('Conflicting container or attached Caddy volume.')


def verify_project(target, worker, expected):
    stage('Verifying installed revision, live Caddy and restricted CI...')
    report = project_report(target.copy(), False, worker)
    checks = report['reports'][0]['checks']
    if (not checks or any(c[1] in ('FAIL', 'SKIP') for c in checks)
            or report.get('revision') != expected
            or installation_state() != expected):
        raise InstallError('Run project check and inspect CI. ' + RECOVERY)


def invoke_installer(tree, sha, environment):
    stage('Installing Caddy, probing HTTPS routes and activating CI...')
    print('INSTALL_STARTED', flush=True)
    result = subprocess.run(
        ['./install.sh', '--revision', sha, '--environment', environment],
        cwd=str(tree), env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin',
                            'HOME': '/root', 'LC_ALL': 'C'},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, check=False, timeout=1800,
    )
    if result.returncode:
        if (b'another deployment' in result.stderr
                or b'Resource temporarily unavailable' in result.stderr):
            raise InstallError('Installation or deployment lock is busy.')
        installation_state()
        raise InstallError('Installer failed. ' + RECOVERY)


def install(target, dry_run, worker, pin, checks):
    stage('Checking preparation and existing installation...')
    if os.geteuid() != 0:
        raise InstallError('Use root or passwordless sudo.')
    current = installation_state()
    report = project_report(dict(target, install_probe=True), False, worker)
    failures = [c for c in report['reports'][0]['checks']
                if c[0] != 'Application' and c[1] in ('FAIL', 'SKIP')]
    if failures:
        raise InstallError('Run host check and project check first.')
    inspection_lock(Path(target['path']))
    volumes = proxy_volumes()
    for label in ('Host prepared', 'Checkout prepared', 'Repository access',
                  'Existing Caddy volumes verified' if volumes else
                  'No existing Caddy volumes'):
        checks.append(('Preparation', 'OK', label, ''))
    if current:
        verify_project(target, worker, current)
        checks.append(('Verification', 'OK', 'Existing installation verified',
                       ''))
        checks.append(('Verification', 'OK', 'Installed revision: ' + current,
                       ''))
        if not dry_run:
            checks.append(('Verification', 'OK', 'Application is ready', ''))
            return 'Already installed. No changes made.'
    else:
        check_empty(volumes)
    stage('Retrieving trusted master on the server...')
    with tempfile.TemporaryDirectory(dir='/var/tmp') as directory:
        tree, sha = snapshot(Path(directory), target['repository'], pin)
        checks.append(('Installation', 'OK', 'Trusted master: ' + sha, ''))
        checks.append(('Installation', 'OK', 'Installer retrieved on server',
                       ''))
        if dry_run:
            return 'Dry run complete. No changes made.'
        invoke_installer(tree, sha, target['environment'])
    verify_project(target, worker, sha)
    final = proxy_volumes()
    if not final or volumes and volumes != final:
        raise InstallError('Caddy volume identity changed. ' + RECOVERY)
    for label in ('Caddy activated', 'Existing volumes preserved' if volumes
                  else 'Caddy volumes created', 'HTTPS routes verified',
                  'Restricted CI enabled', 'Installed revision: ' + sha,
                  'Application is ready'):
        checks.append(('Verification', 'OK', label, ''))
    return 'Installation complete.'


def install_main(target, dry_run, worker, pin):
    checks = []
    data = {'login': sys.argv[1], 'installation': target,
            'reports': [{'phase': '', 'checks': checks}]}
    try:
        data['summary'] = install(target, dry_run, worker, pin, checks)
    except InstallError as exc:
        checks.append(('Installation', 'FAIL', str(exc), ''))
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            subprocess.SubprocessError):
        checks.append(('Installation', 'FAIL', 'Cannot confirm installation.',
                       'Check Git access and project state. ' + RECOVERY))
    print(json.dumps(data))
