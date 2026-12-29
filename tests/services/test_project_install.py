"""Prepared project installation across the SSH and Git boundaries."""

import ast
import fcntl
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from davo import cli, settings
from davo.services.host import installer, selection

URL = 'git@ssh.bitbucket.org:davo/reverse-proxy.git'
TARGET = {'profile': 'proxy', 'environment': 'staging', 'repository': URL,
          'name': 'reverse-proxy', 'path': '/opt/reverse-proxy'}
SHA = 'a' * 40


def command(*options):
    args = cli.init_parser().parse_args([
        'ops', 'project', 'install', 'edge', 'reverse-proxy', *options,
    ])
    args.func(args)


@pytest.fixture(name='config')
def config_fixture(tmp_path, monkeypatch):
    example = Path(__file__).parents[2] / 'davo-tools.example.yaml'
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, 'CONFIG_PATH_DAVO_TOOLS', str(example))
    return tmp_path / settings.PROJECT_CONFIG_NAME


@pytest.mark.usefixtures('config')
def test_transport(monkeypatch, capsys):
    monkeypatch.setenv('BITBUCKET_TOKEN', 'local-secret')
    data = {
        'login': 'root', 'installation': TARGET,
        'summary': 'Dry run complete. No changes made.',
        'reports': [{'phase': '', 'checks': [
            ['Installation', 'OK', 'Trusted master: ' + SHA, ''],
        ]}],
    }
    runner = Mock(return_value=subprocess.CompletedProcess(
        [], 0, json.dumps(data),
    ))
    monkeypatch.setattr(subprocess, 'run', runner)
    command('--environment', 'staging', '-p', 'proxy', '--dry-run')
    runner.assert_called_once()
    args, kwargs = runner.call_args
    assert args[0][0] == 'ssh' and 'StrictHostKeyChecking=yes' in args[0]
    tree = ast.parse(kwargs['input'], feature_version=(3, 6))
    target, dry, worker, pin = map(ast.literal_eval, tree.body[-1].value.args)
    assert target == TARGET and dry and pin
    assert 'from .' not in kwargs['input']
    ast.parse(worker, feature_version=(3, 6))
    output = capsys.readouterr().out
    assert SHA in output and 'Dry run complete.' in output
    assert 'local-secret' not in str(runner.call_args) + output


@pytest.mark.parametrize('options', [
    ('--environment', 'production'), ('--force',), ('-p', 'deployer'),
    ('--branch', 'test'), (),
])
def test_refuse_before_ssh(config, monkeypatch, options):
    if not options:
        config.write_text(
            'ops:\n  projects:\n    reverse-proxy:\n'
            '      repository: git@ssh.bitbucket.org:bad/reverse-proxy.git\n',
            encoding='ascii',
        )
    runner = Mock()
    monkeypatch.setattr(subprocess, 'run', runner)
    with pytest.raises(SystemExit) as error:
        command(*options)
    assert error.value.code == 2
    runner.assert_not_called()
    for field, value in (('name', 'ws2'), ('path', '/srv/alternate')):
        with pytest.raises(ValueError):
            selection.authorize_install(dict(TARGET, **{field: value}))


@pytest.mark.usefixtures('config')
@pytest.mark.parametrize('marker,code', [('', 2), ('INSTALL_STARTED\n', 1)])
def test_interruption(marker, code, monkeypatch, capsys):
    runner = Mock(return_value=subprocess.CompletedProcess([], 255, marker))
    monkeypatch.setattr(subprocess, 'run', runner)
    with pytest.raises(SystemExit) as error:
        command()
    assert error.value.code == code
    assert ('outcome unknown' in capsys.readouterr().out) == bool(marker)


def git(path, *args):
    return subprocess.check_output([
        'git', '-c', 'user.email=test@example.org', '-c', 'user.name=Test',
        '-c', 'commit.gpgsign=false', *args,
    ], cwd=path, text=True).strip()


def test_snapshot_uses_pinned_objects_without_filters(tmp_path, monkeypatch):
    repo = tmp_path / 'origin'
    repo.mkdir()
    git(repo, 'init', '-qb', 'master')
    file = repo / 'install.sh'
    file.write_text('first', encoding='ascii')
    file.chmod(0o755)
    git(repo, 'add', '.')
    git(repo, 'commit', '-qm', 'first')
    first = git(repo, 'rev-parse', 'HEAD')
    private = tmp_path / 'admin'
    private.mkdir()
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(repo / '.git/config'))
    monkeypatch.setenv('GIT_SSH_COMMAND', 'false')
    monkeypatch.setenv('BITBUCKET_TOKEN', 'secret')
    original = installer.snapshot_git

    def local(path, env, *args):
        assert env['GIT_CONFIG_GLOBAL'] == '/dev/null'
        assert env['GIT_CONFIG_NOSYSTEM'] == '1'
        assert 'secret' not in str(env) and 'setpriv' in env['GIT_SSH_COMMAND']
        assert '-F /dev/null' in env['GIT_SSH_COMMAND']
        if args[0] != 'fetch':
            return original(path, env, *args)
        assert args[-2:] == (URL, 'refs/heads/master')
        assert env['GIT_ALLOW_PROTOCOL'] == 'ssh'
        result = original(path, dict(env, GIT_ALLOW_PROTOCOL='file'),
                          *args[:-2], repo.as_uri(), args[-1])
        file.write_text('second', encoding='ascii')
        git(repo, 'commit', '-qam', 'advance')
        return result

    monkeypatch.setattr(installer, 'snapshot_git', local)
    tree, selected = installer.snapshot(private, URL, 'host-key')
    assert selected == first and first != git(repo, 'rev-parse', 'HEAD')
    assert (tree / 'install.sh').read_text('ascii') == 'first'
    assert tree.stat().st_mode & 0o777 == 0o700
    assert not (tree / '.git').exists()


@pytest.mark.parametrize('entry', [
    b'120000 blob abc\tinstall.sh', b'160000 commit abc\tmod',
    b'100755 blob OBJ\t../escape', b'100644 blob OBJ\tinstall.sh',
    b'100755 blob OBJ\t/absolute', b'100755 blob OBJ\t.git/hooks/hook',
])
def test_reject_unsafe_tree(tmp_path, monkeypatch, entry):
    output = entry.replace(b'OBJ', SHA.encode()) + b'\x00'
    monkeypatch.setattr(installer, 'snapshot_git',
                        Mock(side_effect=[output, b'non-executable']))
    with pytest.raises(installer.InstallError):
        installer.materialize(None, {}, SHA, tmp_path / 'tree')


def test_lock_contention(tmp_path):
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(installer.InstallError, match='busy'):
            installer.inspection_lock(tmp_path)
    finally:
        os.close(fd)


@pytest.fixture(name='phases')
def phases_fixture(monkeypatch):
    report = {'reports': [{'checks': [
        ('Preparation', 'OK', 'prepared', ''),
        ('Application', 'FAIL', 'pending', ''),
    ]}]}
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    mocks = {}
    for name, value in [
        ('installation_state', None), ('project_report', report),
        ('inspection_lock', None), ('proxy_volumes', {'data': 1, 'config': 2}),
        ('check_empty', None), ('verify_project', None),
        ('snapshot', (Path('/private/source'), SHA)),
        ('invoke_installer', None),
    ]:
        mocks[name] = Mock(return_value=value)
        monkeypatch.setattr(installer, name, mocks[name])
    return mocks


@pytest.mark.parametrize('current,dry', [(SHA, False), (None, True),
                                         (None, False)])
def test_phases(phases, current, dry):
    phases['installation_state'].return_value = current
    checks = []
    result = installer.install(TARGET, dry, '', 'key', checks)
    if current:
        phases['snapshot'].assert_not_called()
        assert 'Already installed' in result
    if current or dry:
        phases['invoke_installer'].assert_not_called()
    else:
        routes = [c for c in checks if c[2].startswith('HTTPS routes')]
        assert routes == [('Verification', 'OK', 'HTTPS routes verified', '')]
        phases['invoke_installer'].assert_called_once_with(
            Path('/private/source'), SHA, 'staging',
        )
    assert phases['verify_project'].called == (not dry)


def test_failed_verification_omits_route_success(phases):
    phases['verify_project'].side_effect = installer.InstallError('failed')
    checks = []
    with pytest.raises(installer.InstallError, match='failed'):
        installer.install(TARGET, False, '', 'key', checks)
    phases['verify_project'].assert_called_once_with(TARGET, '', SHA)
    assert not any(c[2].startswith('HTTPS routes') for c in checks)


def test_execution_context(monkeypatch, tmp_path):
    runner = Mock(return_value=subprocess.CompletedProcess(
        [], 1, b'', b'operator-secret',
    ))
    monkeypatch.setattr(subprocess, 'run', runner)
    monkeypatch.setattr(installer, 'installation_state', lambda: None)
    monkeypatch.setenv('BITBUCKET_TOKEN', 'operator-secret')
    with pytest.raises(installer.InstallError) as failure:
        installer.invoke_installer(tmp_path, SHA, 'staging')
    args, kwargs = runner.call_args
    assert args[0] == ['./install.sh', '--revision', SHA,
                       '--environment', 'staging']
    assert kwargs['cwd'] == str(tmp_path)
    assert kwargs['stdin'] == subprocess.DEVNULL
    assert 'operator-secret' not in str(failure.value) + str(kwargs)


@pytest.mark.parametrize('bad', ['missing', 'foreign', 'options'])
def test_retained_volumes(monkeypatch, bad):
    def docker(*args):
        if args[1] == 'ls':
            if bad == 'missing':
                return 'reverse-proxy_caddy_config'
            return 'reverse-proxy_caddy_config\nreverse-proxy_caddy_data'
        role = args[2].removeprefix('reverse-proxy_')
        return json.dumps([{
            'Driver': 'local', 'CreatedAt': 'original',
            'Options': {'device': '/path'} if bad == 'options' else None,
            'Labels': {
                'com.docker.compose.project': 'reverse-proxy',
                'com.docker.compose.volume': 'other' if bad == 'foreign'
                else role,
            },
        }])

    monkeypatch.setattr(installer, 'docker_probe', docker)
    with pytest.raises(installer.InstallError, match='volume'):
        installer.proxy_volumes()


@pytest.mark.parametrize('status', ['routes-failed', 'ci', 'ci-failed'])
def test_no_automatic_recovery(tmp_path, monkeypatch, status):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(installer, 'STATE', tmp_path)
    monkeypatch.setattr(installer, 'protected', lambda _: True)
    (tmp_path / 'current.json').write_text(
        json.dumps({'stage': status}), 'ascii',
    )
    with pytest.raises(installer.InstallError, match='recover') as exc:
        installer.installation_state()
    assert ('CI pending' in str(exc.value)) == status.startswith('ci')
