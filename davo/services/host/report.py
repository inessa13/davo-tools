"""Present host checks and SSH settings without exposing credentials."""

import base64
import os
import sys
from collections import Counter

_BOLD = '\033[1m'
_RESET = '\033[0m'
_COLORS = {
    'OK': '\033[92m',
    'FAIL': '\033[91m',
    'WARN': '\033[93m',
    'SKIP': '\033[96m',
}


def _style(text, code):
    if sys.stdout.isatty() and 'NO_COLOR' not in os.environ:
        return f'{code}{text}{_RESET}'
    return text


def _heading(title):
    print(f'\n{_style(title, _BOLD)}')


def _settings(server, path, data):
    address = server.address
    port = server.port or data.get('port', 22)
    _heading('Deployment settings')
    print(f'\nDEPLOY_HOST={address}\nDEPLOY_USER=deployer\nDEPLOY_PATH={path}')
    if port != 22:
        print(f'DEPLOY_PORT={port}')
        address = f'[{address}]:{port}'
    if data.get('host_key'):
        line = f"{address} {data['host_key']}"
        encoded = base64.b64encode((line + '\n').encode()).decode()
        _heading('SSH known_hosts / DEPLOY_KNOWN_HOSTS')
        print(line)
        _heading('Bitbucket / DEPLOY_KNOWN_HOSTS_B64')
        print(encoded)
    if data.get('uid') is not None:
        _heading('Docker socket')
        print(f"/run/user/{data['uid']}/docker.sock")


def _summary(counts):
    totals = {
        status: _style(str(counts[status]), color)
        for status, color in _COLORS.items()
    }
    print(
        f"\n{_style('Summary:', _BOLD)} "
        f"{totals['OK']} passed, {totals['FAIL']} failed, "
        f"{totals['WARN']} warnings, {totals['SKIP']} skipped",
    )


def _checks(checks):
    counts = Counter()
    remedies = {}
    previous = None
    for group, status, description, remedy in checks:
        if group != previous:
            _heading(group)
            previous = group
        label = f'[{status}]'
        padding = ' ' * (8 - len(label))
        print(f'  {_style(label, _COLORS[status])}{padding}{description}')
        counts[status] += 1
        if status != 'OK' and remedy:
            remedies[remedy] = None
    _summary(counts)
    ready = bool(checks) and not (counts['FAIL'] or counts['SKIP'])
    if ready:
        print(_style('Server is ready.', _COLORS['OK']))
    else:
        print(_style('Server is not ready.', _COLORS['FAIL']))
    if remedies:
        _heading('Recommendations')
        for remedy in remedies:
            print(f'  - {remedy}')
    return ready


def display(server, path, data):
    print(f'Server: {server.name} ({server.address})')
    print(f"Connected as: {data['login']}\nService path: {path}")
    for item in data['reports']:
        if item['phase']:
            _heading(item['phase'])
        ready = _checks(item['checks'])
    if data.get('error'):
        print(f"\nPreparation stopped: {data['error']}")
    _settings(server, path, data)
    return int(not ready or bool(data.get('error')))
