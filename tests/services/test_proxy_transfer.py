"""Forced preparation against a real local Git checkout and fake Docker."""

import fcntl
import json
import os
import pwd
import stat
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from davo.services.host import provision, remote, transfer


def _git(root, *args):
    return subprocess.run(
        ['git', '-C', str(root), '-c', 'user.name=Test',
         '-c', 'user.email=local@example.org', *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def _seed(root):
    root.mkdir(mode=0o755)
    _git(root, 'init')
    _git(root, 'remote', 'add', 'origin',
         'git@bitbucket.org:davo/reverse-proxy.git')
    (root / 'conf').mkdir()
    (root / 'conf/Caddyfile').write_text(':80\n', 'ascii')
    (root / 'compose.yaml').write_text('services: {}\n', 'ascii')
    (root / '.gitignore').write_text('private.env\n', 'ascii')
    (root / 'install.sh').write_text('#!/bin/sh\n', 'ascii')
    for name, mode in [('compose.yaml', 0o664), ('conf', 0o775),
                       ('install.sh', 0o775)]:
        (root / name).chmod(mode)
    _git(root, 'add', '.')
    _git(root, 'commit', '-m', 'existing installation')


def _container(root):
    return {
        'State': {'Running': True, 'StartedAt': 'original start'},
        'Config': {'Image': 'caddy:2.11.4-alpine', 'Labels': {
            'com.docker.compose.project': 'reverse-proxy',
            'com.docker.compose.service': 'caddy',
            'com.docker.compose.project.working_dir': str(root),
            'com.docker.compose.project.config_files': str(
                root / 'compose.yaml',
            ),
        }},
        'NetworkSettings': {'Ports': {
            '80/tcp': [{'HostPort': '80'}],
            '443/tcp': [{'HostPort': '443'}],
            '443/udp': None,
        }},
        'Mounts': [
            {'Destination': '/etc/caddy', 'Type': 'bind', 'RW': False,
             'Source': str(root / 'conf')},
            {'Destination': '/data', 'Type': 'volume', 'RW': True,
             'Name': 'reverse-proxy_caddy_data'},
            {'Destination': '/config', 'Type': 'volume', 'RW': True,
             'Name': 'reverse-proxy_caddy_config'},
        ],
    }


def _snapshot(root):
    return {
        p: (p.lstat().st_mode, p.lstat().st_uid, p.lstat().st_gid,
            p.read_bytes() if p.is_file() and not p.is_symlink() else None)
        for p in (root, *root.rglob('*'))
    }


@pytest.fixture(name='live')
def _live(tmp_path, monkeypatch):
    root = tmp_path / 'reverse-proxy'
    _seed(root)
    owner = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(sys, 'argv', ['-', owner.pw_name])
    host = remote.Host(root, None, 'proxy')
    host.running = True
    monkeypatch.setattr(remote, 'safe_directory', Mock())
    host.safe_directory = Mock()
    host.allow_transfer = True
    host.directory()
    host.guard(True)
    service = _container(root)
    volumes = [
        {'Name': 'reverse-proxy_caddy_' + name, 'Driver': 'local',
         'Labels': {'com.docker.compose.project': 'reverse-proxy'}}
        for name in ('data', 'config')
    ]
    run = transfer.run

    def capture(*args, **kwargs):
        if args[0] == 'env':
            assert kwargs['account'].pw_uid == owner.pw_uid
            return run(*args, **kwargs)
        assert args[:3] == transfer.ENGINE
        if args[3:5] == ('volume', 'inspect'):
            output = json.dumps(volumes)
            return subprocess.CompletedProcess(args, 0, output, '')
        assert args[3] in ('ps', 'inspect')
        output = 'a' * 64 if args[3] == 'ps' else json.dumps([service])
        return subprocess.CompletedProcess(args, 0, output, '')

    monkeypatch.setattr(transfer, 'run', capture)
    setup = Mock()

    def prepare(account_host):
        account_host.account = owner

    setup.side_effect = prepare
    monkeypatch.setattr(provision, '_setup', setup)
    return SimpleNamespace(root=root, host=host, service=service,
                           volumes=volumes, setup=setup)


@pytest.mark.parametrize('profile,force', [
    ('proxy', False), ('deployer', False), ('deployer', True),
])
def test_foreign_ownership_guard(live, profile, force):
    host = remote.Host(live.root, None, profile)
    host.allow_transfer = force
    host.directory()
    with pytest.raises(RuntimeError, match='Foreign directory'):
        host.guard(force)
    assert host.transfer_uid is None


def test_force_preserves_checkout_and_permissions(live, monkeypatch):
    root = live.root
    before = _snapshot(root)
    change = Mock(wraps=os.fchown)
    monkeypatch.setattr(os, 'fchown', change)
    provision.provision(live.host)
    live.setup.assert_called_once()
    after = _snapshot(root)
    assert change.call_count == len(before)
    assert before.keys() == after.keys()
    for path, (mode, uid, gid, contents) in before.items():
        expected = (stat.S_IFDIR | 0o750) if path == root else mode & ~0o020
        assert after[path] == (expected, uid, gid, contents)
    assert not _git(root, '--no-optional-locks', 'status', '--porcelain')
    repeat = remote.Host(root, None, 'proxy')
    repeat.account = live.host.account
    repeat.allow_transfer = True
    repeat.directory()
    assert repeat.transfer_uid is None


@pytest.mark.parametrize('problem', [
    'dirty', 'staged', 'untracked', 'ignored', 'target', 'origin', 'not-git',
    'link', 'hardlink', 'fifo', 'mode', 'hook', 'inactive', 'volume', 'mount',
    'ports', 'service', 'login', 'skip-worktree', 'configuration', 'image',
    'volume-owner',
])
def test_reject_before_provisioning(live, problem, monkeypatch):
    root = live.root
    if problem in ('dirty', 'staged'):
        (root / 'compose.yaml').write_text('changed', 'ascii')
        if problem == 'staged':
            _git(root, 'add', '.')
    elif problem == 'untracked':
        (root / 'unexpected').touch()
    elif problem == 'ignored':
        (root / 'private.env').write_text('sensitive', 'ascii')
    elif problem == 'target':
        _git(root, 'config', 'deployment.target', 'davo/reverse-proxy:prod')
    elif problem == 'origin':
        _git(root, 'remote', 'set-url', 'origin',
             'https://sensitive@bitbucket.org/davo/reverse-proxy.git')
    elif problem == 'not-git':
        (root / '.git').rename(root / 'other')
    elif problem == 'link':
        (root / 'shortcut').symlink_to(root / 'conf')
    elif problem == 'hardlink':
        (root.parent / 'external').hardlink_to(root / 'compose.yaml')
    elif problem == 'fifo':
        os.mkfifo(root / 'pipe')
    elif problem == 'mode':
        (root / 'compose.yaml').chmod(0o666)
    elif problem == 'hook':
        (root / '.git/hooks/post-checkout').touch()
    elif problem == 'inactive':
        live.service['State']['Running'] = False
    elif problem == 'volume':
        live.service['Mounts'][1]['Name'] = 'foreign'
    elif problem == 'mount':
        live.service['Mounts'][0]['RW'] = True
    elif problem == 'ports':
        live.service['NetworkSettings']['Ports']['443/tcp'] = None
    elif problem == 'service':
        live.service['Config']['Labels']['com.docker.compose.service'] = 'web'
    elif problem == 'image':
        live.service['Config']['Image'] = 'other:latest'
    elif problem == 'volume-owner':
        live.volumes[0]['Labels'] = {}
    elif problem == 'login':
        monkeypatch.setattr(sys, 'argv', ['-', 'another-operator'])
    elif problem == 'skip-worktree':
        _git(root, 'update-index', '--skip-worktree', 'compose.yaml')
    else:
        _git(root, 'config', 'core.sshCommand', 'sensitive')
    before = _snapshot(root)
    with pytest.raises(ValueError) as error:
        provision.provision(live.host)
    assert 'sensitive' not in str(error.value)
    live.setup.assert_not_called()
    assert _snapshot(root) == before


@pytest.mark.parametrize('name', [
    '.git/config', '.git/HEAD', 'compose.yaml', 'conf/Caddyfile',
])
@pytest.mark.parametrize('directory', [False, True])
def test_required_checkout_file(live, name, directory):
    path = live.root / name
    path.unlink()
    if directory:
        path.mkdir()
    before = _snapshot(live.root)
    with pytest.raises(ValueError) as error:
        provision.provision(live.host)
    assert name in str(error.value)
    assert ('regular' if directory else 'Missing') in str(error.value)
    live.setup.assert_not_called()
    assert _snapshot(live.root) == before


def test_identify_unsafe_entry(live, monkeypatch):
    owner = pwd.getpwuid(os.getuid())
    fd = os.open(live.root, os.O_RDONLY)
    try:
        wrong = SimpleNamespace(pw_uid=owner.pw_uid + 1, pw_gid=owner.pw_gid)
        with pytest.raises(ValueError, match='owner.*ORIG_HEAD.*UID:GID'):
            transfer.check_checkout_entry(fd, '.git/ORIG_HEAD', wrong, 0)
        monkeypatch.setattr(transfer, '_mount_id', lambda _: 1)
        with pytest.raises(ValueError, match='nested mount.*conf'):
            transfer.check_checkout_entry(fd, 'conf', owner, 0)
        live.root.chmod(0o777)
        with pytest.raises(ValueError, match='0777') as error:
            transfer.check_checkout_entry(fd, 'bad\n\x1b[31m', owner, 1)
        assert '\n' not in str(error.value)
        assert '\x1b' not in str(error.value)
    finally:
        os.close(fd)


@pytest.mark.parametrize('key,label', [
    ('core.sshCommand', 'core.sshcommand'),
    ('url.https://sensitive@example.org/.insteadOf', 'url.*.insteadof'),
    ('http.https://sensitive@example.org/.extraHeader', 'http.*.extraheader'),
])
def test_git_error_redacts_subsection_and_value(live, key, label):
    _git(live.root, 'config', key, 'sensitive')
    before = _snapshot(live.root)
    with pytest.raises(ValueError) as error:
        provision.provision(live.host)
    assert label in str(error.value)
    assert 'sensitive' not in str(error.value)
    live.setup.assert_not_called()
    assert _snapshot(live.root) == before


def test_transfer_lock(live):
    lock = os.open(live.root, os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            provision.provision(live.host)
    finally:
        os.close(lock)
    live.setup.assert_not_called()


def test_recheck_live_identity_before_transfer(live):
    before = _snapshot(live.root)

    def change(host):
        host.account = pwd.getpwuid(os.getuid())
        live.service['State']['StartedAt'] = 'unexpected restart'

    live.setup.side_effect = change
    with pytest.raises(ValueError, match='changed'):
        provision.provision(live.host)
    assert _snapshot(live.root) == before


def test_restore_on_failed_final_check(live, monkeypatch):
    before = _snapshot(live.root)
    check = Mock(side_effect=['a', 'a', 'b'])
    monkeypatch.setattr(transfer, 'running_caddy', check)
    with pytest.raises(ValueError, match='after transfer'):
        provision.provision(live.host)
    assert _snapshot(live.root) == before


def _split_caddy(live, source):
    root = live.root
    (root / 'conf/Caddyfile').rename(root / 'conf/Caddyfile.full')
    (root / 'conf/Caddyfile.ps').write_text(':443\n', 'ascii')
    (root / 'compose.yaml').write_text(
        'services:\n  caddy:\n    volumes:\n'
        '      - ./conf/Caddyfile.${EDGE_PROFILE:-full}'
        ':/etc/caddy/Caddyfile:ro\n',
        'ascii',
    )
    _git(root, 'add', '-A')
    _git(root, 'commit', '-m', 'split configurations')
    live.service['Mounts'][0].update(
        Destination='/etc/caddy/Caddyfile', Source=str(root / source),
    )


@pytest.mark.parametrize('source', [
    'conf/Caddyfile', 'conf/Caddyfile.full', 'conf/Caddyfile.ps',
])
def test_split_checkout_and_existing_bind(live, source):
    _split_caddy(live, source)
    before = _snapshot(live.root)
    service = json.dumps(live.service)
    provision.provision(live.host)
    live.setup.assert_called_once()
    assert service == json.dumps(live.service)
    assert not (live.root / 'conf/Caddyfile').exists()
    assert {p: s[-1] for p, s in _snapshot(live.root).items()} == {
        p: s[-1] for p, s in before.items()
    }


@pytest.mark.parametrize('problem', [
    'foreign', 'writable', 'multiple', 'untracked', 'missing', 'dirty',
])
def test_reject_unsafe_split_transfer(live, problem):
    _split_caddy(live, 'conf/Caddyfile')
    mounts = live.service['Mounts']
    if problem == 'foreign':
        mounts[0]['Source'] = '/other/conf/Caddyfile'
    elif problem == 'writable':
        mounts[0]['RW'] = True
    elif problem == 'multiple':
        mounts.append(dict(mounts[0]))
    elif problem == 'untracked':
        _git(live.root, 'rm', '--cached', 'conf/Caddyfile.ps')
    elif problem == 'missing':
        (live.root / 'conf/Caddyfile.ps').unlink()
    else:
        (live.root / 'conf/Caddyfile.full').write_text('edited', 'ascii')
    before = _snapshot(live.root)
    with pytest.raises(ValueError):
        provision.provision(live.host)
    live.setup.assert_not_called()
    assert _snapshot(live.root) == before


def test_changed_caddy_source_aborts_transfer(live):
    _split_caddy(live, 'conf/Caddyfile')

    def change(host):
        host.account = pwd.getpwuid(os.getuid())
        mount = live.service['Mounts'][0]
        mount['Source'] = str(live.root / 'conf/Caddyfile.ps')

    before = _snapshot(live.root)
    live.setup.side_effect = change
    with pytest.raises(ValueError, match='Live proxy'):
        provision.provision(live.host)
    assert _snapshot(live.root) == before


@pytest.mark.parametrize('url', [
    'git@github.com:team/reverse-proxy.git',
    'ssh://git@bitbucket.org/team/reverse-proxy.git',
    'https://github.com/team/reverse-proxy',
])
def test_preserve_secondary_remote(live, url):
    _split_caddy(live, 'conf/Caddyfile')
    root = live.root
    _git(root, 'remote', 'rename', 'origin', 'old-origin')
    _git(root, 'remote', 'set-url', 'old-origin', url)
    _git(root, 'config', 'branch.master.remote', 'old-origin')
    _git(root, 'config', 'branch.master.merge', 'refs/heads/master')
    _git(root, 'remote', 'add', 'origin',
         'git@bitbucket.org:davo/reverse-proxy.git')
    _git(root, 'config', 'user.email', 'local@example.org')
    config = root / '.git/config'
    before = config.read_bytes()
    provision.provision(live.host)
    live.setup.assert_called_once()
    assert config.read_bytes() == before
    assert _git(root, 'remote', 'get-url', 'old-origin') == url


def test_installer_remote_survives_transfer(live):
    _split_caddy(live, 'conf/Caddyfile')
    root = live.root
    installer = 'https://x-token-auth@bitbucket.org/davo/reverse-proxy.git'
    _git(root, 'remote', 'add', '-t', 'master', 'token', installer)
    _git(root, 'config', 'branch.master.remote', 'token')
    _git(root, 'config', 'branch.master.merge', 'refs/heads/master')
    config = root / '.git/config'
    before = config.read_bytes()
    provision.provision(live.host)
    live.setup.assert_called_once()
    assert config.read_bytes() == before
    assert _git(root, 'remote', 'get-url', 'token') == installer


@pytest.mark.parametrize('url', [
    'https://x-token-auth:sensitive@bitbucket.org/davo/reverse-proxy.git',
    'https://x-token-auth@bitbucket.org/davo/reverse-proxy.git?sensitive',
    'https://x-token-auth@bitbucket.org/other/reverse-proxy.git',
    'https://x-token-auth@github.com/davo/reverse-proxy.git',
])
def test_reject_modified_installer_url(live, url):
    _git(live.root, 'remote', 'add', 'token', url)
    before = _snapshot(live.root)
    with pytest.raises(ValueError) as error:
        provision.provision(live.host)
    assert 'sensitive' not in str(error.value)
    assert url not in str(error.value)
    live.setup.assert_not_called()
    assert _snapshot(live.root) == before


@pytest.mark.parametrize('problem', [
    'missing-origin', 'wrong-origin', 'duplicate-origin', 'duplicate-url',
    'credentials', 'pushurl', 'fetch', 'local-file', 'custom-helper',
])
def test_refuse_unsafe_remote_before_transfer(live, problem):
    root = live.root
    expected = 'git@bitbucket.org:davo/reverse-proxy.git'
    _git(root, 'remote', 'add', 'backup', expected)
    if problem == 'missing-origin':
        _git(root, 'remote', 'remove', 'origin')
    elif problem == 'wrong-origin':
        _git(root, 'remote', 'set-url', 'origin', expected + '-other')
    elif problem == 'duplicate-origin':
        _git(root, 'config', '--add', 'remote.origin.url', expected)
    elif problem == 'duplicate-url':
        _git(root, 'config', '--add', 'remote.backup.url', expected)
    elif problem == 'pushurl':
        _git(root, 'config', 'remote.backup.pushurl', 'sensitive')
    elif problem == 'fetch':
        _git(root, 'config', 'remote.backup.fetch',
             '+refs/heads/*:refs/remotes/origin/*')
    else:
        url = {
            'credentials': 'https://sensitive@github.com/team/repo.git',
            'local-file': 'file:///sensitive',
            'custom-helper': 'custom::sensitive',
        }[problem]
        _git(root, 'remote', 'set-url', 'backup', url)
    before = _snapshot(root)
    with pytest.raises(ValueError) as error:
        provision.provision(live.host)
    assert 'sensitive' not in str(error.value)
    live.setup.assert_not_called()
    assert _snapshot(root) == before


def test_dedicated_ssh_endpoint_survives_transfer(live):
    root = live.root
    _git(root, 'remote', 'set-url', 'origin',
         'git@ssh.bitbucket.org:davo/reverse-proxy.git')
    _git(root, 'remote', 'add', 'backup',
         'ssh://git@ssh.bitbucket.org/davo/reverse-proxy.git')
    config = root / '.git/config'
    before = config.read_bytes()
    provision.provision(live.host)
    live.setup.assert_called_once()
    assert config.read_bytes() == before
