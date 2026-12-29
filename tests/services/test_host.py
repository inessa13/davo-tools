"""CLI contract and remote safety checks without real server mutations."""

import base64
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from davo import cli, settings
from davo.services.host import provision, remote, transport

KEY = (
    'ssh-ed25519 '
    'AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
)
PATH = '/opt/www'


def _run(*args):
    namespace = cli.init_parser().parse_args(['ops', 'host', *args])
    namespace.func(namespace)


@pytest.fixture(name='server')
def _server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / 'servers.yaml'
    monkeypatch.setattr(settings, 'CONFIG_PATH_DAVO_TOOLS', str(config))
    config.write_text(
        'ops:\n  map:\n'
        '    app: {address: example.org, user: ubuntu, aliases: [web], '
        'port: 2222, key: ./admin}\n'
        '    old: {address: old.org, active: false}\n'
        '    local: {address: 2001:db8::1}\n',
        encoding='utf-8',
    )
    (tmp_path / 'ci.pub').write_text(KEY + ' private-comment\n', 'utf-8')
    return tmp_path


def _ssh(monkeypatch, statuses, code=0):
    calls = []
    run = subprocess.run
    checks = [['Tools', s, 'probe', 'fix tool'] for s in statuses]
    payload = {
        'reports': [{'phase': '', 'checks': checks}],
        'login': 'ubuntu', 'host_key': KEY, 'uid': 1001,
    }

    def capture(command, **kwargs):
        if command[0] == 'ssh-keygen':
            kwargs.pop('check')
            return run(command, **kwargs, check=False)
        calls.append((command, kwargs['input']))
        return subprocess.CompletedProcess(command, code, json.dumps(payload))

    monkeypatch.setattr(subprocess, 'run', capture)
    return calls


@pytest.mark.parametrize(
    ('alias', 'address'),
    [('local', '2001:db8::1'), ('web', '[example.org]:2222')],
)
def test_host_cli(server, monkeypatch, capsys, alias, address):
    calls = _ssh(monkeypatch, ['OK', 'WARN'])
    _run('check', alias)
    assert len(calls) == 1
    command, program = calls[0]
    assert command[:2] == ['ssh', '-T']
    assert 'StrictHostKeyChecking=yes' in command
    assert 'BatchMode=yes' in command
    assert command[-3] == '--'
    if alias == 'web':
        assert command[-9:-2] == [
            '-l', 'ubuntu', '-p', '2222', '-i', str(server / 'admin'),
            '--',
        ]
        assert command[-2] == 'example.org'
    else:
        assert command[-2] == address
        assert not {'-i', '-l', '-p'}.intersection(command)
    assert "main('/opt/www', None, False, None)" in program
    assert 'useradd' not in program
    compile(program, 'check', 'exec')
    out = capsys.readouterr().out
    line = f'{address} {KEY}\n'
    assert line in out
    assert base64.b64encode(line.encode()).decode() in out
    assert '/run/user/1001/docker.sock' in out
    assert '[WARN]' in out and 'Server is ready' in out


@pytest.mark.usefixtures('server')
def test_prepare_payload(monkeypatch):
    calls = _ssh(monkeypatch, ['OK'])
    _run(
        'prepare', 'app', '--public-key', 'ci.pub', '--force',
        '--path', '/opt/harn/harn',
    )
    assert len(calls) == 1
    command, program = calls[0]
    compile(program, 'prepare', 'exec')
    assert f"main('/opt/harn/harn', '{KEY}', True, provision)" in program
    assert 'private-comment' not in program
    assert KEY not in ' '.join(command)


@pytest.mark.usefixtures('server')
@pytest.mark.parametrize(
    'args',
    [
        ['check'], ['check', 'web', '--force'], ['check', 'old'],
        ['check', 'unknown'], ['prepare', 'app'],
        ['check', 'app', '--path', '/opt/../etc'],
        ['check', 'app', '--path', '/opt/$(touch bad)'],
        ['check', 'app', '--public-key', 'missing'],
    ],
)
def test_invalid_arguments_do_not_connect(monkeypatch, args):
    calls = _ssh(monkeypatch, [])
    with pytest.raises(SystemExit) as exc:
        _run(*args)
    assert exc.value.code == 2
    assert not calls


@pytest.mark.parametrize(
    'text',
    ['ssh-ed25519 broken', f'{KEY}\n{KEY}', '-----BEGIN PRIVATE KEY-----'],
)
def test_invalid_public_key(server, text):
    key = server / 'bad'
    key.write_text(text, encoding='utf-8')
    with pytest.raises(ValueError):
        transport.public_key(key)


@pytest.mark.usefixtures('server')
@pytest.mark.parametrize(
    ('status', 'ssh_exit', 'exit_code'),
    [('FAIL', 0, 1), ('SKIP', 0, 1), ('OK', 255, 2)],
)
def test_exit_codes(monkeypatch, capsys, status, ssh_exit, exit_code):
    _ssh(monkeypatch, [status, 'OK'], ssh_exit)
    with pytest.raises(SystemExit) as exc:
        _run('check', 'app')
    assert exc.value.code == exit_code
    out = capsys.readouterr()
    if ssh_exit:
        assert 'SSH' in out.err
    else:
        assert 'Server is not ready' in out.out
        assert 'fix tool' in out.out and '[OK]' in out.out


@pytest.mark.parametrize(
    ('options', 'restricted'),
    [
        ('restrict', True), ('restrict,pty', False),
        ('restrict,port-forwarding', False),
        ('restrict,X11-forwarding', False),
        ('restrict,agent-forwarding', False), ('', False),
        ('command="echo a,restrict,b"', False),
        ('from="*.example.org",restrict', True),
    ],
)
def test_restrictions(options, restricted):
    assert remote.restricted(f'{options} {KEY} comment') is restricted


def test_keys_preserve_comments_and_do_not_duplicate(tmp_path, monkeypatch):
    keys = tmp_path / 'authorized_keys'
    monkeypatch.setattr(remote, 'KEYS', keys)
    original = f'# old key\nrestrict {KEY} old comment'
    keys.write_text(original, encoding='utf-8')
    host = remote.Host(PATH, KEY)
    host.keys()
    assert host.installed and not host.blockers
    assert keys.read_text(encoding='utf-8') == original
    keys.write_text(original + f'\n{KEY} second entry\n', encoding='utf-8')
    host.keys()
    with pytest.raises(RuntimeError, match='restrictions'):
        host.guard(True)


@pytest.mark.parametrize('path', ['/', '/etc/ssh', '/opt', '/opt/../root'])
def test_unsafe_path(path):
    with pytest.raises(ValueError):
        remote.safe_directory(Path(path))


def test_symlink_and_hardlink_in_home(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, 'HOME', tmp_path)
    monkeypatch.setattr(remote, 'KEYS', tmp_path / '.ssh/authorized_keys')
    parent = tmp_path.parent
    original = Path.lstat

    def fake(path):
        if path == parent:
            return SimpleNamespace(st_uid=0, st_mode=0o40755)
        return original(path)

    monkeypatch.setattr(Path, 'lstat', fake)
    (tmp_path / '.ssh').mkdir()
    key = tmp_path / '.ssh/authorized_keys'
    data = tmp_path / 'private'
    data.write_text('unchanged', encoding='utf-8')
    key.symlink_to(data)
    with pytest.raises(ValueError, match='authorized_keys'):
        remote.safe_home(os.getuid())
    key.unlink()
    key.hardlink_to(data)
    with pytest.raises(ValueError, match='authorized_keys'):
        remote.safe_home(os.getuid())


def test_foreign_directory_and_force(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, 'safe_directory', lambda _: None)
    host = remote.Host(tmp_path, KEY)
    host.directory()
    with pytest.raises(RuntimeError, match='--force'):
        host.guard(False)
    host.guard(True)
    contents = tmp_path / '.data'
    contents.touch()
    host.directory()
    with pytest.raises(RuntimeError, match='Foreign directory'):
        host.guard(True)
    assert contents.exists()


def test_system_docker_blocks_force(monkeypatch):
    monkeypatch.setattr(remote, 'system_docker_inactive', lambda: False)
    monkeypatch.setattr(remote, 'ranges', lambda *_: [])
    host = remote.Host(PATH, KEY)
    host.docker()
    with pytest.raises(RuntimeError, match='System Docker'):
        host.guard(True)


def test_non_admin_can_still_check_tools(monkeypatch):
    monkeypatch.setattr(os, 'geteuid', lambda: 1001)
    account = SimpleNamespace(
        pw_uid=1001, pw_gid=1001, pw_dir=str(remote.HOME),
        pw_shell='/bin/bash',
    )
    monkeypatch.setattr(remote.pwd, 'getpwnam', lambda _: account)
    monkeypatch.setattr(os, 'getgrouplist', lambda *_: [1001])
    monkeypatch.setattr(remote.grp, 'getgrall', lambda: [])
    group = SimpleNamespace(gr_name='deployer')
    monkeypatch.setattr(remote.grp, 'getgrgid', lambda _: group)
    monkeypatch.setattr(remote, 'safe_home', lambda _: None)
    monkeypatch.setattr(remote, 'system_docker_inactive', lambda: True)
    monkeypatch.setattr(remote, 'ranges', lambda *_: [])
    monkeypatch.setattr(remote.Host, 'keys', lambda _: None)
    runner = Mock(return_value=subprocess.CompletedProcess([], 0, 'uv 1.0'))
    monkeypatch.setattr(remote, 'run', runner)
    host = remote.Host(PATH, None)
    checks = host.inspect('')['checks']
    assert any(s == 'SKIP' and 'sudo' in msg for _, s, msg, _ in checks)
    assert any(s == 'OK' and 'uv' in msg for _, s, msg, _ in checks)
    assert any('Buildx' in msg for _, _, msg, _ in checks)
    with pytest.raises(RuntimeError, match='Administrative access'):
        host.guard(True)


def test_retry_keeps_uv_and_existing_rootless_service(tmp_path):
    unit = tmp_path / '.config/systemd/user/docker.service'
    unit.parent.mkdir(parents=True)
    unit.write_text('custom', encoding='utf-8')
    host = Mock(uid=1001, has_uv=True)
    host.account.pw_dir = str(tmp_path)
    host.run.return_value.stdout = 'iptables (nf_tables)'
    host.user.side_effect = [
        subprocess.CompletedProcess([], status, '')
        for status in (0, 0, 1, 0, 0, 0)
    ]
    provision.install_uv(host)
    host.user.assert_not_called()
    provision.setup_rootless(host)
    commands = [c.args for c in host.user.call_args_list]
    assert any('create' in command for command in commands)
    assert not any('install' in command for command in commands)
    assert unit.read_text(encoding='utf-8') == 'custom'


def test_subids_avoid_existing_allocations():
    host = Mock(uid=1001)
    host.ranges.side_effect = [
        [(False, 100000, 65536), (True, 165536, 100)],
        [(True, 200000, 65536)],
    ]
    provision.ensure_subids(host)
    host.run.assert_called_once_with(
        'usermod', '--add-subuids', '165636-231171', 'deployer', required=True,
    )


@pytest.mark.parametrize(
    ('status', 'output', 'safe'),
    [
        (0, 'User deployer is not allowed to run sudo on host.', True),
        (1, 'User deployer is not allowed to run sudo on host.', True),
        (0, 'User deployer may run commands:\n    (ALL) ALL', False),
        (1, 'sudo: error in sudoers', False),
        (1, '', False),
    ],
)
def test_sudo_requires_explicit_denial(status, output, safe):
    result = subprocess.CompletedProcess([], status, output, '')
    assert remote.sudo_denied(result) is safe


def test_partial_setup_rechecks_before_mutating(monkeypatch, capsys):
    monkeypatch.setattr(remote.sys, 'argv', ['-', 'ubuntu'])
    monkeypatch.setattr(remote, 'fingerprint', lambda _: None)
    setup = Mock()

    def inspect(host, phase):
        host.existing.append('deployer')
        host.check(False, 'Docker context: rootless')
        return {'phase': phase, 'checks': host.checks}

    monkeypatch.setattr(remote.Host, 'inspect', inspect)
    remote.main(PATH, KEY, False, setup)
    setup.assert_not_called()
    assert '--force' in json.loads(capsys.readouterr().out)['error']
    remote.main(PATH, KEY, True, setup)
    setup.assert_called_once()
    data = json.loads(capsys.readouterr().out)
    assert [r['phase'] for r in data['reports']] == [
        'Preflight', 'Final diagnostics',
    ]


def test_failure_identifies_stage_and_recovery(monkeypatch, capsys):
    monkeypatch.setattr(remote.sys, 'argv', ['-', 'root'])
    monkeypatch.setattr(remote, 'fingerprint', lambda _: None)
    monkeypatch.setattr(
        remote.Host, 'inspect', lambda *_: {'phase': '', 'checks': []},
    )

    def fail(host):
        host.progress('Docker packages')
        raise RuntimeError('repository unavailable')

    remote.main(PATH, KEY, False, fail)
    data = json.loads(capsys.readouterr().out)
    assert 'Docker packages: repository unavailable' in data['error']
    assert '--force' in data['error']


def test_service_symlink_in_parent(monkeypatch):
    def fake(path):
        if path == Path('/opt/app'):
            return SimpleNamespace(st_mode=0o120777, st_uid=0)
        return SimpleNamespace(st_mode=0o40755, st_uid=0)

    monkeypatch.setattr(Path, 'lstat', fake)
    with pytest.raises(ValueError, match='symlink'):
        remote.safe_directory(Path('/opt/app/site'))


def test_repository_symlink_refused_before_install(tmp_path, monkeypatch):
    link = tmp_path / 'docker.asc'
    link.symlink_to(tmp_path / 'other')
    monkeypatch.setattr(provision, 'DOCKER_KEY', link)
    host = Mock()
    with pytest.raises(ValueError, match='symlink'):
        provision.provision(host)
    host.run.assert_not_called()


def test_new_and_repeated_key_install(tmp_path, monkeypatch):
    monkeypatch.setattr(provision, 'DOCKER_KEY', tmp_path / 'key')
    source = tmp_path / 'docker.sources'
    monkeypatch.setattr(provision, 'DOCKER_SOURCE', source)
    monkeypatch.setattr(provision, 'setup_rootless', Mock())
    monkeypatch.setattr(provision, 'ensure_subids', Mock())
    host = Mock(
        path=tmp_path / 'service', uid=os.getuid(), has_uv=True,
        key=KEY, installed=False,
    )
    host.account.pw_dir = str(tmp_path)
    host.account.pw_shell = '/bin/bash'
    host.run.return_value = subprocess.CompletedProcess(
        [], 0, '-----BEGIN PGP PUBLIC KEY BLOCK-----',
    )
    directory = tmp_path / '.ssh'
    directory.mkdir()
    keys = directory / 'authorized_keys'
    keys.write_text('# keep this comment', encoding='utf-8')
    host.path.mkdir()
    data = host.path / 'example'
    data.touch()

    def user(*args, stdin='', required=False):
        return subprocess.run(
            args, input=stdin, text=True, check=required, cwd=tmp_path,
        )

    host.user.side_effect = user
    provision.provision(host)
    host.installed = True
    provision.provision(host)
    assert data.exists()
    assert keys.read_text(encoding='utf-8') == (
        f'# keep this comment\nrestrict {KEY}\n'
    )
    commands = [c.args for c in host.run.call_args_list]
    mask = commands.index(('systemctl', 'mask', 'docker.service',
                           'docker.socket'))
    assert mask < next(
        i for i, args in enumerate(commands) if 'docker-ce' in args
    )
    assert provision.DOCKER_URL in source.read_text(encoding='ascii')
