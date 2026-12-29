"""Present host checks and SSH settings without exposing credentials."""

import base64
from collections import Counter


def _settings(server, path, data):
    address = server.address
    port = server.port or data.get('port', 22)
    print('\nDeployment settings\n')
    print(f'DEPLOY_HOST={address}\nDEPLOY_USER=deployer\nDEPLOY_PATH={path}')
    if port != 22:
        print(f'DEPLOY_PORT={port}')
        address = f'[{address}]:{port}'
    if data.get('host_key'):
        line = f"{address} {data['host_key']}"
        encoded = base64.b64encode((line + '\n').encode()).decode()
        print(f'\nSSH known_hosts / DEPLOY_KNOWN_HOSTS\n{line}')
        print(f'\nBitbucket / DEPLOY_KNOWN_HOSTS_B64\n{encoded}')
    if data.get('uid') is not None:
        print(f"\nDocker socket\n/run/user/{data['uid']}/docker.sock")


def _checks(checks):
    counts = Counter()
    remedies = {}
    previous = None
    for group, status, description, remedy in checks:
        if group != previous:
            print(f'\n{group}')
            previous = group
        print(f'  {f"[{status}]":8}{description}')
        counts[status] += 1
        if status != 'OK' and remedy:
            remedies[remedy] = None
    print(
        f"\nSummary: {counts['OK']} passed, {counts['FAIL']} failed, "
        f"{counts['WARN']} warnings, {counts['SKIP']} skipped",
    )
    ready = bool(checks) and not (counts['FAIL'] or counts['SKIP'])
    print('Server is ready.' if ready else 'Server is not ready.')
    if remedies:
        print('\nRecommendations')
        for remedy in remedies:
            print(f'  - {remedy}')
    return ready


def display(server, path, data):
    print(f'Server: {server.name} ({server.address})')
    print(f"Connected as: {data['login']}\nService path: {path}")
    for item in data['reports']:
        if item['phase']:
            print(f"\n{item['phase']}")
        ready = _checks(item['checks'])
    if data.get('error'):
        print(f"\nPreparation stopped: {data['error']}")
    _settings(server, path, data)
    return int(not ready or bool(data.get('error')))
