"""Transfer only a verified, running reverse-proxy checkout (Python 3.6+)."""

import json
import os
import pwd
import re
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

from .caddy import CADDY_VARIANTS, CADDYFILE
from .proxy import ENGINE, live_caddy_bind
from .repositories import BITBUCKET_PREFIX, GITHUB_PREFIX
from .runtime import run

ORIGIN = BITBUCKET_PREFIX + r'davo/reverse-proxy(?:\.git)?'
# The reverse-proxy installer supplies its password separately via askpass.
INSTALLER_URL = 'https://x-token-auth@bitbucket.org/davo/reverse-proxy.git'
SECONDARY_URL = (
    rf'(?:{BITBUCKET_PREFIX}|{GITHUB_PREFIX})'
    r'[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*'
)
TARGET = 'davo/reverse-proxy:staging'


def _config_label(name):
    # Git subsections may contain a private URL or a branch name.
    parts = name.split('.')
    section, option = parts[0], parts[-1]
    if len(parts) < 2 or not all(
        re.fullmatch('[a-z][a-z0-9-]{0,63}', field)
        for field in (section, option)
    ):
        return 'unrecognized key'
    return section + ('.*.' if len(parts) > 2 else '.') + option


def _check_secondary(name, settings):
    urls = settings.get('url', [])
    if len(urls) != 1:
        raise ValueError('Expected exactly one URL per additional Git remote')
    if urls[0] != INSTALLER_URL and not re.fullmatch(SECONDARY_URL, urls[0]):
        raise ValueError(
            'Review additional Git remote URL. Use GitHub or Bitbucket SSH '
            'or HTTPS without embedded credentials.',
        )
    for value in settings.get('fetch', []):
        if not re.fullmatch(
            r'\+?refs/heads/(\*|[\w./-]+):refs/remotes/'
            + re.escape(name) + r'/\1', value, re.ASCII,
        ) or '..' in value:
            raise ValueError('Review additional remote fetch mapping')


def _checkout_config(git):
    # NUL separates entries, even when a subsection or value has newlines.
    raw = git('config', '--file', '.git/config', '--no-includes',
              '--null', '--list')
    names = set()
    remotes = {}
    for item in raw.split('\0')[:-1]:
        name, _, value = item.partition('\n')
        names.add(name)
        remote = re.fullmatch(
            r'remote\.(\w[\w.-]*)\.(url|fetch)', name, re.ASCII,
        )
        if remote:
            alias, field = remote.groups()
            settings = remotes.setdefault(alias, {})
            settings.setdefault(field, []).append(value)
            continue
        if not re.fullmatch(
            r'core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|'
            r'ignorecase|precomposeunicode)|'
            r'branch\..+\.(?:remote|merge|rebase)|deployment\.target|'
            r'user\.(?:name|email)', name,
        ):
            raise ValueError(
                'Review nonstandard local Git configuration '
                f'({_config_label(name)})',
            )
    origin = remotes.pop('origin', {}).get('url', [])
    if len(origin) != 1 or not re.fullmatch(ORIGIN, origin[0]):
        raise ValueError('Expected one Bitbucket davo/reverse-proxy origin')
    for alias, settings in remotes.items():
        _check_secondary(alias, settings)
    return names


def checkout_revision(path, owner, configs):
    """Run read-only local Git as the current owner. Never relay Git output."""
    def git(*args):
        result = run(
            'env', 'GIT_CONFIG_NOSYSTEM=1', 'GIT_CONFIG_GLOBAL=/dev/null',
            'GIT_OPTIONAL_LOCKS=0', 'GIT_TERMINAL_PROMPT=0',
            'GIT_ALLOW_PROTOCOL=', 'git', '-C', str(path),
            '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
            '-c', 'core.untrackedCache=false', *args, account=owner,
        )
        if result.returncode:
            raise ValueError('Cannot verify the local reverse-proxy checkout')
        return result.stdout.rstrip('\n')

    config = _checkout_config(git)
    if git('rev-parse', '--show-toplevel') != str(path):
        raise ValueError('Unexpected reverse-proxy checkout root')
    origin = git('remote', 'get-url', '--all', 'origin')
    if not re.fullmatch(ORIGIN, origin):
        raise ValueError('Expected Bitbucket davo/reverse-proxy origin')
    if 'deployment.target' in config and git(
        'config', '--local', '--get-all', 'deployment.target',
    ) != TARGET:
        raise ValueError('Conflicting reverse-proxy deployment.target')
    git('ls-files', '--error-unmatch', '--', 'compose.yaml', *configs)
    if any(not line.startswith('H ') for line in
           git('ls-files', '-v').splitlines()):
        raise ValueError('Review hidden or unmerged index entries')
    if git('status', '--porcelain', '--untracked-files=all', '--ignored',
           '--ignore-submodules=none'):
        raise ValueError('Review dirty, untracked or ignored checkout files')
    revision = git('rev-parse', '--verify', 'HEAD^{commit}')
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('Cannot verify reverse-proxy revision')
    return revision


def running_caddy(path, configs):
    """Identify the live service and its persistent mounts."""
    result = run(
        *ENGINE, 'ps', '-q', '--no-trunc', '--filter',
        'label=com.docker.compose.project=reverse-proxy', '--filter',
        'label=com.docker.compose.service=caddy',
    )
    container = result.stdout.strip()
    if result.returncode or not re.fullmatch('[0-9a-f]{64}', container):
        raise ValueError('Expected one running reverse-proxy Caddy service')
    details = run(*ENGINE, 'inspect', container)
    if details.returncode:
        raise ValueError('Cannot verify the running Caddy service')
    item, = json.loads(details.stdout)
    labels = item['Config'].get('Labels') or {}
    image = item['Config'].get('Image', '')
    if not re.fullmatch(
        r'(?:(?:docker\.io/)?library/)?caddy(?::[\w.-]+)?'
        r'(?:@sha256:[a-f0-9]{64})?',
        image,
    ):
        raise ValueError('Expected the Caddy image for reverse-proxy')
    prefix = 'com.docker.compose.'
    if not (
        item['State']['Running']
        and labels[prefix + 'project'] == 'reverse-proxy'
        and labels[prefix + 'service'] == 'caddy'
        and labels[prefix + 'project.working_dir'] == str(path)
        and labels[prefix + 'project.config_files']
        == str(path / 'compose.yaml')
    ):
        raise ValueError('Caddy does not match the selected checkout')
    ports = item['NetworkSettings']['Ports']
    for port in ('80', '443'):
        bindings = ports.get(port + '/tcp') or []
        if not any(b['HostPort'] == port for b in bindings):
            raise ValueError('Missing Caddy TCP publication')
    volumes = {}
    config = live_caddy_bind(path, item)
    if not config or (
        config == 'conf' and CADDYFILE not in configs
        or config in CADDY_VARIANTS and config not in configs
    ):
        raise ValueError('Unexpected Caddy configuration mount')
    for mount in item['Mounts']:
        destination = mount['Destination']
        if destination in ('/data', '/config'):
            if mount['Type'] != 'volume' or not mount['RW']:
                raise ValueError('Unexpected Caddy storage mount')
            volumes[destination] = mount['Name']
    expected = {'/data': 'reverse-proxy_caddy_data',
                '/config': 'reverse-proxy_caddy_config'}
    if volumes != expected:
        raise ValueError('Verify Caddy mounts and named volumes')
    result = run(*ENGINE, 'volume', 'inspect', *expected.values())
    if result.returncode:
        raise ValueError('Cannot inspect Caddy volumes')
    records = json.loads(result.stdout)
    if {item['Name'] for item in records} != set(expected.values()):
        raise ValueError('Missing Caddy volume')
    for record in records:
        labels = record.get('Labels') or {}
        if (labels.get(prefix + 'project') != 'reverse-proxy'
                or record.get('Driver') != 'local' or record.get('Options')):
            raise ValueError('Review Caddy volume ownership and driver')
    return container, item['State']['StartedAt'], config


def _mount_id(fd):
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as stream:
        for line in stream:
            if line.startswith('mnt_id:'):
                return int(line.split()[1])
    raise ValueError('Cannot verify checkout mount boundaries')


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def check_checkout_entry(fd, relative, owner, mount):
    info = os.fstat(fd)
    name = ascii(str(relative))
    if info.st_uid != owner.pw_uid or info.st_gid != owner.pw_gid:
        raise ValueError(
            f'Unexpected owner of {name} (UID:GID {info.st_uid}:'
            f'{info.st_gid}, expected {owner.pw_uid}:{owner.pw_gid})',
        )
    if info.st_mode & 0o7002:
        mode = stat.S_IMODE(info.st_mode)
        raise ValueError(f'Unsafe permissions {mode:04o} on {name}')
    if _mount_id(fd) != mount:
        raise ValueError(f'Unexpected nested mount at {name}')
    return info


def _open_tree(stack, path, owner):
    """Pin the entire checkout, including Git metadata, before changes."""
    root = os.open(str(path), os.O_DIRECTORY | os.O_NOFOLLOW)
    stack.callback(os.close, root)
    mount = _mount_id(root)
    entries = {}

    def visit(fd, relative):
        info = check_checkout_entry(fd, relative, owner, mount)
        if stat.S_ISDIR(info.st_mode):
            for name in os.listdir(fd):
                child_path = relative / name
                hook = relative == Path('.git/hooks')
                if (
                    hook and not name.endswith('.sample')
                    or name == '.git' and relative != Path('.')
                    or str(child_path) in (
                        '.git/objects/info/alternates', '.git/commondir',
                        '.git/worktrees', '.git/modules', '.git/index.lock',
                    )
                ):
                    raise ValueError('Review nonstandard Git metadata')
                before = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not (stat.S_ISDIR(before.st_mode)
                        or stat.S_ISREG(before.st_mode)):
                    raise ValueError('Refusing checkout link or special file')
                child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW |
                                os.O_NONBLOCK, dir_fd=fd)
                stack.callback(os.close, child)
                if _stamp(before) != _stamp(os.fstat(child)):
                    raise ValueError('Checkout changed during inspection')
                visit(child, child_path)
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Refusing shared or unexpected checkout file')
        # Children first so the service directory changes hands last.
        entries[relative] = (fd, info)

    visit(root, Path('.'))
    configs = (CADDYFILE,)
    if Path(CADDYFILE) not in entries and any(
        Path(name) in entries for name in CADDY_VARIANTS
    ):
        configs = CADDY_VARIANTS
    for name in ('.git/config', '.git/HEAD', 'compose.yaml', *configs):
        entry = entries.get(Path(name))
        if entry is None:
            raise ValueError(f'Missing checkout file {name}')
        if not stat.S_ISREG(entry[1].st_mode):
            raise ValueError(f'Expected a regular checkout file at {name}')
    return entries, configs


def _restore(changed):
    failed = False
    for fd, info in reversed(changed):
        try:
            os.fchown(fd, info.st_uid, info.st_gid)
            os.fchmod(fd, stat.S_IMODE(info.st_mode))
        except OSError:
            failed = True
    if failed:
        raise RuntimeError('Ownership recovery incomplete. Inspect manually.')


class ProxyTransfer:
    def __init__(self, host, stack):
        self.path = host.path
        self.owner = pwd.getpwuid(host.transfer_uid)
        if (self.owner.pw_uid < 1000 or self.owner.pw_name != sys.argv[1]
                or self.path.name != 'reverse-proxy' or not host.running):
            raise ValueError('Require SSH owner of a running reverse-proxy')
        self.entries, self.configs = _open_tree(stack, self.path, self.owner)
        self.original = self.verify(self.owner)

    def verify(self, account):
        revision = checkout_revision(self.path, account, self.configs)
        return revision, running_caddy(self.path, self.configs)

    def apply(self, account):
        changed = []
        if self.verify(self.owner) != self.original:
            raise ValueError('Live proxy or revision changed')
        for fd, before in self.entries.values():
            if _stamp(os.fstat(fd)) != _stamp(before):
                raise ValueError('Checkout metadata changed')
        try:
            for name, (fd, before) in self.entries.items():
                if _stamp(os.fstat(fd)) != _stamp(before):
                    raise ValueError('Checkout changed during transfer')
                mode = stat.S_IMODE(before.st_mode) & ~0o020
                if name == Path('.'):
                    mode = 0o750
                os.fchown(fd, account.pw_uid, account.pw_gid)
                changed.append((fd, before))
                if mode != stat.S_IMODE(before.st_mode):
                    os.fchmod(fd, mode)
            if self.verify(account) != self.original:
                raise ValueError('Proxy verification failed after transfer')
        except BaseException:
            _restore(changed)
            raise


def transfer_proxy(host, setup):
    host.progress('existing reverse-proxy checks')
    host.safe_directory(host.path)
    with ExitStack() as stack:
        transfer = ProxyTransfer(host, stack)
        setup(host)
        host.safe_directory(host.path)
        host.progress('reverse-proxy ownership transfer')
        transfer.apply(host.account)
