"""Isolated project acceptance with real Git worktrees and no network."""

import ast
import fcntl
import json
import os
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import davo.services.host.project as project_service
from davo import cli, settings
from davo.services.host import (
    applications,
    checkout,
    report,
    selection,
    transport,
)

EXAMPLE = Path(__file__).parents[2] / 'davo-tools.example.yaml'
URL = 'git@ssh.bitbucket.org:davo/ws2.git'
LEGACY = 'git@bitbucket.org:davo/ws2.git'


def _run(*args):
    namespace = cli.init_parser().parse_args(['ops', 'project', *args])
    namespace.func(namespace)


@pytest.fixture(name='config')
def _config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, 'CONFIG_PATH_DAVO_TOOLS', str(EXAMPLE))
    local = tmp_path / settings.PROJECT_CONFIG_NAME
    local.write_text(
        'ops:\n  projects:\n    reverse-proxy:\n      environments:\n'
        '        staging: {path: /srv/proxy}\n', 'utf-8',
    )
    return local


@pytest.mark.usefixtures('config')
@pytest.mark.parametrize('action', ['check', 'prepare'])
@pytest.mark.parametrize('alias,project,env', [
    ('edge', 'reverse-proxy', 'staging'), ('harn-staging', 'harn', 'staging'),
    ('personal', 'personal_site', 'staging'),
    ('ws-public', 'ws2', 'public-site'), ('ru1', 'ws2', 'ru1'),
])
def test_commands(alias, project, env, action, *, monkeypatch, capsys):
    checks = [
        ('Preparation', 'OK', 'Clean', ''),
        ('Application', 'WARN', 'Inputs', 'Review'),
    ]
    payload = {'login': 'root', 'project': True,
               'reports': [{'phase': env, 'checks': checks}]}
    runner = Mock(return_value=subprocess.CompletedProcess(
        [], 0, json.dumps(payload),
    ))
    monkeypatch.setattr(subprocess, 'run', runner)
    options = ['--environment', env] if project == 'ws2' else []
    _run(action, alias, project, *options)
    program = runner.call_args.kwargs['input']
    tree = ast.parse(program, feature_version=(3, 6))
    target, prepare, worker = map(ast.literal_eval, tree.body[-1].value.args)
    assert target['environment'] == env
    assert prepare == (action == 'prepare')
    assert 'from .' not in program and 'useradd' not in program
    ast.parse(worker, feature_version=(3, 6))
    if alias == 'edge':
        assert target['path'] == '/srv/proxy'
        assert target['repository'].endswith('davo/reverse-proxy.git')
    output = capsys.readouterr().out
    assert 'Preparation complete.' in output
    assert 'Application is ready.' in output


@pytest.mark.usefixtures('config')
@pytest.mark.parametrize('args', [
    ['ws-public', 'ws2'], ['ws-ru1', 'ws2', '--environment', 'ru2'],
    ['ws-old', 'harn', '-p', 'deployer'], ['edge', 'harn'],
    ['ws-test', 'harn'], ['ws-ru1', 'ws2', '--environment', 'other'],
])
def test_invalid_selection(args, monkeypatch):
    runner = Mock()
    monkeypatch.setattr(transport, 'execute', runner)
    with pytest.raises(SystemExit) as error:
        _run('prepare', *args)
    assert error.value.code == 2
    runner.assert_not_called()


def _git(path, *args):
    return subprocess.run(
        ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
         *args], cwd=path, text=True, capture_output=True, check=True,
    ).stdout.strip()


def _seed(path):
    path.mkdir()
    _git(path, 'init', '-b', 'master')
    _git(path, 'remote', 'add', 'origin', URL)
    (path / '.gitignore').write_text('deploy/env/*.env\nmedia/\n', 'ascii')
    (path / 'deploy/env').mkdir(parents=True)
    (path / 'deploy/compose').mkdir()
    for name in ('public', 'game'):
        (path / f'deploy/env/{name}.example').write_text(
            'PASSWORD=sample-only\nPORT=3000\nALLOWED_HOSTS=example.org\n',
            'ascii',
        )
        (path / f'deploy/compose/{name}.yml').write_text(
            'services:\n  web:\n    image: busybox\n', 'ascii',
        )
    _git(path, 'add', '.')
    _git(path, 'commit', '-m', 'example')


def _target(path):
    return {'name': 'ws2', 'path': str(path), 'repository': URL,
            'environment': 'public-site'}


def _snapshot(path):
    return {p: (p.read_bytes(), p.stat().st_mode)
            for p in path.rglob('*') if p.is_file()}


@pytest.fixture(name='repo')
def _repo(tmp_path, monkeypatch):
    path = tmp_path / 'ws2'
    _seed(path)
    monkeypatch.setattr(checkout, 'access', Mock())
    return path


@pytest.mark.parametrize('state', [
    'origin', 'dirty', 'staged', 'foreign', 'target', 'symlink', 'mode',
    'untracked', 'lock',
])
def test_refuse_unsafe_checkout(repo, state):
    lock = os.open(repo, os.O_RDONLY)
    try:
        if state == 'origin':
            _git(repo, 'remote', 'set-url', 'origin', URL + '-other')
        elif state in ('dirty', 'staged'):
            (repo / '.gitignore').write_text('changed', 'ascii')
            if state == 'staged':
                _git(repo, 'add', '.')
        elif state == 'target':
            _git(repo, 'config', 'deployment.target', 'davo/ws2:ru1')
        elif state == 'foreign':
            (repo / '.git').rename(repo / 'other')
        elif state == 'symlink':
            (repo / 'deploy/env/public.env').symlink_to(repo / '.gitignore')
        elif state == 'mode':
            repo.chmod(0o777)
        elif state == 'lock':
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            (repo / 'unexpected').touch()
        before = _snapshot(repo)
        result = checkout.Checkout(_target(repo), True).inspect()
        assert 'FAIL' in str(result)
        assert _snapshot(repo) == before
    finally:
        os.close(lock)


@pytest.mark.parametrize('detached', [True, False])
def test_resumable_checkout(repo, detached, monkeypatch, capsys):
    if detached:
        _git(repo, 'checkout', '--detach')
    revision = _git(repo, 'rev-parse', 'HEAD')
    before = _snapshot(repo)
    target = _target(repo)
    result = checkout.Checkout(target, False).inspect()
    assert 'SKIP' in str(result) and _snapshot(repo) == before
    result = checkout.Checkout(target, True).inspect()
    env = repo / 'deploy/env/public.env'
    assert env.read_text('ascii') == 'PASSWORD=\nPORT=3000\nALLOWED_HOSTS=\n'
    assert env.stat().st_mode & 0o777 == 0o600
    assert _git(repo, 'config', 'deployment.target') == 'davo/ws2:public-site'
    command = _git(repo, 'config', 'core.sshCommand')
    assert 'StrictHostKeyChecking=yes' in command
    env.write_text(
        'PASSWORD=private-value\nALLOWED_HOSTS=example.org\n', 'ascii',
    )
    (repo / 'media').mkdir()
    (repo / 'media/upload').write_bytes(b'populated')
    before = _snapshot(repo)
    result = checkout.Checkout(target, True).inspect()
    assert _snapshot(repo) == before
    assert 'private-value' not in str(result)
    assert 'sample-only' not in str(result)
    assert _git(repo, 'rev-parse', 'HEAD') == revision
    monkeypatch.setenv('NO_COLOR', '')
    result.update(phase='staging')
    data = {'login': 'ubuntu', 'project': True, 'reports': [result]}
    server = SimpleNamespace(name='test', address='test')
    assert report.display(server, repo, data) == 1
    out = capsys.readouterr().out
    assert 'Preparation complete.' in out
    assert 'Application is not ready.' in out and '\033' not in out


def test_initial_clone(repo, monkeypatch):
    destination = repo.parent / 'new'
    destination.mkdir()
    invoke = checkout.invoke

    def local(*command, cwd=None):
        if 'clone' in command:
            assert command[-2] == URL
            _git(cwd, 'clone', str(repo), str(destination))
            _git(destination, 'remote', 'set-url', 'origin', URL)
            return subprocess.CompletedProcess([], 0, '', '')
        return invoke(*command, cwd=cwd)

    monkeypatch.setattr(checkout, 'invoke', local)
    target = dict(_target(destination), repository=LEGACY)
    result = checkout.Checkout(target, True).inspect()
    assert (destination / 'deploy/env/public.env').exists(), result


@pytest.mark.parametrize('error,hint', [
    ('Host key verification failed', 'independently'),
    ('SSL certificate', 'independently'),
    ('Permission denied', 'host creds'),
    ('Connection timeout', 'connectivity'),
])
def test_authentication_failures(tmp_path, monkeypatch, error, hint):
    monkeypatch.setattr(checkout, 'git', Mock(return_value=URL))
    monkeypatch.setattr(checkout, 'invoke', Mock(return_value=(
        subprocess.CompletedProcess([], 1, '', error + ' SECRET')
    )))
    result = checkout.Checkout(_target(tmp_path), True).inspect()
    assert hint in str(result) and 'SECRET' not in str(result)
    assert not list(tmp_path.iterdir())


def test_sqlite_health(tmp_path):
    path = tmp_path / 'harn.db'
    assert applications.sqlite_ok(path) and not path.exists()
    path.write_bytes(b'broken')
    assert not applications.sqlite_ok(path)
    path.unlink()
    database = sqlite3.connect(path)
    database.execute('create table tasks (id int)')
    database.close()
    before = _snapshot(tmp_path)
    assert applications.sqlite_ok(path)
    assert _snapshot(tmp_path) == before


def _app(path, name, *, environment='staging', prepare=True):
    target = {'name': name, 'path': str(path), 'environment': environment}
    job = checkout.Checkout(target, prepare)
    return applications.Application(
        job, Mock(), checkout.guarded, Mock(return_value=''),
    )


def _completed(output):
    return subprocess.CompletedProcess([], 0, output, '')


def test_harn_template_and_storage(tmp_path):
    app = _app(tmp_path, 'harn')
    app.invoke.return_value = _completed(json.dumps({'services': {
        'harn': {'volumes': [
            {'type': 'bind', 'source': str(tmp_path / name),
             'target': '/' + name} for name in ('workspaces', 'data')
        ]},
    }}))
    (tmp_path / 'compose.yaml').touch()
    with pytest.raises(applications.Refusal, match='example'):
        app.inspect()
    example = tmp_path / '.env.example'
    example.write_text(
        'HARN_DOCKER_SOCKET=foo\nTOKEN=secret\nDEBUG=0', 'ascii',
    )
    app.inspect()
    assert (tmp_path / '.env').read_text('utf-8') == (
        'HARN_DOCKER_SOCKET=\nTOKEN=\nDEBUG=0\n'
    )
    assert (tmp_path / 'workspaces').is_dir()
    assert not list((tmp_path / 'data').iterdir())
    assert ('Application', 'FAIL', 'Rootless socket') in [
        check[:3] for check in app.job.checks
    ]
    assert 'secret' not in str(app.job.checks)
    with pytest.raises(applications.Refusal):
        app.directory(tmp_path / '../outside')


def test_personal_storage_and_pinned_submodule(tmp_path, monkeypatch):
    app = _app(tmp_path, 'personal_site')
    (tmp_path / 'deploy/compose').mkdir(parents=True)
    (tmp_path / 'deploy/env').mkdir()
    (tmp_path / 'deploy/compose/prod.yml').touch()
    (tmp_path / 'deploy/env/prod.example').write_text('KEY=demo\n', 'ascii')
    names = ('mysql', 'upload', 'media', 'archive', 'thumbnails')
    app.invoke.return_value = _completed(json.dumps({'services': {
        'site': {'volumes': [
            {'source': str(tmp_path / name), 'target': '/' + name,
             'type': 'bind'} for name in names
        ]},
    }}))
    app.inspect()
    assert all((tmp_path / n).is_dir() for n in names)
    env = tmp_path / 'deploy/env/prod.env'
    assert env.read_text('ascii') == 'KEY=\n'
    env.write_text('KEY=operator-input\n', 'ascii')
    (tmp_path / 'mysql/mysql').mkdir()
    (tmp_path / 'upload/photo').write_bytes(b'content')
    before = _snapshot(tmp_path)
    app.job.checks.clear()
    app.inspect()
    assert all(c[1] == 'OK' for c in app.job.checks)
    assert _snapshot(tmp_path) == before

    pin = '1' * 40
    url = 'https://github.com/inessa13/davo-tools.git'
    (tmp_path / '.gitmodules').touch()
    sub = tmp_path / 'vendor/davo-tools'
    monkeypatch.setattr(checkout, 'local_value', Mock(return_value=None))
    probe = Mock()
    monkeypatch.setattr(checkout, 'access', probe)
    record = f'160000 commit {pin} vendor/davo-tools'

    def commands(*args):
        if 'submodule' in args:
            sub.mkdir(parents=True)
            (sub / '.git').touch()
            return ''
        if args[-1].endswith('.path'):
            return 'vendor/davo-tools'
        if 'ls-tree' in args:
            return record
        if 'rev-parse' in args:
            return pin
        return '' if 'status' in args else url

    monkeypatch.setattr(checkout, 'git', commands)
    checkout.submodule(tmp_path, True)
    probe.assert_called_once_with(url, tmp_path, prepare=True)
    assert (sub / '.git').is_file()
    responses = [record, url, 'vendor/davo-tools', pin, url, 'dirty']
    fake = Mock(side_effect=responses)
    monkeypatch.setattr(checkout, 'git', fake)
    with pytest.raises(applications.Refusal, match='revision'):
        checkout.submodule(tmp_path, True)


@pytest.mark.parametrize('game', [True, False])
def test_ws2_read_only_queries_and_inputs(tmp_path, game):
    env = 'ru1' if game else 'public-site'
    app = _app(tmp_path, 'ws2', environment=env)
    app.git.return_value = 'game/migrations/0001_initial.py'
    services = ('postgres', 'redis')
    config = {
        'services': {n: {'volumes': [{'source': n, 'type': 'volume'}]}
                     for n in services},
        'volumes': {n: {'name': n} for n in services},
    }
    details = {'State': {'Running': True}, 'Mounts': [
        {'Type': 'volume', 'Name': n, 'RW': True} for n in services
    ]}
    app.compose = ['docker', 'compose']

    def simulate(*args, **_):
        if 'inspect' in args:
            return _completed(json.dumps([details]))
        if 'ps' in args:
            return _completed('a' * 64)
        assert 'default_transaction_read_only=on' in args[-1]
        return _completed('game:0001_initial' if 'migrations' in args[-1]
                          else '1')

    app.invoke.side_effect = simulate
    mounts = [('media', tmp_path / 'media')]
    if game:
        (tmp_path / 'media').mkdir()
        (tmp_path / 'media/map').touch()
    app.ws2(config, {'ALLOWED_HOSTS': 'game.example.org'}, mounts, game)
    assert all(c[1] == 'OK' for c in app.job.checks)
    assert ('World data' in str(app.job.checks)) == game
    app.git.return_value = 'game/migrations/0002_missing.py'
    app.invoke.side_effect = None
    app.invoke.return_value = _completed('')
    app.ws2(config, {}, mounts, game)
    failed = [c[2] for c in app.job.checks if c[1] == 'FAIL']
    assert 'Database migrations' in failed
    assert ('World data present' in failed) == game


def test_proxy_configuration(tmp_path):
    app = _app(tmp_path, 'reverse-proxy')
    (tmp_path / 'compose.yaml').touch()
    (tmp_path / 'conf').mkdir()
    (tmp_path / 'conf/Caddyfile').touch()
    service = {
        'ports': [
            {'published': str(n), 'target': n, 'protocol': proto}
            for n, proto in [(80, 'tcp'), (443, 'tcp'), (443, 'udp')]
        ],
        'volumes': [
            {'type': 'bind', 'target': '/etc/caddy', 'read_only': True,
             'source': str(tmp_path / 'conf')},
            {'type': 'volume', 'source': 'data', 'target': '/data'},
            {'type': 'volume', 'source': 'config', 'target': '/config'},
        ],
    }
    config = {
        'services': {'caddy': service}, 'name': tmp_path.name,
        'volumes': {n: {'name': n} for n in ('data', 'config')},
    }
    app.invoke.side_effect = [
        _completed(json.dumps(config)),
        subprocess.CompletedProcess([], 1, '', 'invalid secret'),
    ]
    app.inspect()
    assert 'invalid secret' not in str(app.job.checks)
    assert ('Application', 'FAIL', 'Caddyfile syntax') in [
        c[:3] for c in app.job.checks
    ]
    assert app.job.volumes == ['data', 'config']
    service['ports'].pop()
    app.job.checks.clear()
    app.invoke.side_effect = [
        _completed(json.dumps(config)),
        subprocess.CompletedProcess([], 127, '', 'private diagnostic'),
    ]
    app.inspect()
    checks = {label: status for _, status, label, _ in app.job.checks}
    assert checks['Compose publishes 80/tcp'] == 'OK'
    assert checks['Compose publishes 443/tcp'] == 'OK'
    assert checks['Compose publishes 443/udp'] == 'FAIL'
    assert checks['Caddyfile syntax — CLI unavailable'] == 'SKIP'
    assert 'private diagnostic' not in str(app.job.checks)
    assert checks['Caddy named volume definitions'] == 'OK'
    assert app.job.volumes == ['data', 'config']

    config['volumes']['data']['external'] = True
    assert not applications.caddy_layout(config, tmp_path)


@pytest.mark.parametrize('variant', ['full', 'ps'])
@pytest.mark.parametrize('stale', [True, False])
def test_check_selected_caddyfile(tmp_path, variant, stale):
    app = _app(tmp_path, 'reverse-proxy')
    (tmp_path / 'compose.yaml').touch()
    (tmp_path / 'conf').mkdir()
    for name in ('full', 'ps'):
        (tmp_path / f'conf/Caddyfile.{name}').touch()
    name = f'conf/Caddyfile.{variant}'
    live = 'conf/Caddyfile' if stale else name
    app.job.target['caddy_sources'] = [live]
    bind = {
        'type': 'bind', 'target': '/etc/caddy/Caddyfile',
        'source': str(tmp_path / name), 'read_only': True,
    }
    config = {'services': {'caddy': {'volumes': [bind]}}}
    app.invoke.side_effect = [_completed(json.dumps(config)), _completed('')]
    app.preflight()
    app.inspect()
    assert str(tmp_path / name) in app.invoke.call_args.args
    status = 'FAIL' if stale else 'OK'
    assert ('Application', status, 'Running Caddy mount matches Compose') in [
        c[:3] for c in app.job.checks
    ]
    assert not (tmp_path / 'conf/Caddyfile').exists()
    bind['read_only'] = False
    assert not applications.compose_caddy_bind(config, tmp_path)
    bind.update(read_only=True, source=str(tmp_path / 'conf/Caddyfile.other'))
    assert not applications.compose_caddy_bind(config, tmp_path)


@pytest.mark.parametrize('names,expected', [
    ([], 'SKIP'), (['project_data', 'project_config'], 'OK'),
])
def test_caddy_inspection_after_port_failure(
    tmp_path, monkeypatch, capsys, names, expected,
):
    target = {'environment': 'staging', 'profile': 'proxy',
              'path': str(tmp_path)}
    host = project_service.Host(tmp_path, None, 'proxy')
    host.inspect = Mock(return_value={'checks': []})
    host.can_probe = Mock(return_value=True)
    host.user = Mock(return_value=_completed(json.dumps({
        'checks': [['Application', 'FAIL', 'Compose publishes 443/udp', '']],
        'volumes': names,
    })))
    monkeypatch.setattr(project_service, 'Host', lambda *_: host)
    monkeypatch.setattr(project_service, 'PROFILE', tmp_path / 'profile')
    monkeypatch.setattr(project_service.sys, 'argv', ['-', 'ubuntu'])
    runner = Mock(side_effect=[
        _completed('project_data\nproject_config'), _completed('running'),
        *[_completed(json.dumps([{
            'Labels': {'com.docker.compose.project': tmp_path.name},
            'Driver': 'local',
        }])) for _ in names],
    ])
    monkeypatch.setattr(project_service, 'run', runner)
    project_service.project_main(target, False, '')
    checks = json.loads(capsys.readouterr().out)['reports'][0]['checks']
    assert checks[1][1] == expected
    assert checks[1][2].startswith('Caddy volumes')
    assert runner.call_count == (4 if names else 0)


def test_denial_leaves_target_pending(repo, monkeypatch):
    before = _snapshot(repo)
    target = dict(_target(repo), git_fingerprint='SHA256:local')
    probe = Mock(side_effect=applications.Refusal('Read failed'))
    monkeypatch.setattr(checkout, 'access', probe)
    result = checkout.Checkout(target, True).inspect()
    probe.assert_called_once_with(
        URL, repo, prepare=True, fingerprint='SHA256:local',
    )
    assert 'Restore Git access' in str(result)
    assert _snapshot(repo) == before


@pytest.mark.parametrize('legacy,current', [
    (LEGACY, URL),
    ('ssh://git@bitbucket.org/davo/ws2',
     'ssh://git@ssh.bitbucket.org/davo/ws2'),
])
def test_bitbucket_origin_migration(repo, legacy, current, monkeypatch):
    _git(repo, 'remote', 'set-url', 'origin', legacy)
    _git(repo, 'remote', 'add', 'backup', LEGACY)
    revision = _git(repo, 'rev-parse', 'HEAD')
    target = dict(_target(repo), repository=LEGACY)
    before = _snapshot(repo)
    probe = Mock()
    monkeypatch.setattr(checkout, 'access', probe)
    result = checkout.Checkout(target, False).inspect()
    assert 'Bitbucket SSH origin' in str(result)
    assert probe.call_args.args[0] == current
    assert before == _snapshot(repo)

    probe.side_effect = applications.Refusal('No access')
    result = checkout.Checkout(target, True).inspect()
    assert 'No access' in str(result)
    assert before == _snapshot(repo)

    probe.side_effect = None
    result = checkout.Checkout(target, True).inspect()
    assert ('Preparation', 'OK', 'Bitbucket SSH origin') in [
        c[:3] for c in result['checks']
    ]
    assert _git(repo, 'remote', 'get-url', 'origin') == current
    assert _git(repo, 'remote', 'get-url', 'backup') == LEGACY
    assert _git(repo, 'rev-parse', 'HEAD') == revision
    assert _git(repo, 'config', 'deployment.target') == 'davo/ws2:public-site'
    assert target['repository'] == LEGACY
    saved = _snapshot(repo)
    checkout.Checkout(target, True).inspect()
    assert saved == _snapshot(repo)


def test_origin_changes_during_probe(repo, monkeypatch):
    _git(repo, 'remote', 'set-url', 'origin', LEGACY)
    https = 'https://bitbucket.org/davo/ws2.git'

    def change(*_args, **_kwargs):
        _git(repo, 'remote', 'set-url', 'origin', https)

    monkeypatch.setattr(checkout, 'access', change)
    result = checkout.Checkout(_target(repo), True).inspect()
    assert 'Git origin changed' in str(result)
    assert _git(repo, 'remote', 'get-url', 'origin') == https
    assert checkout.local_value(repo, 'deployment.target') is None


def test_keep_bitbucket_https(repo):
    https = 'https://bitbucket.org/davo/ws2.git'
    _git(repo, 'remote', 'set-url', 'origin', https)
    checkout.Checkout(_target(repo), True).inspect()
    assert _git(repo, 'remote', 'get-url', 'origin') == https
    assert _git(repo, 'config', 'deployment.target') == 'davo/ws2:public-site'


@pytest.mark.parametrize('url', [
    'https://ssh.bitbucket.org/davo/ws2.git',
    'git@ssh.bitbucket.org.example:davo/ws2.git',
    'git@ssh.ssh.bitbucket.org:davo/ws2.git',
    'git@bitbucket.org/davo/ws2.git',
])
def test_invalid_bitbucket_endpoint(url):
    with pytest.raises(applications.Refusal):
        checkout.identity(url)


def test_legacy_yaml_is_preserved(config):
    original = ('ops:\n  projects:\n    reverse-proxy:\n'
                '      repository: git@bitbucket.org:davo/reverse-proxy.git\n')
    config.write_text(original, 'utf-8')
    target = selection.select('reverse-proxy', None, 'proxy')
    assert target['repository'] == 'git@bitbucket.org:davo/reverse-proxy.git'
    assert config.read_text('utf-8') == original


@pytest.mark.parametrize('verified,live,code,status', [
    (False, 'conf/Caddyfile', 127, 'SKIP'),
    (True, 'conf/Caddyfile.ps', 127, 'SKIP'),
    (True, 'conf/Caddyfile', 127, 'OK'),
    (True, 'conf/Caddyfile', 1, 'FAIL'),
])
def test_snapshot_syntax_fallback(tmp_path, verified, live, code, status):
    app = _app(tmp_path, 'reverse-proxy')
    (tmp_path / 'conf').mkdir()
    (tmp_path / 'conf/Caddyfile').touch()
    app.job.target.update(verified_handler=verified, caddy_sources=[live])
    app.invoke.return_value = subprocess.CompletedProcess([], code, '', '')
    app.caddy_syntax('conf/Caddyfile')
    assert app.job.checks[-1][1] == status
