import os
import subprocess
import sysconfig
from pathlib import Path

import pytest
import yaml

from davo import cli, errors, settings
from davo.services import ops


@pytest.fixture(name='user_config')
def _user_config(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    user = home / 'Dropbox/etc/davo-tools.yaml'
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setattr(settings, 'CONFIG_PATH_DAVO_TOOLS', str(user))
    monkeypatch.chdir(project)
    return user


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def test_map_inherits_fields_and_tracks_source(user_config, monkeypatch):
    _write(
        user_config,
        'ops:\n  map:\n'
        '    app: {address: app.local, aliases: [old], key: ./app.key}\n'
        '    db: {address: db.local, aliases: [old-db]}\n'
        '    other: {address: example.com, key: ~/.ssh/id}\n',
    )
    _write(
        Path(settings.PROJECT_CONFIG_NAME),
        'ops:\n  map:\n'
        '    app: {aliases: [new, web], port: 2222}\n'
        '    db: {active: false}\n',
    )
    nearest = Path.cwd() / 'sub' / settings.PROJECT_CONFIG_NAME
    _write(nearest, 'ops: {map: {app: {user: deployer}}}\n')
    current = nearest.parent / 'nested'
    _write(current / settings.PROJECT_CONFIG_NAME, 'ops: {other: true}\n')
    monkeypatch.chdir(current)

    servers = ops.load_server_map()
    assert servers.path == nearest
    app = servers.resolve('app')
    assert app == ops.Server(
        name='app',
        address='app.local',
        aliases=('new', 'web'),
        key=str(user_config.parent / 'app.key'),
        user='deployer',
        port=2222,
    )
    assert servers.resolve('new') is servers.resolve('web') is app
    assert servers.resolve('other').key == str(Path.home() / '.ssh/id')
    with pytest.raises(errors.UserError, match="unknown server 'old'"):
        servers.resolve('old')
    for alias in ('db', 'old-db'):
        with pytest.raises(errors.UserError, match="server 'db' is inactive"):
            servers.resolve(alias)


@pytest.mark.parametrize('alias', ['app', 'shared'])
def test_alias_conflicts_include_inactive_servers(user_config, alias):
    _write(
        user_config,
        'ops:\n  map:\n'
        '    app: {address: one, aliases: [shared]}\n'
        f'    db: {{address: two, aliases: [{alias}], active: false}}\n',
    )
    with pytest.raises(errors.UserError, match=f"'{alias}'.*'app'.*'db'"):
        ops.load_server_map()


@pytest.mark.parametrize(
    ('record', 'error'),
    [
        ('[]', 'mapping'),
        ('{}', 'address'),
        ('{address: -option}', 'address'),
        ('{address: "host:2222"}', 'address'),
        ('{address: "999.0.0.1"}', 'address'),
        ('{address: "2001:broken::1"}', 'address'),
        ('{address: "a b"}', 'address'),
        ('{address: host, aliases: app}', 'aliases'),
        ('{address: host, aliases: [""]}', 'aliases'),
        ('{address: host, aliases: [a, a]}', 'duplicate alias'),
        ('{address: host, aliases: [app]}', 'duplicate alias'),
        ('{address: host, active: "false"}', 'active'),
        ('{address: host, port: 0}', 'port'),
        ('{address: host, port: 65536}', 'port'),
        ('{address: host, port: true}', 'port'),
        ('{address: host, user: null}', 'user'),
        ('{address: host, key: []}', 'key'),
    ],
)
def test_invalid_server(user_config, record, error):
    _write(user_config, f'ops:\n  map:\n    app: {record}\n')
    with pytest.raises(errors.UserError, match=error):
        ops.load_server_map()


def test_repeated_primary_name_in_one_file(user_config):
    _write(
        user_config,
        'ops:\n  map:\n    app: {address: one}\n    app: {address: two}\n',
    )
    with pytest.raises(errors.UserError, match="duplicate alias 'app'"):
        ops.load_server_map()


def _run(*args):
    namespace = cli.init_parser().parse_args(['ops', *args])
    namespace.func(namespace)


def test_init_creates_shared_map_once(user_config, capsys):
    _run('map', 'init')
    output = capsys.readouterr().out
    assert 'Server map created in ~/Dropbox/etc/davo-tools.yaml' in output
    assert 'set active to true' in output
    original = user_config.read_bytes()
    servers = yaml.safe_load(original)['ops']['map']
    assert list(servers) == ['example']
    example = servers['example']
    assert example['aliases'] == ['ex', 'example-server']
    assert example['address'] == 'server.example.com'
    assert example['user'] == 'root'
    assert example['port'] == 22
    assert example['key'] == '~/.ssh/id_ed25519'
    assert example['active'] is False

    _run('map', 'init')
    assert 'already exists' in capsys.readouterr().out
    assert user_config.read_bytes() == original
    _run('map', 'list')
    assert 'davo ops map list -a' in capsys.readouterr().out


@pytest.mark.parametrize(
    'original',
    [
        '# shared\nvpn: {account: test}  # keep',
        '# settings only\n',
        'ops: {}  # inline\n',
        '{ops: {other: true}, s3: {BUCKET: my-bucket}} # flow\n',
        '---\nops: # custom\n    other: abc # setting\nvpn: {}\n...\n',
        'ops:\n  other: abc\n',
    ],
)
def test_init_preserves_yaml_and_comments(user_config, original):
    _write(user_config, original)
    project = Path(settings.PROJECT_CONFIG_NAME)
    _write(project, 'ops: {other: local}\n')
    _run('map', 'init')

    text = user_config.read_text(encoding='utf-8')
    expected = yaml.safe_load(original) or {}
    expected.setdefault('ops', {})
    result = yaml.safe_load(text)
    assert 'example' in result['ops'].pop('map')
    assert result == expected
    for line in original.splitlines():
        if '#' in line:
            assert line[line.index('#'):] in text
    assert project.read_text(encoding='utf-8') == 'ops: {other: local}\n'


def test_init_detects_nearest_empty_map(user_config, monkeypatch, capsys):
    _write(user_config, 'ops: {map: {app: {address: one}}}\n')
    project = Path.cwd() / settings.PROJECT_CONFIG_NAME
    _write(project, 'ops: {map: {}}\n')
    _write(Path('sub') / settings.PROJECT_CONFIG_NAME, 'vpn: {}\n')
    monkeypatch.chdir('sub')
    _run('map', 'init')
    assert capsys.readouterr().out.strip() == (
        f'Server map already exists in {project}'
    )
    assert user_config.read_text() == 'ops: {map: {app: {address: one}}}\n'
    assert project.read_text() == 'ops: {map: {}}\n'


def test_local_only_map_does_not_create_shared_file(user_config):
    project = Path(settings.PROJECT_CONFIG_NAME)
    _write(project, 'ops: {map: {}}\n')
    _run('map', 'init')
    assert not user_config.exists()


@pytest.mark.parametrize('flag', ['-a', '--all'])
def test_list_sorted_with_aliases_and_activity(user_config, capsys, flag):
    _write(
        user_config,
        'ops:\n  map:\n'
        '    web: {address: host, aliases: [www, site], key: ~/.ssh/id}\n'
        '    db: {address: db.local, user: deployer, port: 2222}\n'
        '    old: {address: legacy, active: false}\n',
    )
    _run('map', 'list')
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ['Config: ~/Dropbox/etc/davo-tools.yaml', '']
    assert [' '.join(line.split()) for line in lines[2:]] == [
        'Name Aliases Address User Port Key Profile',
        'db - db.local deployer 2222 - -',
        'web www, site host - - ~/.ssh/id -',
    ]
    _run('map', 'list', flag)
    lines = capsys.readouterr().out.splitlines()
    assert [' '.join(line.split()) for line in lines[2:]] == [
        'Name Aliases Active Address User Port Key Profile',
        'db - yes db.local deployer 2222 - -',
        'old - no legacy - - - -',
        'web www, site yes host - - ~/.ssh/id -',
    ]


@pytest.mark.parametrize('text', ['ops: []', 'ops: {map: []}', 'ops: ['])
def test_bad_config_is_left_untouched(user_config, text, capsys):
    _write(user_config, text)
    with pytest.raises(SystemExit) as exc:
        _run('map', 'init')
    assert exc.value.code == 1
    assert 'Error: Invalid' in capsys.readouterr().err
    assert user_config.read_text() == text


def test_list_suggests_init_for_missing_map(user_config, capsys):
    with pytest.raises(SystemExit) as exc:
        _run('map', 'list')
    assert exc.value.code == 1
    assert 'davo ops map init' in capsys.readouterr().err
    assert not user_config.exists()


@pytest.mark.parametrize('alias', ['app', 'quick', 'web'])
def test_ssh_aliases_and_arguments(user_config, monkeypatch, capsys, alias):
    _write(
        user_config,
        'ops:\n  map:\n    app:\n'
        '      aliases: [quick, web]\n'
        '      address: app.local\n'
        '      key: ~/.ssh/test key\n'
        '      port: 2222\n',
    )
    project = Path.cwd() / settings.PROJECT_CONFIG_NAME
    _write(project, 'ops: {map: {app: {user: deployer}}}\n')
    calls = []
    monkeypatch.setattr(os, 'execvp', lambda *args: calls.append(args))
    _run('ssh', alias)
    assert capsys.readouterr().out == f'Config: {project}\n'
    assert calls == [
        (
            'ssh',
            [
                'ssh', '-l', 'deployer', '-p', '2222', '-i',
                str(Path.home() / '.ssh/test key'), '--', 'app.local',
            ],
        ),
    ]


def test_installed_ssh_inherits_streams_and_exit_code(user_config, tmp_path):
    _write(user_config, 'ops: {map: {app: {address: "2001:db8::1"}}}\n')
    client = tmp_path / 'ssh'
    _write(
        client,
        '#!/bin/sh\n'
        'printf "arg=%s\\n" "$@"\n'
        'read -r answer\n'
        'echo "$answer" >&2\n'
        'exit 37\n',
    )
    client.chmod(0o700)
    script = Path(sysconfig.get_path('scripts')) / 'davo'
    result = subprocess.run(
        [str(script), 'ops', 'ssh', 'app'],
        env={**os.environ, 'PATH': str(tmp_path)},
        input='from stdin\n',
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 37
    assert result.stdout.splitlines() == [
        'Config: ~/Dropbox/etc/davo-tools.yaml',
        'arg=--',
        'arg=2001:db8::1',
    ]
    assert result.stderr == 'from stdin\n'


@pytest.mark.parametrize(
    ('alias', 'message'),
    [
        ('app', "Error: server 'app' is inactive."),
        ('quick', "Error: server 'app' is inactive."),
        ('web', "Error: server 'app' is inactive."),
        (
            'other',
            "Error: unknown server 'other'.\n"
            "Run 'davo ops map list' to see available servers.",
        ),
    ],
)
def test_ssh_refuses_unavailable_server(
    user_config,
    monkeypatch,
    capsys,
    alias,
    message,
):
    _write(
        user_config,
        'ops: {map: {app: {address: app.local, aliases: [quick, web]}}}\n',
    )
    project = Path(settings.PROJECT_CONFIG_NAME)
    _write(project, 'ops: {map: {app: {active: false}}}\n')
    monkeypatch.setattr(os, 'execvp', lambda *_: pytest.fail('started SSH'))
    with pytest.raises(SystemExit) as exc:
        _run('ssh', alias)
    assert exc.value.code == 1
    assert capsys.readouterr().err.strip() == message


@pytest.mark.parametrize(
    ('config', 'message'),
    [
        ('vpn: {}', 'davo ops map init'),
        ('ops: {map: {app: {address: -bad}}}', 'address'),
        ('ops: {map: {app: {aliases: [app], address: host}}}', 'duplicate'),
    ],
)
def test_ssh_requires_valid_map(
    user_config,
    monkeypatch,
    capsys,
    config,
    message,
):
    _write(user_config, config)
    monkeypatch.setattr(os, 'execvp', lambda *_: pytest.fail('started SSH'))
    with pytest.raises(SystemExit) as exc:
        _run('ssh', 'app')
    assert exc.value.code == 1
    assert message in capsys.readouterr().err


def test_missing_ssh_client(user_config, monkeypatch, capsys):
    _write(user_config, 'ops: {map: {app: {address: app.local}}}')
    monkeypatch.setenv('PATH', str(user_config.parent))
    with pytest.raises(SystemExit) as exc:
        _run('ssh', 'app')
    assert exc.value.code == 1
    assert 'Could not start ssh' in capsys.readouterr().err
