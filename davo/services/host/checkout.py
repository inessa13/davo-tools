"""Unprivileged, resumable project worker (isolated Python 3.6+)."""

import fcntl
import json
import os
import re
import shlex
import stat
import subprocess
import tempfile
from pathlib import Path

from .applications import Application, Refusal
from .repositories import HOST_KEYS, repository_identity, repository_url

SSH = (
    'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes '
    '-o UpdateHostKeys=no -o ClearAllForwardings=yes -o ConnectTimeout=15 '
    '-o ControlMaster=no -o ControlPath=none'
)
TOOLS = (
    'git', '-c', 'http.sslVerify=true', '-c', 'http.followRedirects=false',
    '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null',
    '-c', 'credential.interactive=false', '-c', 'protocol.file.allow=never',
)


def invoke(*command, cwd=None, ssh=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0',
               GIT_SSH_COMMAND=ssh or SSH, GIT_ALLOW_PROTOCOL='https:ssh')
    try:
        return subprocess.run(
            command, cwd=str(cwd) if cwd else None, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            stdin=subprocess.DEVNULL, timeout=180, encoding='utf-8',
            errors='replace',
        )
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(command, 127, '', '')


def git(path, *args):
    result = invoke(*TOOLS, *args, cwd=path)
    if result.returncode:
        raise Refusal('Git operation failed. Review checkout permissions.')
    return result.stdout.strip()


def identity(url):
    result = repository_identity(url)
    if not result:
        raise Refusal('Unexpected Git origin or embedded credentials')
    return result


def guarded(path, directory=True):
    """Reject symlinks, shared writers and unexpected owners before use."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    valid = stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if not valid or info.st_mode & 0o022 or info.st_uid != os.getuid():
        raise Refusal('Unsafe path, ownership or permissions')
    return True


def boundary(base, path):
    relative = path.relative_to(base)
    current = base
    for part in ('', *relative.parts):
        current = current / part
        if guarded(current) and not os.access(str(current), os.W_OK | os.X_OK):
            raise Refusal('Checkout directory is not writable')


def local_value(path, field):
    result = invoke(*TOOLS, 'config', '--local', '--get-all', field, cwd=path)
    if result.returncode == 1:
        return None
    values = result.stdout.splitlines()
    if result.returncode or len(values) != 1:
        raise Refusal('Ambiguous local Git settings')
    return values[0]


def verify(path, expected, binding):
    if not path.exists() or not any(path.iterdir()):
        return None
    if not guarded(path / '.git') or not guarded(path / '.git/config', False):
        raise Refusal('Nonempty destination is not a checkout')
    if git(path, 'rev-parse', '--show-toplevel') != str(path):
        raise Refusal('Unexpected checkout root')
    origin = local_value(path, 'remote.origin.url')
    if not origin or identity(origin) != identity(expected) or (
        git(path, 'remote', 'get-url', '--all', 'origin') != origin
    ):
        raise Refusal('Wrong or redirected Git origin')
    target = local_value(path, 'deployment.target')
    if target is not None and target != binding:
        raise Refusal('Conflicting deployment.target')
    if git(path, 'status', '--porcelain', '--untracked-files=all',
           '--ignore-submodules=none'):
        raise Refusal('Dirty checkout. Review local changes manually.')
    return origin


def _missing_host(error, provider):
    # OpenSSH uses this diagnostic only for a new host in strict mode.
    return any(re.fullmatch(
        r'No [\w-]+ host key is known for ' + re.escape(provider)
        + r' and you have requested strict checking\.', line,
    ) for line in error.splitlines())


def _require_missing(file, provider):
    if not guarded(file, False):
        return
    result = invoke('ssh-keygen', '-F', provider, '-f', str(file))
    if result.returncode != 1 or result.stderr:
        raise Refusal(f'Review existing known_hosts for {provider}.')


def _save_host(file, provider, entry):
    # Different projects may be prepared concurrently under the same account.
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
    flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(str(file), flags, 0o600), 'a+b') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(stream.fileno())
        if not os.path.samestat(info, file.lstat()):
            raise Refusal('SSH known_hosts changed during preparation.')
        _require_missing(file, provider)
        prefix = ''
        if info.st_size:
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b'\n':
                prefix = '\n'
        stream.write((prefix + entry).encode('ascii'))


def _probe(url, directory, ssh=None):
    # Capture authentication milestones only on SSH read probes. Never
    # persist verbose logging in the checkout or print the raw trace.
    command = (*TOOLS, 'ls-remote', '--exit-code', url, 'HEAD')
    if not url.startswith('https:'):
        ssh = (ssh or SSH) + ' -v'
    return invoke(*command, cwd=directory, ssh=ssh)


def _first_access(provider, url, directory):
    folder = Path.home() / '.ssh'
    if not guarded(folder):
        raise Refusal('Run host prepare to set up the Git identity.')
    file = folder / 'known_hosts'
    _require_missing(file, provider)
    entry = f'{provider} ssh-ed25519 {HOST_KEYS[provider]}\n'
    with tempfile.NamedTemporaryFile(dir=str(folder)) as candidate:
        candidate.write(entry.encode('ascii'))
        candidate.flush()
        ssh = (SSH + ' -o HostKeyAlgorithms=ssh-ed25519 '
               + '-o UserKnownHostsFile=' + shlex.quote(candidate.name))
        result = _probe(url, directory, ssh)
    if not result.returncode:
        _save_host(file, provider, entry)
        return _probe(url, directory)
    return result


def _ssh_failure(provider, trace, fingerprint):
    """Use only fixed messages and the locally verified host fingerprint."""
    lines = trace.splitlines()

    def matches(prefix):
        return any(line.startswith(prefix) and fingerprint in line.split()
                   for line in lines)

    success = ('Authenticated to ', 'debug1: Authentication succeeded (')
    if any(line.startswith(success) for line in lines):
        accepted = matches('debug1: Server accepts key: ')
        identity_hint = f' with {fingerprint}' if accepted else ''
        raise Refusal(
            f'SSH authentication to {provider} succeeded{identity_hint}. '
            'Repository read failed. Check the repository path and read '
            'permissions for the identity in davo ops host creds, then '
            'retry project prepare.',
        )
    if 'permission denied (publickey' in trace.lower():
        offered = matches('debug1: Offering public key: ')
        if fingerprint and not offered:
            reason = (f'Could not confirm SSH offered {fingerprint}. '
                      'Check deployer SSH identity selection.')
        elif offered:
            reason = (f'SSH offered {fingerprint}. Compare it with the '
                      'registered key.')
        else:
            reason = 'Check the registered outgoing public key.'
        raise Refusal(
            f'SSH public key authentication failed on {provider}. {reason} '
            'Check davo ops host creds and retry project prepare.',
        )


def access(url, directory, *, prepare=False, fingerprint=None):
    provider, _ = identity(url)
    url = repository_url(url)
    if provider == 'bitbucket.org' and not url.startswith('https:'):
        provider = 'ssh.bitbucket.org'
    resolved = git(directory, 'ls-remote', '--get-url', url)
    if resolved != url:
        raise Refusal('Refusing a rewritten Git URL')
    result = _probe(url, directory)
    if (result.returncode and not url.startswith('https:')
            and _missing_host(result.stderr, provider)):
        if not prepare:
            raise Refusal(
                f'Unknown SSH host {provider}. Run project prepare to '
                'verify its published host key.',
            )
        result = _first_access(provider, url, directory)
    if not result.returncode:
        return
    _access_failure(provider, result, url, fingerprint)


def _access_failure(provider, result, url, fingerprint):
    if result.returncode == 2:
        raise Refusal(
            f'No repository HEAD on {provider}. Check the default branch.',
        )
    debug = ('debug1:', 'debug2:', 'debug3:', 'OpenSSH_')
    error = '\n'.join(line.lower() for line in result.stderr.splitlines()
                      if not line.startswith(debug))
    if any(token in error for token in (
        'host key', 'identification has changed', 'certificate', 'ssl',
    )):
        raise Refusal(
            f'Verify {provider} independently. Check host keys or TLS.',
        )
    if any(token in error for token in (
        'could not resolve', 'timed out', 'connection refused', 'unreachable',
    )):
        raise Refusal(f'Check connectivity to {provider}.')
    if not url.startswith('https:'):
        _ssh_failure(provider, result.stderr, fingerprint)
    if any(token in error for token in (
        'denied', 'authentication', 'not found', 'username',
        '401', '403', 'could not read password',
    )):
        raise Refusal(
            f'Access denied by {provider}. Run davo ops host creds, '
            'register the public key and retry project prepare.',
        )
    raise Refusal(f'Check connectivity to {provider} and the repository.')


def submodule(path, prepare):
    name = 'vendor/davo-tools'
    record = git(path, 'ls-tree', 'HEAD', '--', name).split()
    if len(record) != 4 or record[0] != '160000':
        raise Refusal('Missing pinned davo-tools submodule')
    sub = path / name
    boundary(path, sub)
    if not guarded(path / '.gitmodules', False):
        raise Refusal('Missing .gitmodules')
    field = 'submodule.' + name + '.url'
    url = git(path, 'config', '-f', '.gitmodules', '--get', field)
    expected = ('github.com', 'inessa13/davo-tools')
    override = local_value(path, field)
    if identity(url) != expected or override not in (None, url):
        raise Refusal('Unexpected davo-tools submodule URL')
    configured = git(path, 'config', '-f', '.gitmodules', '--get',
                     'submodule.' + name + '.path')
    if configured != name:
        raise Refusal('Unexpected davo-tools submodule path')
    if prepare and (not sub.exists() or not any(sub.iterdir())):
        access(url, path, prepare=True)
        git(path, 'submodule', 'update', '--init', '--checkout', '--', name)
    if (
        not sub.exists() or not guarded(sub / '.git', False)
        or git(sub, 'rev-parse', 'HEAD') != record[2]
        or identity(git(sub, 'remote', 'get-url', 'origin')) != expected
        or git(sub, 'status', '--porcelain')
    ):
        raise Refusal('Verify pinned davo-tools revision and local changes')


class Checkout:
    def __init__(self, target, prepare):
        self.target = target
        self.prepare = prepare
        self.path = Path(target['path'])
        self.base = Path(target.get('base', self.path))
        self.checks = []
        self.volumes = []

    def check(self, ok, label, remedy='', group='Preparation'):
        self.checks.append((group, 'OK' if ok else 'FAIL', label, remedy))

    def application(self, ok, label, remedy='Review prerequisites.'):
        self.check(ok, label, remedy, 'Application')

    def repository(self):
        target = self.target
        path = self.path
        url = repository_url(target['repository'])
        provider, slug = identity(url)
        binding = None
        if provider == 'bitbucket.org':
            binding = slug + ':' + target['environment']
        boundary(self.base, path)
        origin = verify(path, url, binding)
        endpoint = repository_url(origin or url)
        accessible = True
        try:
            access(endpoint, path if origin else self.base,
                   prepare=self.prepare,
                   fingerprint=target.get('git_fingerprint'))
        except Refusal as exc:
            accessible = False
            self.check(False, 'Git access', str(exc))
            self.prepare = False
        if accessible:
            self.check(True, 'Authenticated Git access')
        if not origin and self.prepare:
            boundary(self.base, path)
            if verify(path, url, binding) is not None:
                raise Refusal('Destination changed during preparation')
            path.mkdir(parents=True, exist_ok=True, mode=0o750)
            git(self.base, 'clone', '--', url, str(path))
        self.check_checkout(url, binding, accessible, origin or url)

    def check_checkout(self, url, binding, accessible, expected_origin):
        path = self.path
        boundary(self.base, path)
        origin = verify(path, url, binding)
        if not origin:
            self.check(False, 'Checkout missing', 'Run project prepare.')
            self.checks.append(('Application', 'SKIP', 'No checkout', ''))
            return False
        if origin != expected_origin:
            raise Refusal('Git origin changed during preparation')
        self.check(True, 'Clean checkout, owner, permissions and origin')
        app = Application(self, invoke, guarded, git)
        app.preflight()
        if self.target['name'] == 'personal_site':
            submodule(path, self.prepare)
            self.check(True, 'Pinned davo-tools submodule')
        endpoint = repository_url(origin)
        if endpoint != origin:
            if self.prepare:
                git(path, 'remote', 'set-url', 'origin', endpoint,
                    '^' + re.escape(origin) + '$')
                origin = verify(path, url, binding)
                if origin != endpoint:
                    raise Refusal('Cannot confirm the Bitbucket SSH origin')
            self.check(origin == endpoint, 'Bitbucket SSH origin',
                       'Run project prepare to switch to ssh.bitbucket.org.')
        if self.prepare:
            if not origin.startswith('https:') and local_value(
                path, 'core.sshCommand',
            ) is None:
                git(path, 'config', '--local', 'core.sshCommand', SSH)
            if binding and local_value(path, 'deployment.target') is None:
                git(path, 'config', '--local', 'deployment.target', binding)
            access(origin, path,
                   fingerprint=self.target.get('git_fingerprint'))
        if binding:
            remedy = ('Run project prepare.' if accessible else
                      'Restore Git access and retry project prepare.')
            self.check(local_value(path, 'deployment.target') == binding,
                       'Bitbucket deployment.target', remedy)
        if self.target.get('install_probe'):
            if origin.startswith('https:') or not accessible:
                raise Refusal('Require prepared SSH access.')
            if (git(path, 'rev-parse', '--abbrev-ref', 'HEAD')
                    not in ('master', 'HEAD')
                    or git(path, 'rev-parse', '--absolute-git-dir')
                    != str(path / '.git')
                    or git(path, 'rev-parse', '--is-shallow-repository')
                    != 'false'
                    or git(path, 'status', '--porcelain',
                           '--untracked-files=all', '--ignored')):
                raise Refusal('Require a clean prepared SSH checkout.')
        else:
            app.inspect()
        return True

    def inspect(self):
        try:
            boundary(self.base, self.path)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            lock = os.open(str(self.base), flags)
            try:
                if self.prepare:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.repository()
            finally:
                os.close(lock)
        except Refusal as exc:
            self.check(False, 'Project preparation stopped', str(exc))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            self.check(False, 'Cannot confirm project state',
                       'Check deployment lock, files and permissions.')
        if not any(c[0] == 'Application' for c in self.checks):
            self.checks.append(('Application', 'SKIP', 'Requires safe setup',
                                'Review preparation failures.'))
        return {'checks': self.checks, 'volumes': self.volumes}


def checkout_main(target, prepare):
    print(json.dumps(Checkout(target, prepare).inspect()))
