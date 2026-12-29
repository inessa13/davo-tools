"""Send a self-contained Python program through verified OpenSSH."""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from davo import errors

from .repositories import HOST_KEYS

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


def _publish_pair(staged, private, public):
    # Hard links create each name exclusively, even after a concurrent write.
    staged_public = staged.with_suffix('.pub')
    os.link(staged_public, public)
    try:
        os.link(staged, private)
    except OSError:
        if os.path.samestat(staged_public.stat(), public.lstat()):
            public.unlink()
        raise


def _generate_key(filename):
    if not filename or filename.endswith(os.sep):
        raise ValueError('Expected a local private key filename')
    try:
        private = Path(filename).expanduser().absolute()
    except RuntimeError as exc:
        raise ValueError('Cannot expand the local CI key path') from exc
    public = Path(f'{private}.pub')
    for path in (private, public):
        if os.path.lexists(path):
            raise ValueError(
                f'Refusing to overwrite {path}. Choose a new path or '
                'reuse a verified CI key with --public-key.',
            )

    private.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=private.parent) as directory:
        staged = Path(directory) / 'key'
        result = subprocess.run(
            ['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'davo-ci',
             '-f', str(staged)],
            stdin=subprocess.DEVNULL, capture_output=True, check=False,
        )
        if result.returncode:
            raise ValueError('ssh-keygen failed to generate the local CI key')
        staged.chmod(0o600)
        key = public_key(staged.with_suffix('.pub'))
        _publish_pair(staged, private, public)

    print(
        f'Generated local CI key {private} without a passphrase. '
        f'For retries use --public-key {shlex.quote(str(public))}',
        file=sys.stderr,
    )
    return key


def _payload(modules):
    # Inline sibling imports in dependency order for the isolated interpreter.
    source = '\n'.join(
        files(__package__).joinpath(name + '.py').read_text('utf-8')
        for name in modules
    )
    return re.sub(
        r'^from \.\w+ import (?:\([^)]*\)|.+)$', '', source, flags=re.M,
    )


def _program(args, key):
    modules = ['runtime', 'caddy', 'proxy', 'remote']
    if args.project:
        worker = _payload(['repositories', 'caddy', 'applications',
                           'checkout'])
        if getattr(args, 'install', False):
            pin = HOST_KEYS['ssh.bitbucket.org']
            return (
                _payload(modules + ['project', 'installer'])
                + f'\ninstall_main({args.target!r}, {args.dry_run!r}, '
                f'{worker!r}, {pin!r})\n'
            )
        return (
            _payload(modules + ['project'])
            + f'\nproject_main({args.target!r}, {args.prepare!r},'
            f' {worker!r})\n'
        )
    apply = 'None'
    if args.prepare:
        modules.extend(['repositories', 'transfer', 'provision'])
        apply = 'provision'
    return (
        _payload(modules)
        + f'\nmain({args.path!r}, {key!r}, {args.force!r}, {apply}, '
        f'{args.profile!r}, creds={args.creds!r})\n'
    )


def execute(server, args):
    if not re.fullmatch(r'(/[A-Za-z0-9_][\w.-]*){2,}', args.path, re.ASCII):
        raise ValueError('Expected an absolute service path such as /opt/www')
    key = None
    if args.public_key is not None:
        key = public_key(args.public_key)
    elif getattr(args, 'generate_key', None) is not None:
        key = _generate_key(args.generate_key)
    command = [
        'ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ClearAllForwardings=yes', '-o', 'ConnectTimeout=15',
    ]
    if getattr(args, 'install', False):
        command.extend(['-o', 'ServerAliveInterval=30',
                        '-o', 'ServerAliveCountMax=4'])
    if server.key:
        command.extend(['-o', 'IdentitiesOnly=yes'])
    for flag, value in (
        ('-l', server.user), ('-p', server.port), ('-i', server.key),
    ):
        if value:
            command.extend([flag, str(value)])
    command.extend(['--', server.address, _REMOTE])

    source = _program(args, key)
    result = subprocess.run(
        command, text=True, input=source, stdout=subprocess.PIPE, check=False,
    )
    marker = 'INSTALL_STARTED\n'
    if getattr(args, 'install', False) and result.stdout.startswith(marker):
        try:
            data = json.loads(result.stdout[len(marker):])
            if not result.returncode and isinstance(data, dict) and data.get(
                'reports',
            ):
                return data
        except ValueError:
            pass
        return {
            'login': server.user or 'administrator',
            'installation': args.target,
            'reports': [{'phase': '', 'checks': [(
                'Installation', 'FAIL', 'Installation outcome unknown.',
                'SSH interrupted. Inspect status and run project check '
                'before retrying.',
            )]}],
        }
    if result.returncode:
        raise errors.UserError(
            f'SSH or remote interpreter failed (exit {result.returncode})',
        )
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or not (
        data.get('reports') or args.creds and 'ci_keys' in data
    ):
        raise errors.UserError('Missing host report')
    return data
