"""CLI contract and remote safety checks without real server mutations."""

import base64
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pexpect
import pytest

from davo import cli, settings
from davo.services.host import provision, remote, report, transport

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


@pytest.mark.parametrize('action', ['check', 'prepare'])
def test_host_report_styles(monkeypatch, capsys, action):
    target = SimpleNamespace(address='example.org', name='web', port=22)
    checks = [
        ('Tools', 'OK', 'Git', ''),
        ('Tools', 'FAIL', 'Docker', 'Install Docker'),
        ('Tools', 'WARN', 'Python', ''),
        ('Tools', 'SKIP', 'Compose', ''),
    ]
    prepare = action == 'prepare'
    reports = [{'phase': 'Preflight' if prepare else '', 'checks': checks}]
    if prepare:
        reports.append({'phase': 'Final diagnostics', 'checks': checks[:1]})
    data = {'login': 'root', 'reports': reports, 'host_key': KEY}

    def render(tty):
        monkeypatch.setattr(sys.stdout, 'isatty', lambda: tty)
        assert report.display(target, PATH, data) == (0 if prepare else 1)
        return capsys.readouterr().out

    monkeypatch.delenv('NO_COLOR', raising=False)
    plain = render(False)
    assert '\033' not in plain
    styled = render(True)
    assert re.sub(r'\033\[\d+m', '', styled) == plain
    assert (
        '\033[1mTools\033[0m\n'
        '  \033[92m[OK]\033[0m    Git\n'
        '  \033[91m[FAIL]\033[0m  Docker\n'
        '  \033[93m[WARN]\033[0m  Python\n'
        '  \033[96m[SKIP]\033[0m  Compose\n\n'
        '\033[1mSummary:\033[0m '
        '\033[92m1\033[0m passed, \033[91m1\033[0m failed, '
        '\033[93m1\033[0m warnings, \033[96m1\033[0m skipped\n'
        '\033[91mServer is not ready.\033[0m\n\n'
        '\033[1mRecommendations\033[0m\n  - Install Docker\n'
    ) in styled
    assert '\nDEPLOY_HOST=example.org\n' in styled
    assert f'\nexample.org {KEY}\n' in styled
    if prepare:
        assert '\033[1mPreflight\033[0m\n' in styled
        assert '\033[1mFinal diagnostics\033[0m\n' in styled
        assert '\033[92mServer is ready.\033[0m\n' in styled
    for value in ('', '1'):
        monkeypatch.setenv('NO_COLOR', value)
        assert render(True) == plain


def test_no_color_through_cli_exit(server, monkeypatch):
    (server / 'servers.yaml').rename(server / settings.PROJECT_CONFIG_NAME)
    ssh = server / 'ssh'
    ssh.write_text(
        '#!/bin/sh\n'
        'cat >/dev/null\n'
        'echo \'{"login":"root","reports":[{"phase":"","checks":'
        '[["System","OK","Ubuntu",""]]}]}\'\n',
        encoding='utf-8',
    )
    ssh.chmod(0o755)
    monkeypatch.setenv('HOME', str(server))
    monkeypatch.setenv('PATH', f'{server}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('NO_COLOR', '1')
    with pexpect.spawn(
        sys.executable,
        ['-m', 'davo.cli', 'ops', 'host', 'check', 'app'],
        encoding='utf-8',
    ) as child:
        output = child.read()
    assert child.exitstatus == 0, output
    assert 'Server is ready.' in output
    assert '\033' not in output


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
    [('FAIL', 0, 1), ('SKIP', 0, 1), ('OK', 255, 2), ('OK', 127, 2)],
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


@pytest.mark.usefixtures('server')
@pytest.mark.parametrize('action', ['check', 'prepare'])
def test_old_python_stops_before_parsing(monkeypatch, capsys, action):
    run = subprocess.run

    def simulate(command, **kwargs):
        if command[0] != 'ssh':
            return run(command, check=kwargs.pop('check'), **kwargs)
        args = shlex.split(command[-1])
        bootstrap = args[args.index('-c') + 1]
        code = 'import sys\nsys.version_info = (3, 5, 10)\n'
        return run(
            [sys.executable, '-ESs', '-c', code + bootstrap, 'ubuntu', '2222'],
            input='invalid syntax!', text=True, capture_output=True,
            check=True,
        )

    monkeypatch.setattr(subprocess, 'run', simulate)
    flags = ['--force'] if action == 'prepare' else []
    with pytest.raises(SystemExit) as exc:
        _run(action, 'web', '--public-key', 'ci.pub', *flags)
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert 'System\n  [FAIL]  Python 3.5.10 (requires >= 3.6)' in output.out
    assert 'Summary: 0 passed, 1 failed, 0 warnings, 0 skipped' in output.out
    assert 'Server is not ready.' in output.out
    assert not output.err


@pytest.mark.parametrize('minor', [6, 8, 9, 10])
def test_python_readiness(monkeypatch, capsys, minor):
    monkeypatch.setattr(remote.sys, 'version_info', (3, minor, 10))
    host = remote.Host(PATH, None)
    host.group = 'System'
    host.python_version()
    host.guard(False)
    target = SimpleNamespace(address='example.org', name='web', port=22)
    data = {'login': 'root', 'reports': [{'phase': '', 'checks': host.checks}]}
    assert report.display(target, PATH, data) == 0
    out = capsys.readouterr().out
    if minor < 9:
        assert f'[WARN]  Python 3.{minor}.10 (recommended >= 3.9)' in out
        assert 'Summary: 0 passed, 0 failed, 1 warnings, 0 skipped' in out
        assert 'Upgrade system Python' in out
    else:
        assert f'[OK]    Python 3.{minor}.10' in out
        assert 'Summary: 1 passed, 0 failed, 0 warnings, 0 skipped' in out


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


@pytest.mark.parametrize('uid', [0, 1001])
def test_old_ubuntu_still_checks_tools(monkeypatch, uid):
    monkeypatch.setattr(remote.platform, 'freedesktop_os_release', None)
    monkeypatch.setattr(remote.sys, 'version_info', (3, 8, 10))
    release = (
        '# Ubuntu\nID=ubuntu\nVERSION_ID="20.04"\nVERSION_CODENAME=focal\n'
        'PRETTY_NAME="Ubuntu 20.04 LTS"\n'
    )
    monkeypatch.setattr(Path, 'read_text', Mock(return_value=release))
    monkeypatch.setattr(os, 'geteuid', lambda: uid)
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
    result = subprocess.CompletedProcess([], 0, 'uv 1.0', '')
    runner = Mock(return_value=result)
    monkeypatch.setattr(remote, 'run', runner)
    host = remote.Host(PATH, None)
    checks = host.inspect('')['checks']
    assert checks[0][:3] == ('System', 'FAIL', 'Ubuntu 20.04 LTS')
    assert checks[1][:2] == ('System', 'WARN')
    assert checks[3][1] == ('OK' if uid == 0 else 'FAIL')
    assert host.codename == 'focal'
    assert any(group == 'Service directory' for group, *_ in checks)
    if uid:
        assert any(s == 'SKIP' and 'sudo' in msg for _, s, msg, _ in checks)
        with pytest.raises(RuntimeError, match='Administrative access'):
            host.guard(True)
    assert any(s == 'OK' and 'uv' in msg for _, s, msg, _ in checks)
    assert any('Buildx' in msg for _, _, msg, _ in checks)
    with pytest.raises(RuntimeError, match='Ubuntu 20.04'):
        host.guard(True)


@pytest.mark.parametrize('minor', [6, 8, 9])
def test_deployer_credentials(monkeypatch, minor):
    monkeypatch.setattr(remote.sys, 'version_info', (3, minor, 0))
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    monkeypatch.setattr(os, 'getgrouplist', lambda *_: [1002, 1003])
    account = SimpleNamespace(
        pw_uid=1001, pw_gid=1002, pw_dir='/home/deployer',
    )
    runner = Mock(side_effect=FileNotFoundError('missing command'))
    monkeypatch.setattr(subprocess, 'run', runner)
    with pytest.raises(RuntimeError, match='missing command'):
        remote.run('uv', '--version', account=account, required=True)
    runner.assert_called_once()
    command, = runner.call_args.args
    options = runner.call_args.kwargs
    assert options['cwd'] == options['env']['HOME'] == account.pw_dir
    if minor < 9:
        assert command == (
            '/usr/bin/setpriv', '--reuid=1001', '--regid=1002',
            '--groups=1002,1003', '--', 'uv', '--version',
        )
        assert not {'user', 'group', 'extra_groups'} & options.keys()
    else:
        assert command == ('uv', '--version')
        assert options['user'] == 1001 and options['group'] == 1002
        assert options['extra_groups'] == [1002, 1003]


@pytest.mark.parametrize(
    ('status', 'endpoint', 'action'),
    [
        (1, '', 'create'), (0, 'wrong', 'update'),
        (0, 'unix:///run/user/1001/docker.sock\n', None),
    ],
)
def test_retry_keeps_uv_and_existing_rootless_service(
    tmp_path, status, endpoint, action,
):
    unit = tmp_path / '.config/systemd/user/docker.service'
    unit.parent.mkdir(parents=True)
    unit.write_text('custom', encoding='utf-8')
    host = Mock(uid=1001, has_uv=True)
    host.account.pw_dir = str(tmp_path)
    host.run.return_value.stdout = 'iptables (nf_tables)'
    host.user.side_effect = [
        subprocess.CompletedProcess([], code, endpoint)
        for code in (0, 0, status, 0, 0, 0)
    ]
    provision.install_uv(host)
    host.user.assert_not_called()
    provision.setup_rootless(host)
    commands = [c.args for c in host.user.call_args_list]
    changes = [
        cmd for cmd in commands if 'create' in cmd or 'update' in cmd
    ]
    expected = (
        'docker', 'context', action, 'rootless', '--docker',
        'host=unix:///run/user/1001/docker.sock',
    )
    assert changes == ([expected] if action else [])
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
