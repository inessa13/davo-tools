import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from davo.services.host import provision, proxy, remote


def test_protocol():
    fixture = Path(__file__).parents[1] / 'fixtures/proxy_handler'
    valid = 'deploy /opt/reverse-proxy ' + 'a' * 40 + ' staging'
    for request in (
        valid, valid + '\n', valid + ' extra',
        valid.replace('staging', 'prod'),
        valid.replace('reverse-proxy', 'other'), 'sudo docker ps', 'sh',
        valid.replace('a' * 40, 'b' * 7), 'docker run', 'deploy ../x',
    ):
        result = subprocess.run(
            [sys.executable, str(fixture), request], check=False,
        )
        assert (result.returncode == 0) == (request == valid)


def _result(text='', code=0):
    return subprocess.CompletedProcess([], code, text, '')


@pytest.mark.parametrize('port', proxy.PORTS)
def test_listeners_and_publications(port, monkeypatch):
    host = remote.Host('/opt/reverse-proxy', None, 'proxy')
    number, protocol = port.split('/')
    runner = Mock(return_value=_result())
    monkeypatch.setattr(proxy, 'run', runner)
    row = _result(f'LISTEN 0 100 *:{number} *:*')
    runner.side_effect = [
        row if protocol == 'tcp' else _result(),
        row if protocol == 'udp' else _result(),
    ]
    proxy.listeners(host, False)
    with pytest.raises(RuntimeError, match=port):
        host.guard(True)
    labels = _caddy(host.path)['Config']['Labels']
    for approved in (True, False):
        item = {
            'Config': {'Labels': labels if approved else {}},
            'NetworkSettings': {'Ports': {
                port: [{'HostIp': '0.0.0.0', 'HostPort': number}],
            }},
        }
        runner.side_effect = [_result('abc'), _result(json.dumps([item]))]
        conflicts, verified = proxy.publications(host.path)
        assert conflicts == (set() if approved else {port})
        assert verified == ({('0.0.0.0', port)} if approved else set())


def test_daemon_merge_and_preservation(tmp_path, monkeypatch):
    daemon = tmp_path / 'daemon.json'
    monkeypatch.setattr(provision, 'DAEMON', daemon)
    monkeypatch.setattr(proxy, 'DAEMON', daemon)
    original = Path.stat

    def root(path, **kwargs):
        info = original(path, **kwargs)
        if path in (daemon, daemon.parent):
            return SimpleNamespace(st_uid=0, st_mode=info.st_mode)
        return info

    monkeypatch.setattr(Path, 'stat', root)
    host = Mock(running=False)
    host.run.return_value = _result()
    daemon.write_text('{"live-restore":true}', 'ascii')
    provision._start_engine(host)  # pylint: disable=protected-access
    assert json.loads(daemon.read_text('ascii')) == {
        'userland-proxy': False, 'live-restore': True,
    }
    host.running = True
    host.run.reset_mock()
    provision._start_engine(host)  # pylint: disable=protected-access
    host.run.assert_not_called()
    for invalid in ('{', '[]', '{"userland-proxy":1}', '{"a":1,"a":2}'):
        daemon.write_text(invalid, 'ascii')
        with pytest.raises(ValueError):
            proxy.daemon_settings()
        assert daemon.read_text('ascii') == invalid


@pytest.mark.parametrize('configured', [False, True])
def test_busy_daemon_refuses_change(monkeypatch, tmp_path, configured):
    host = remote.Host('/opt/reverse-proxy', None, 'proxy')
    daemon = tmp_path / 'daemon.json'
    monkeypatch.setattr(proxy, 'DAEMON', daemon)
    monkeypatch.setattr(proxy.shutil, 'which', lambda name: '/bin/' + name)
    if configured:
        daemon.write_text('{}', 'ascii')
    runner = Mock(side_effect=[
        _result('active'), _result('dockerd'), _result('["name=seccomp"]'),
        *([_result()] if configured else []),
        _result('--wait-timeout'), _result(), _result(), _result(),
    ])
    monkeypatch.setattr(proxy, 'run', runner)
    monkeypatch.setattr(proxy, 'daemon_settings', lambda: {})
    host.system_engine()
    with pytest.raises(RuntimeError, match='userland-proxy'):
        host.guard(True)
    commands = [call.args for call in runner.call_args_list]
    validate = ('dockerd', '--validate', '--config-file', str(daemon))
    assert (validate in commands) == configured
    assert all('restart' not in command for command in commands)


def test_proxy_setup_sequence(tmp_path, monkeypatch):
    marker = tmp_path / 'profile'
    monkeypatch.setattr(provision, 'PROFILE', marker)
    host = Mock(proxy=True, profile='proxy', path='/opt/reverse-proxy',
                transfer_uid=None)
    actions = {}
    for stage in ('_packages', '_account', '_directory', 'ensure_identity',
                  '_proxy_ci', '_start_engine', 'setup_rootless',
                  'install_uv'):
        actions[stage] = Mock()
        monkeypatch.setattr(provision, stage, actions[stage])
    provision.provision(host)
    provision.provision(host)
    assert marker.read_text('ascii') == 'proxy\n/opt/reverse-proxy\n'
    assert actions['_start_engine'].call_count == 2
    actions['setup_rootless'].assert_not_called()
    actions['install_uv'].assert_not_called()


def _caddy(path):
    labels = {
        'com.docker.compose.project': path.name,
        'com.docker.compose.service': 'caddy',
        'com.docker.compose.project.working_dir': str(path),
        'com.docker.compose.project.config_files': str(path / 'compose.yaml'),
    }
    ports = {
        '80/tcp': [{'HostIp': '0.0.0.0', 'HostPort': '80'}],
        '443/tcp': [{'HostIp': '0.0.0.0', 'HostPort': '443'}],
        '443/udp': None,
        '2019/tcp': None,
    }
    return {'Config': {'Labels': labels}, 'NetworkSettings': {'Ports': ports}}


def _probe(monkeypatch, host, containers, tcp, *, udp='', pid='87280'):
    def run(*args):
        if args[0] == 'ss':
            assert 'p' in args[1]
            return _result(tcp if 't' in args[1] else udp)
        if args[0] == 'systemctl':
            assert 'MainPID' in args
            return _result(pid)
        if args[-2] == 'ps':
            return _result('\n'.join(containers))
        assert args[-2] == 'inspect'
        return _result(json.dumps([containers[args[-1]]]))

    monkeypatch.setattr(proxy, 'run', run)
    proxy.listeners(host, True)


def test_stale_bind_warns_without_blocking_host(monkeypatch, tmp_path):
    host = remote.Host(tmp_path / 'reverse-proxy', None, 'proxy')
    item = _caddy(host.path)
    item['Mounts'] = [{
        'Type': 'bind', 'RW': False,
        'Source': str(host.path / 'conf/Caddyfile'),
        'Destination': '/etc/caddy/Caddyfile',
    }]
    _probe(monkeypatch, host, {'proxy': item}, '')
    host.guard(True)
    assert host.caddy_sources == ['conf/Caddyfile']
    assert any(c[1] == 'WARN' and 'conf/Caddyfile' in c[2]
               for c in host.checks)


def test_dockerd_reservations_for_existing_caddy(monkeypatch):
    host = remote.Host('/opt/reverse-proxy', None, 'proxy')
    containers = {
        'proxy': _caddy(host.path),
        'other': {'Config': {'Labels': {}}, 'NetworkSettings': {'Ports': {}}},
    }
    tcp = (
        'LISTEN 0 4096 0.0.0.0:80 0.0.0.0:* '
        'users:(("dockerd",pid=87280,fd=25))    \n'
        'LISTEN 0 4096 0.0.0.0:443 0.0.0.0:* '
        'users:(("dockerd",pid=87280,fd=26))'
    )
    _probe(monkeypatch, host, containers, tcp)
    host.guard(False)
    assert [c[1] for c in host.checks] == ['OK', 'OK', 'OK']


@pytest.mark.parametrize('owner,address,pid', [
    ('', '0.0.0.0', '87280'),
    ('("nginx",pid=87280,fd=25)', '0.0.0.0', '87280'),
    ('("dockerd",pid=87280,fd=25)', '0.0.0.0', '999'),
    ('("dockerd",pid=87280,fd=25)', '0.0.0.0', ''),
    ('("dockerd",pid=87280,fd=25)', '[::]', '87280'),
    ('("dockerd",pid=87280,fd=25),("other",pid=43,fd=5)', '0.0.0.0', '87280'),
])
def test_unknown_listener_still_blocks(monkeypatch, owner, address, pid):
    host = remote.Host('/opt/reverse-proxy', None, 'proxy')
    tcp = f'LISTEN 0 4096 {address}:80 *:*'
    if owner:
        tcp += f' users:({owner})'
    _probe(monkeypatch, host, {'proxy': _caddy(host.path)}, tcp, pid=pid)
    with pytest.raises(RuntimeError, match='80/tcp'):
        host.guard(True)


def test_unpublished_udp_and_foreign_tcp_block(monkeypatch):
    host = remote.Host('/opt/reverse-proxy', None, 'proxy')
    other = _caddy(host.path)
    other['Config']['Labels'] = {}
    containers = {'proxy': _caddy(host.path), 'other': other}
    udp = 'UNCONN 0 0 0.0.0.0:443 *:* users:(("dockerd",pid=87280,fd=3))'
    _probe(monkeypatch, host, containers, '', udp=udp)
    assert [c[1] for c in host.checks] == ['FAIL', 'FAIL', 'FAIL']
