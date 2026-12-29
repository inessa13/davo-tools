"""Standard-library probes executed on Ubuntu over SSH (Python 3.6+)."""

import grp
import json
import os
import platform
import pwd
import re
import shlex
import shutil
import stat
import sys
from pathlib import Path

from .proxy import FORCED, ci_account, system_engine
from .runtime import (
    CI_HOME,
    CI_KEYS,
    CI_OPTIONS,
    GIT_KEY,
    HOME,
    KEYS,
    PROFILE,
    USER,
    run,
    sudo_denied,
)

ADMIN = 'Connect as root or an administrator with passwordless sudo.'
REPAIR = 'Review the host and run prepare with --force if safe.'
DOCKER = 'Check the rootless Docker user service and its journal.'


def os_release():
    fields = {'ID', 'VERSION_ID', 'VERSION_CODENAME', 'PRETTY_NAME'}
    try:
        reader = getattr(platform, 'freedesktop_os_release', None)
        if reader is not None:
            return reader()
        release = {}
        for line in Path('/etc/os-release').read_text('utf-8').splitlines():
            key, sep, value = line.partition('=')
            if sep and key in fields:
                words = shlex.split(value)
                if len(words) == 1:
                    release[key] = words[0]
        return release
    except (OSError, ValueError):
        return {}


def fingerprint(key):
    result = run('ssh-keygen', '-E', 'sha256', '-lf', '-', stdin=key + '\n')
    if result.returncode or len(result.stdout.splitlines()) != 1:
        return None
    return result.stdout.split()[1]


def restricted(line):
    try:
        # Quoted command/from values can themselves contain commas.
        options = re.sub(r'"(?:[^"\\]|\\.)*"', '', line)
        options = options.split()[0].lower().split(',')
    except IndexError:
        return False
    overrides = {
        'pty', 'agent-forwarding', 'port-forwarding',
        'x11-forwarding', 'user-rc',
    }
    return 'restrict' in options and overrides.isdisjoint(options)


def safe_directory(path):
    """Only transfer a leaf below trusted, non-writable ancestors."""
    if (
        not path.is_absolute() or '..' in path.parts
        or len(path.parts) < 3
        or (
            path.parts[1] not in ('opt', 'srv', 'mnt', 'data')
            and path.parts[1:3] != ('var', 'www')
        )
    ):
        raise ValueError('Use /opt, /srv, /mnt, /data or /var/www')
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Unsafe path or symlink: {part}')
        if part != path and (info.st_uid or info.st_mode & 0o022):
            raise ValueError(f'Untrusted parent: {part}')


def safe_home(uid):
    for path in (
        HOME.parent, HOME, KEYS.parent, KEYS, HOME / '.bashrc',
        HOME / '.local', HOME / '.local/bin', HOME / '.local/bin/uv',
        HOME / '.config', HOME / '.docker', HOME / '.config/systemd',
        HOME / '.config/systemd/user',
        HOME / '.config/systemd/user/docker.service',
    ):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        owner = 0 if path == HOME.parent else uid
        regular = path.name in ('authorized_keys', '.bashrc', 'uv',
                                'docker.service')
        valid = (
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            if regular else stat.S_ISDIR(info.st_mode)
        )
        if not valid or info.st_uid != owner or info.st_mode & 0o022:
            raise ValueError(f'Unsafe ownership, mode or symlink: {path}')


def ranges(kind, uid):
    """Read existing allocations, including entries keyed by numeric UID."""
    path = Path('/etc/sub' + kind)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if line and not line.startswith('#'):
            name, start, count = line.split(':')
            rows.append((name in (USER, str(uid)), int(start), int(count)))
    return rows


def system_docker_inactive():
    for unit in ('docker.service', 'docker.socket', 'snap.docker.dockerd'):
        result = run('systemctl', 'is-active', unit)
        if result.stdout.strip() not in ('inactive', 'failed', 'unknown'):
            return False
    if Path('/run/docker.sock').exists():
        return False
    for proc in Path('/proc').glob('[0-9]*/comm'):
        try:
            if (
                proc.stat().st_uid == 0
                and proc.read_bytes().strip() == b'dockerd'
            ):
                return False
        except FileNotFoundError:
            continue
    return True


class Host:  # pylint: disable=too-many-instance-attributes
    def __init__(self, path, key, profile='deployer'):
        self.profile = profile
        self.proxy = profile == 'proxy'
        self.ci_keys = []
        self.git_key = None
        self.git_fingerprint = None
        self.path = Path(path)
        self.key = key
        self.admin = os.geteuid() == 0
        self.checks = []
        self.blockers = []
        self.existing = []
        self.group = ''
        self.account = None
        self.codename = ''
        self.stage = 'preflight'
        self.installed = False
        self.handler = False
        self.has_uv = False
        self.running = False
        self.allow_transfer = False
        self.transfer_uid = None
        self.caddy_sources = []

    def progress(self, stage):
        self.stage = stage
        print(f'Preparing {stage}...', file=sys.stderr, flush=True)

    @property
    def uid(self):
        return self.account.pw_uid if self.account else None

    run = staticmethod(run)
    ranges = staticmethod(ranges)
    safe_directory = staticmethod(safe_directory)
    safe_home = staticmethod(safe_home)

    def user(self, *args, **kwargs):
        if not self.account or self.uid == 0:
            raise RuntimeError('No unprivileged deployment user')
        return run(*args, account=self.account, **kwargs)

    def check(self, ok, label, remedy=REPAIR, *, guard=False):
        status = 'OK' if ok else 'FAIL'
        self.checks.append((self.group, status, label, remedy))
        if guard and not ok:
            self.blockers.append(label)
        return ok

    def skip(self, label, reason=ADMIN):
        self.checks.append((self.group, 'SKIP', f'{label} — {reason}', reason))

    def python_version(self):
        version = 'Python %d.%d.%d' % sys.version_info[:3]
        if sys.version_info < (3, 9):
            self.checks.append((
                self.group, 'WARN', f'{version} (recommended >= 3.9)',
                'Upgrade system Python to 3.9 or later.',
            ))
        else:
            self.check(True, version)

    def system(self):
        self.group = 'System'
        release = os_release()
        self.codename = release.get('VERSION_CODENAME', '')
        self.check(
            release.get('ID') == 'ubuntu'
            and release.get('VERSION_ID') in ('22.04', '24.04', '26.04')
            and self.codename in ('jammy', 'noble', 'resolute'),
            release.get('PRETTY_NAME', 'Unknown operating system'),
            'Use a supported Ubuntu LTS.', guard=True,
        )
        self.python_version()
        self.check(
            Path('/run/systemd/system').is_dir(), 'systemd',
            'Boot with systemd.', guard=True,
        )
        self.check(self.admin, 'Administrative access', ADMIN, guard=True)
        for tool in ('git', 'curl', 'flock'):
            result = run(tool, '--version')
            package = 'util-linux' if tool == 'flock' else tool
            version = ' '.join(result.stdout.split()[:3])
            self.check(
                result.returncode == 0, version or f'{tool} unavailable',
                f'Install {package}.',
            )

    def account_checks(self):
        self.group = 'Deployment user'
        try:
            self.account = pwd.getpwnam(USER)
        except KeyError:
            self.check(False, 'Missing user deployer')
            if self.admin:
                safe_home(None)
            if HOME.exists() or HOME.is_symlink():
                self.check(False, 'Orphaned deployer home', guard=True)
            self.skip('Password, sudo and keys', 'Create deployer first.')
            return
        self.existing.append(USER)
        account = self.account
        groups = os.getgrouplist(USER, account.pw_gid)
        names = {g.gr_name for g in grp.getgrall() if g.gr_gid in groups}
        privileged = names.intersection({'lxd', 'disk', 'incus-admin'})
        self.check(
            self.uid >= 1000 and 0 not in groups and not privileged,
            f'Unprivileged user deployer (UID {self.uid})', guard=True,
        )
        self.check(
            account.pw_dir == str(HOME)
            and grp.getgrgid(account.pw_gid).gr_name == USER,
            'Standard home and primary group deployer', guard=True,
        )
        self.check(account.pw_shell == '/bin/bash', 'Bash login shell')
        if self.admin or self.uid == os.geteuid():
            password = run('passwd', '-S', USER)
            self.check(
                password.stdout.split()[1:2] == ['L'], 'Password locked',
            )
        else:
            self.skip('Password locked')
        socket = Path('/run/docker.sock')
        accessible = (
            socket.exists() and self.can_probe()
            and self.user('test', '-w', str(socket)).returncode == 0
        )
        self.check(
            'docker' not in names and not accessible,
            'No system Docker access', guard=True,
        )
        if self.admin:
            allowed = not names.intersection({'sudo', 'admin', 'wheel'})
            if shutil.which('sudo'):
                result = run('sudo', '-n', '-l', '-U', USER)
                allowed &= sudo_denied(result)
            self.check(allowed, 'No sudo privileges', guard=True)
        else:
            self.skip('No sudo privileges')
        if self.admin or self.uid == os.geteuid():
            safe_home(self.uid)
        self.check(HOME.is_dir(), 'Home directory')
        if self.admin or self.uid == os.geteuid():
            if self.proxy:
                self.check(
                    not KEYS.exists() or not KEYS.read_text().strip(),
                    'No CI login as proxy checkout owner', guard=True,
                )
            else:
                self.keys()
        else:
            self.skip('SSH authorized_keys and restrictions')

    def keys(self):
        path = CI_KEYS if self.proxy else KEYS
        text = path.read_text(encoding='utf-8') if path.exists() else ''
        keys = {}
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            digest = fingerprint(line)
            if digest:
                safe = restricted(line)
                if self.proxy:
                    enabled = self.handler and line.startswith(FORCED + ' ')
                    safe = enabled or line.startswith(CI_OPTIONS + ' ')
                    if not enabled:
                        self.handler = False
                keys[digest] = keys.get(digest, True) and safe
            else:
                self.check(
                    False, 'Invalid authorized_keys entry',
                    'Review malformed public keys.', guard=True,
                )
        self.ci_keys = sorted(keys)
        count = len(keys)
        self.handler = self.handler and bool(keys) and all(keys.values())
        noun = 'key' if count == 1 else 'keys'
        self.check(bool(keys), f'SSH authorized_keys ({count} {noun})')
        if self.key:
            self.installed = fingerprint(self.key) in keys
            self.check(self.installed, 'Deployment key installed')
        self.check(
            bool(keys) and all(keys.values()), 'SSH key restrictions',
            'Require restricted CI keys without forwarding or PTY.',
            guard=bool(keys),
        )

    def identity(self):
        self.group = 'Repository access'
        if not self.can_probe():
            self.skip('Outgoing Git key', 'Inspect as root or deployer.')
            return
        safe_home(self.uid)
        public = GIT_KEY.with_suffix('.pub')
        if not any(p.exists() or p.is_symlink() for p in (GIT_KEY, public)):
            self.check(False, 'Missing outgoing Git key',
                       'Run host prepare to create the server Git key.')
            return
        for path in (GIT_KEY, public):
            info = path.lstat()
            forbidden = 0o077 if path == GIT_KEY else 0o022
            if (
                not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != self.uid or info.st_mode & forbidden
            ):
                raise ValueError('Unsafe Git key ownership or permissions')
        result = self.user('ssh-keygen', '-y', '-P', '', '-f', str(GIT_KEY))
        key = ' '.join(public.read_text().split()[:2])
        digest = fingerprint(key)
        if digest and (digest in self.ci_keys or (
            self.key and digest == fingerprint(self.key)
        )):
            raise ValueError('CI and Git must use separate SSH identities')
        if self.check(
            result.returncode == 0 and digest
            and key.startswith('ssh-ed25519 ')
            and result.stdout.split()[:2] == key.split(),
            'Matching server Ed25519 pair', 'Review the Git key pair.',
            guard=True,
        ):
            self.git_key = key
            self.git_fingerprint = digest

    def profile_check(self):
        self.group = 'Host profile'
        if PROFILE.is_symlink():
            raise ValueError('Unsafe host profile marker')
        recorded = None
        if PROFILE.exists():
            info = PROFILE.stat()
            if info.st_uid or info.st_mode & 0o022 or not PROFILE.is_file():
                raise ValueError('Untrusted host profile marker')
            record = PROFILE.read_text('ascii').strip()
            recorded, _, path = record.partition('\n')
            if path and path != str(self.path):
                raise ValueError('Service path conflicts with host profile')
        compatible = recorded is None or recorded == self.profile
        if self.proxy:
            legacy = (
                HOME / '.config/systemd/user/docker.service',
                HOME / '.local/share/docker',
                HOME / '.local/bin/uv', Path('/opt/www'),
            )
            compatible &= not any(p.exists() or p.is_symlink() for p in legacy)
            compatible &= bool(recorded or not self.account)
            if self.account:
                compatible &= not Path(
                    f'/run/user/{self.uid}/docker.sock',
                ).exists()
        else:
            compatible &= not (CI_HOME.exists() or CI_HOME.is_symlink()
                               or Path('/opt/reverse-proxy').exists())
        self.check(
            compatible, f'Compatible {self.profile} profile',
            'Resolve conflicting or ambiguous deployment state manually.',
            guard=True,
        )

    def docker(self):
        self.group = 'Rootless Docker'
        self.check(
            system_docker_inactive(), 'System Docker inactive',
            'Use a separate host without system Docker.', guard=True,
        )
        self.check(
            all(
                any(own and count >= 65536 for own, _, count in
                    ranges(kind, self.uid)) for kind in ('uid', 'gid')
            ) and shutil.which('newuidmap') and shutil.which('newgidmap'),
            'Subordinate UID/GID ranges and mapping tools',
        )
        if not self.account:
            self.skip('User Docker and Compose', 'Create deployer first.')
            return
        linger = run('loginctl', 'show-user', USER, '-p', 'Linger', '--value')
        self.check(linger.stdout.strip() == 'yes', 'Linger enabled')
        if not self.can_probe():
            self.skip('Docker service, engine, context, Compose and Buildx')
            return
        states = (('is-enabled', 'enabled'), ('is-active', 'running'))
        for flag, label in states:
            result = self.user('systemctl', '--user', flag, 'docker.service')
            self.check(
                result.returncode == 0, f'Docker user service {label}', DOCKER,
            )
        context = self.shell('docker', 'context', 'show')
        endpoint = self.shell(
            'docker', 'context', 'inspect', 'rootless', '--format',
            '{{.Endpoints.docker.Host}}',
        )
        expected = f'unix:///run/user/{self.uid}/docker.sock'
        local = endpoint.stdout.strip() == expected
        self.check(
            local and context.stdout.strip() == 'rootless',
            'Docker context: rootless', DOCKER,
        )
        if local and context.stdout.strip() == 'rootless':
            engine = self.shell(
                'docker', '--context', 'rootless', 'info', '--format',
                '{{json .SecurityOptions}}',
            )
            self.check(
                engine.returncode == 0 and 'name=rootless' in engine.stdout,
                'Docker Engine (rootless)', DOCKER,
            )
        else:
            self.skip('Docker Engine', 'Configure a local rootless context.')
        self.check(
            self.shell('docker', 'compose', 'version').returncode == 0,
            'Docker Compose',
        )
        help_text = self.shell('docker', 'compose', 'up', '--help')
        self.check(
            '--wait-timeout' in help_text.stdout,
            'Compose --wait-timeout support',
        )
        self.check(
            self.shell('docker', 'buildx', 'version').returncode == 0,
            'Docker Buildx',
        )

    def can_probe(self):
        return self.uid and (self.admin or self.uid == os.geteuid())

    def shell(self, *args):
        # Reproduce the noninteractive Bash startup used by sshd.
        return self.user(
            '/bin/bash', '-c',
            'if test -f ~/.bashrc; then source ~/.bashrc >/dev/null; fi; '
            'exec "$@"', 'bash', *args,
        )

    def tools(self):
        self.group = 'Tools'
        if not self.can_probe():
            self.skip('uv', ADMIN if self.account else 'Create deployer.')
            return
        uv = self.shell('uv', '--version')
        self.has_uv = uv.returncode == 0 and 'uv ' in uv.stdout
        self.check(self.has_uv, 'uv in a noninteractive shell')

    def directory(self):
        self.group = 'Service directory'
        safe_directory(self.path)
        if not self.check(self.path.exists(), f'{self.path} exists'):
            return
        self.existing.append(str(self.path))
        info = self.path.stat()
        if info.st_uid != self.uid and any(self.path.iterdir()):
            if self.proxy and self.allow_transfer:
                self.transfer_uid = info.st_uid
                self.checks.append((
                    self.group, 'WARN', 'Existing proxy requires verification',
                    'Check the transfer result before deploying.',
                ))
            else:
                remedy = 'Choose a new empty directory.'
                if self.proxy:
                    remedy = ('Review the running reverse-proxy checkout. '
                              'Only host prepare --force can transfer it.')
                self.check(
                    False, f'Foreign directory {self.path} is not empty',
                    remedy, guard=True,
                )
        self.check(
            info.st_uid == self.uid and info.st_gid == self.account.pw_gid,
            f'Owner: deployer:deployer (UID {info.st_uid}, GID {info.st_gid})',
        )
        mode = stat.S_IMODE(info.st_mode)
        self.check(mode == 0o750, f'Permissions: {mode:04o} (expected 0750)')
        if self.can_probe():
            self.check(
                self.user('test', '-w', str(self.path)).returncode == 0,
                'Writable by deployer',
            )
        else:
            self.skip('Writable by deployer', 'Run as deployer or root.')

    def ci_account(self):
        ci_account(self)

    def system_engine(self):
        system_engine(self)

    def inspect(self, phase):
        probes = [self.system, self.account_checks, self.profile_check]
        if self.proxy:
            probes.extend([self.ci_account, self.system_engine])
        else:
            probes.extend([self.docker, self.tools])
        probes.extend([self.identity, self.directory])
        for probe in probes:
            try:
                probe()
            except PermissionError:
                self.skip(probe.__name__)
                self.blockers.append('Insufficient access')
            except (OSError, ValueError, KeyError) as exc:
                self.check(False, str(exc), guard=True)
        return {'phase': phase, 'checks': self.checks.copy()}

    def guard(self, force):
        if self.blockers:
            reason = ', '.join(self.blockers)
            raise RuntimeError(f'Failed safety checks: {reason}')
        if self.existing and not force and not self.proxy:
            found = ', '.join(self.existing)
            raise RuntimeError(f'Existing {found}. Review before --force')


def main(path, key, force, apply, profile='deployer', *, creds=False):
    host = Host(path, key, profile)
    if creds:
        credentials(host)
        return
    host.allow_transfer = bool(apply and force and host.proxy)
    reports = [host.inspect('Preflight' if apply else '')]
    data = {'login': sys.argv[1], 'reports': reports, 'profile': profile}
    if len(sys.argv) > 2 and sys.argv[2].isdigit():
        data['port'] = int(sys.argv[2])
    if apply:
        try:
            host.guard(force)
            apply(host)
            host = Host(path, key, profile)
            host.progress('final diagnostics')
            reports.append(host.inspect('Final diagnostics'))
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            hint = ''
            if host.stage != 'preflight':
                hint = ' Fix and resume with --force.'
            data['error'] = f'{host.stage}: {exc}.{hint}'
    data['uid'] = host.uid
    print(json.dumps(data))


def credentials(host):
    data = {'login': sys.argv[1], 'profile': host.profile}
    if len(sys.argv) > 2 and sys.argv[2].isdigit():
        data['port'] = int(sys.argv[2])
    probes = [host.account_checks, host.identity]
    if host.proxy:
        probes.append(host.ci_account)
    for probe in probes:
        try:
            probe()
        except (OSError, ValueError, KeyError):
            data['error'] = 'Review SSH account and key permissions.'
    if host.proxy:
        data['restricted_handler'] = bool(
            host.handler and not host.blockers and 'error' not in data
        )
    data.update(uid=host.uid, git_key=host.git_key, ci_keys=host.ci_keys,
                git_fingerprint=host.git_fingerprint)
    for kind in ('ed25519', 'ecdsa', 'rsa'):
        pub = Path(f'/etc/ssh/ssh_host_{kind}_key.pub')
        try:
            line = pub.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            continue
        key = ' '.join(line.split()[:2])
        if key.startswith(('ssh-', 'ecdsa-')) and fingerprint(key):
            data['host_key'] = key
            break
    print(json.dumps(data))
