"""System Docker probes shared by host and project diagnostics (3.6+)."""

import grp
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
from pathlib import Path

from .caddy import CADDYFILE, caddy_bind
from .runtime import CI, CI_HOME, CI_KEYS, run, sudo_denied

DAEMON = Path('/etc/docker/daemon.json')
ENGINE = ('docker', '--host', 'unix:///run/docker.sock')
PORTS = ('80/tcp', '443/tcp', '443/udp')
PENDING = 'Proxy deployment unconfirmed. Await the reverse-proxy handler.'


HANDLER = Path('/usr/local/libexec/reverse-proxy')
STATE = Path('/var/lib/reverse-proxy')
REGISTRATION = STATE / 'installation.json'
LEGACY_HANDLER_SHA = (
    '42970ba23845fc9e36e833964fcc66567bd0edc2d9f1ed514f65195f1811591a'
)
FORCED = f'restrict,command="{HANDLER} client"'
PROXY_ROOT = Path('/opt/reverse-proxy')


def protected(path):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if info.st_uid or info.st_mode & 0o022 or part.is_symlink():
            return False
    return True


def registered_digest():
    if not protected(STATE) or stat.S_IMODE(STATE.stat().st_mode) != 0o700:
        return None
    info = REGISTRATION.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid
            or stat.S_IMODE(info.st_mode) != 0o600):
        return None
    record = json.loads(REGISTRATION.read_text('ascii'),
                        object_pairs_hook=_unique)
    if not isinstance(record, dict):
        return None
    expected = {
        'contract': 1, 'project': 'reverse-proxy', 'environment': 'staging',
        'path': str(PROXY_ROOT), 'handler': str(HANDLER),
    }
    if (all(record.get(k) == v for k, v in expected.items())
            and isinstance(record['contract'], int)
            and not isinstance(record['contract'], bool)
            and re.fullmatch('[0-9a-f]{40}', record['installer_revision'])):
        return record['sha256']
    return None


def trusted_handler():
    try:
        if (not HANDLER.is_file() or not protected(HANDLER)
                or stat.S_IMODE(HANDLER.stat().st_mode) != 0o755):
            return False
        # Only genuine absence permits the pre-contract fallback.
        try:
            REGISTRATION.lstat()
        except FileNotFoundError:
            expected = LEGACY_HANDLER_SHA
        else:
            expected = registered_digest()
        return hashlib.sha256(HANDLER.read_bytes()).hexdigest() == expected
    except (OSError, ValueError, TypeError, KeyError):
        return False


def handler_revision(host):
    if not host.handler or host.path != PROXY_ROOT:
        return None
    result = run(str(HANDLER), 'check', timeout=120)
    match = re.fullmatch(
        r'v1 /opt/reverse-proxy deployer davo/reverse-proxy:staging '
        r'([a-f0-9]{40})', result.stdout.strip(),
    )
    return match[1] if not result.returncode and match else None


def handler_ready(host):
    return bool(handler_revision(host))


def ci_account(host):
    host.group = 'Restricted proxy CI'
    host.handler = False
    for path in (CI_HOME.parent, CI_HOME, CI_KEYS.parent, CI_KEYS):
        if path.is_symlink():
            raise ValueError('Unsafe proxy CI symlink')
        if path.exists():
            info = path.stat()
            valid = stat.S_ISDIR(info.st_mode)
            if path == CI_KEYS:
                valid = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            if info.st_uid or info.st_mode & 0o022 or not valid:
                raise ValueError('Require root-controlled proxy CI files')
    try:
        account = pwd.getpwnam(CI)
    except KeyError:
        host.check(False, 'Missing proxy-ci account', guard=CI_HOME.exists())
        return
    groups = os.getgrouplist(CI, account.pw_gid)
    safe = (
        account.pw_uid >= 1000 and account.pw_uid != host.uid
        and account.pw_dir == str(CI_HOME) and account.pw_shell == '/bin/sh'
        and groups == [account.pw_gid] and account.pw_gid >= 1000
        and grp.getgrgid(account.pw_gid).gr_name == CI
        and account.pw_gid != getattr(host.account, 'pw_gid', None)
        and run('passwd', '-S', CI).stdout.split()[1:2] == ['L']
    )
    if shutil.which('sudo'):
        safe &= sudo_denied(run('sudo', '-n', '-l', '-U', CI), CI)
    if CI_HOME.exists() and safe:
        safe &= run(
            'test', '!', '-w', '/run/docker.sock', account=account,
        ).returncode == 0
    host.check(safe, 'Isolated CI account without sudo or Docker', guard=True)
    host.handler = safe and host.path == PROXY_ROOT and trusted_handler()
    host.keys()
    if not host.handler:
        host.checks.append((host.group, 'WARN', PENDING, PENDING))


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate Docker setting')
    return result


def daemon_settings():
    if DAEMON.is_symlink() or DAEMON.parent.is_symlink():
        raise ValueError('Unsafe Docker configuration path')
    for path in (DAEMON.parent, DAEMON):
        if path.exists():
            info = path.stat()
            if info.st_uid or info.st_mode & 0o022:
                raise ValueError('Untrusted Docker configuration')
    if not DAEMON.exists():
        return {}
    if not DAEMON.is_file():
        raise ValueError('Invalid Docker configuration path')
    try:
        config = json.loads(
            DAEMON.read_text('utf-8'), object_pairs_hook=_unique,
        )
    except ValueError as exc:
        raise ValueError('Invalid Docker daemon settings') from exc
    if not isinstance(config, dict) or not isinstance(
        config.get('userland-proxy', True), bool,
    ):
        raise ValueError('Invalid Docker daemon settings')
    return config


def live_caddy_bind(path, item):
    mounts = [
        m for m in item.get('Mounts', [])
        if m['Destination'] in ('/etc/caddy', '/etc/caddy/Caddyfile')
    ]
    if len(mounts) != 1:
        return None
    mount = mounts[0]
    if mount['Type'] != 'bind' or mount['RW']:
        return None
    return caddy_bind(path, mount['Source'], mount['Destination'])


def publications(path, sources=None):
    occupied = set()
    verified = set()
    listing = run(*ENGINE, 'ps', '-q')
    if listing.returncode:
        raise ValueError('Cannot inspect Docker port publications')
    for container in listing.stdout.split():
        details = run(*ENGINE, 'inspect', container)
        if details.returncode:
            raise ValueError('Cannot verify running container')
        item = json.loads(details.stdout)[0]
        labels = item['Config'].get('Labels') or {}
        prefix = 'com.docker.compose.'
        work = labels.get(prefix + 'project.working_dir') or ''
        snapshot = path == PROXY_ROOT and re.fullmatch(
            r'/var/lib/reverse-proxy/[a-f0-9]{40}', work,
        ) and trusted_handler()
        approved = (
            labels.get(prefix + 'project') == path.name
            and labels.get(prefix + 'service') == 'caddy'
            and (work == str(path) or snapshot)
            and labels.get(prefix + 'project.config_files')
            == str(Path(work) / 'compose.yaml')
        )
        if approved and sources is not None:
            sources.append(live_caddy_bind(Path(work), item))
        ports = item['NetworkSettings']['Ports'] or {}
        for target, bindings in ports.items():
            for binding in bindings or []:
                port = binding['HostPort'] + '/' + target.split('/')[-1]
                if port not in PORTS:
                    continue
                if approved and target == port:
                    verified.add((binding['HostIp'], port))
                else:
                    occupied.add(port)
    return occupied, verified


def _daemon_pid():
    result = run('systemctl', 'show', 'docker.service', '-p', 'MainPID',
                 '--value')
    pid = result.stdout.strip()
    if result.returncode or not re.fullmatch('[1-9][0-9]*', pid):
        return None
    return pid


def _daemon_socket(fields, pid):
    # A system daemon can reserve a published socket itself. Require the
    # exact endpoint and a single owner matching the daemon's actual PID.
    if not pid or len(fields) != 6:
        return False
    return bool(re.fullmatch(
        rf'users:\(\("dockerd",pid={pid},fd=[0-9]+\)\)', fields[5],
    ))


def listeners(host, running):
    occupied, verified = set(), set()
    host.caddy_sources = []
    if running:
        occupied, verified = publications(host.path, host.caddy_sources)
        legacy = host.path / CADDYFILE
        if CADDYFILE in host.caddy_sources and not legacy.exists():
            host.checks.append((
                host.group, 'WARN', 'Running Caddy binds missing ' + CADDYFILE,
                'Keep Caddy running. Review the Compose configuration '
                'before recreating the container.',
            ))
    pid = _daemon_pid() if verified else None
    for protocol, flag in (('tcp', '-lntpH'), ('udp', '-lnupH')):
        result = run('ss', flag)
        if result.returncode:
            raise ValueError('Cannot inspect local listeners with ss')
        for row in result.stdout.splitlines():
            fields = row.rstrip().split(None, 5)
            if len(fields) < 5 or ':' not in fields[3]:
                raise ValueError('Unknown listener ownership')
            address, number = fields[3].rsplit(':', 1)
            port = number + '/' + protocol
            endpoint = (address.strip('[]'), port)
            if endpoint not in verified or not _daemon_socket(fields, pid):
                occupied.add(port)
    for port in PORTS:
        host.check(port not in occupied, f'Available or verified {port}',
                   'Review foreign listeners and publications.', guard=True)


def system_engine(host):
    host.group = 'System Docker'
    state = run('systemctl', 'is-active', 'docker.service').stdout.strip()
    running = state == 'active'
    if not running and (
        state not in ('inactive', 'unknown', 'failed')
        or Path('/run/docker.sock').exists()
        or run('pgrep', '-x', 'dockerd').returncode != 1
    ):
        raise ValueError('Ambiguous system Docker state')
    host.running = running
    if not running:
        for unit in ('docker.service', 'docker.socket'):
            state = run('systemctl', 'is-enabled', unit)
            if state.stdout.startswith('masked'):
                raise ValueError('Review existing masked Docker units')
    if running:
        args = run('systemctl', 'show', 'docker', '-p', 'ExecStart')
        if args.returncode or re.search(
            r'--(config-file|userland-proxy)\b', args.stdout,
        ):
            raise ValueError('Review custom Docker daemon flags')
        engine = run(*ENGINE, 'info', '--format', '{{json .SecurityOptions}}')
        host.check(
            not engine.returncode and bool(engine.stdout.strip())
            and 'rootless' not in engine.stdout,
            'System Docker Engine (rootful)', guard=True,
        )
    else:
        host.check(False, 'System Docker Engine inactive')
    config = daemon_settings()
    if DAEMON.exists() and shutil.which('dockerd'):
        valid = run('dockerd', '--validate', '--config-file', str(DAEMON))
        if valid.returncode:
            raise ValueError('Review invalid Docker daemon configuration')
    host.check(
        config.get('userland-proxy') is False, 'userland-proxy disabled',
        'Plan a manual Docker configuration change for an active daemon.',
        guard=running,
    )
    compose = run(*ENGINE, 'compose', 'up', '--help')
    host.check(
        not compose.returncode and '--wait-timeout' in compose.stdout,
        'Docker Compose with --wait-timeout', guard=running,
    )
    listeners(host, running)
