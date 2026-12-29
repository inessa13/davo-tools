"""Send a self-contained Python program through verified OpenSSH."""

import json
import re
import shlex
import subprocess
from importlib.resources import files
from pathlib import Path

from davo import errors

# Older Python cannot parse the payload. Use -ESs and exclude the current
# directory here because isolated mode (-I) itself requires Python 3.4.
_BOOTSTRAP = """
import sys
sys.path = [path for path in sys.path if path]
if sys.version_info >= (3, 6):
    import os
    python = '/usr/bin/python3'
    os.execv(python, [python, '-I', '-'] + sys.argv[1:])

import json
version = '%d.%d.%d' % sys.version_info[:3]
check = ['System', 'FAIL', 'Python ' + version + ' (requires >= 3.6)',
         'Upgrade system Python to 3.9 or later.']
data = {'login': sys.argv[1], 'reports': [{'phase': '', 'checks': [check]}]}
if sys.argv[2].isdigit():
    data['port'] = int(sys.argv[2])
print(json.dumps(data))
"""

# Only fixed shell syntax crosses the command boundary. Pass inputs on stdin.
_REMOTE = (
    'login=$(id -un); '
    'if [ "$(id -u)" != 0 ] && sudo -n true 2>/dev/null; then '
    'set -- sudo -n; else set --; fi; '
    f'exec "$@" /usr/bin/python3 -ESs -c {shlex.quote(_BOOTSTRAP)} '
    '"$login" "${SSH_CONNECTION##* }"'
)


def public_key(filename):
    fields = Path(filename).expanduser().read_text(encoding='utf-8').strip()
    parts = fields.split()
    if (
        len(fields.splitlines()) != 1 or len(parts) < 2
        or not parts[0].startswith(('ssh-', 'ecdsa-', 'sk-'))
        or '-cert-' in parts[0]
    ):
        raise ValueError('Expected one OpenSSH public key without options')
    key = ' '.join(parts[:2])
    result = subprocess.run(
        ['ssh-keygen', '-lf', '-'], text=True, input=key + '\n',
        capture_output=True, check=False,
    )
    if result.returncode:
        raise ValueError('Invalid OpenSSH public key')
    return key


def execute(server, args):
    if not re.fullmatch(r'(/[A-Za-z0-9_][\w.-]*){2,}', args.path, re.ASCII):
        raise ValueError('Expected an absolute service path such as /opt/www')
    key = None
    if args.public_key is not None:
        key = public_key(args.public_key)
    command = [
        'ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ClearAllForwardings=yes', '-o', 'ConnectTimeout=15',
    ]
    if server.key:
        command.extend(['-o', 'IdentitiesOnly=yes'])
    for flag, value in (
        ('-l', server.user), ('-p', server.port), ('-i', server.key),
    ):
        if value:
            command.extend([flag, str(value)])
    command.extend(['--', server.address, _REMOTE])

    source = files(__package__).joinpath('remote.py').read_text('utf-8')
    apply = 'None'
    if args.prepare:
        source += '\n' + files(__package__).joinpath('provision.py').read_text(
            'utf-8',
        )
        apply = 'provision'
    source += f'\nmain({args.path!r}, {key!r}, {args.force!r}, {apply})\n'
    result = subprocess.run(
        command, text=True, input=source, stdout=subprocess.PIPE, check=False,
    )
    if result.returncode:
        raise errors.UserError(
            f'SSH or remote interpreter failed (exit {result.returncode})',
        )
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or not data.get('reports'):
        raise errors.UserError('Missing host report')
    return data
