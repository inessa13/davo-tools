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
    user = 'proxy-ci' if data.get('profile') == 'proxy' else 'deployer'
    print(f'\nDEPLOY_HOST={address}\nDEPLOY_USER={user}\nDEPLOY_PATH={path}')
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
    else:
        print('Verify the missing SSH host key with the administrator.')
    _heading('CI key fingerprints')
    for digest in data.get('ci_keys', []):
        print(digest)
    if data.get('git_key'):
        _heading('Outgoing Git public key')
        print(data['git_key'])
        print(data['git_fingerprint'])
    if not data.get('ci_keys') or not data.get('git_key'):
        print('Review existing keys first. Run davo ops host prepare with '
              '--public-key PATH for an existing CI public key or '
              '--generate-key PATH for a new local CI pair.')
    _heading('Registration and CI')
    print('Register the outgoing public key under GitHub or Bitbucket '
          'account SSH keys, or use repository Settings > Deploy keys '
          '(GitHub) or Access keys (Bitbucket) for read-only access.')
    print('Paste the outgoing public key as shown. Project prepare handles '
          'first SSH host verification on the server.')
    print('Set DEPLOY_HOST, DEPLOY_USER, DEPLOY_PATH and any DEPLOY_PORT '
          'in CI. Use DEPLOY_KNOWN_HOSTS and secret DEPLOY_SSH_KEY on '
          'GitHub, or DEPLOY_KNOWN_HOSTS_B64 and secret DEPLOY_SSH_KEY_B64 '
          'on Bitbucket. Supply only the separate inbound CI credential.')
    print('For pipelines using _B64, copy the encoded known_hosts value '
          'as shown. Encode the complete CI private key file once and '
          'store it as a secured variable.')


def _socket(data):
    if data.get('profile') != 'proxy' and data.get('uid') is not None:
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


def _checks(checks, project=False, installation=False):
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
    if project:
        prepared = not any(
            status in ('FAIL', 'SKIP') and group != 'Application'
            for group, status, *_ in checks
        )
        for outcome, yes, no in (
            (prepared, 'Preparation complete.', 'Preparation incomplete.'),
            (ready, 'Application is ready.', 'Application is not ready.'),
        ):
            print(_style(yes if outcome else no,
                         _COLORS['OK' if outcome else 'FAIL']))
    elif installation:
        if not ready:
            print('Installation unconfirmed.')
    elif ready:
        print(_style('Server is ready.', _COLORS['OK']))
    else:
        print(_style('Server is not ready.', _COLORS['FAIL']))
    if remedies:
        _heading('Recommendations')
        for remedy in remedies:
            print(f'  - {remedy}')
    return ready


def display(server, path, data, *, creds=False):
    print(f'Server: {server.name} ({server.address})')
    print(f"Connected as: {data['login']}\nService path: {path}")
    if data.get('installation'):
        target = data['installation']
        print(f"Project: {target['name']}")
        print(f"Environment: {target['environment']}")
        ready = _checks(data['reports'][0]['checks'], installation=True)
        if ready:
            print(data['summary'])
        return int(not ready)
    if creds and 'ci_keys' in data:
        _settings(server, path, data)
        if data.get('error'):
            print(data['error'])
        if data.get('profile') == 'proxy':
            if data.get('restricted_handler'):
                print('Restricted proxy handler and CI command detected.')
            else:
                print('Restricted proxy handler or CI command unconfirmed.')
            print('Verify application readiness with '
                  f'davo ops project check {server.name} reverse-proxy.')
        _socket(data)
        return int(bool(data.get('error')))
    for item in data['reports']:
        if item['phase']:
            _heading(item['phase'])
        ready = _checks(item['checks'], data.get('project'))
    if data.get('error'):
        print(f"\nPreparation stopped: {data['error']}")
    _socket(data)
    return int(not ready or bool(data.get('error')))
