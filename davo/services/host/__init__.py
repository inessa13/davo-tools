"""Noninteractive server diagnostics and deployment setup."""

import sys

from davo import errors
from davo.services import ops

from . import report, transport

PATHS = {'deployer': '/opt/www', 'proxy': '/opt/reverse-proxy'}


def _target(parser):
    parser.add_argument('alias', help='primary or additional server name')
    parser.add_argument(
        '-p', '--profile', choices=PATHS,
        help='override ops.map profile (required when absent from map)',
    )


def add_commands(commands):
    group = commands.add_parser('host', help='manage deployment hosts')
    actions = group.add_subparsers(required=True)
    for action, help_text in (
        ('check', 'inspect deployment readiness without making changes'),
        ('prepare', 'prepare rootless deployer or system Docker proxy'),
        ('creds', 'show public SSH keys and CI settings without changes'),
    ):
        parser = actions.add_parser(action, help=help_text)
        prepare = action == 'prepare'
        parser.set_defaults(
            func=_run, prepare=prepare, force=False, public_key=None,
            creds=action == 'creds',
        )
        _target(parser)
        parser.add_argument(
            '--path', help='service path (deployer /opt/www, '
            'proxy /opt/reverse-proxy)',
        )
        if action != 'creds':
            keys = (
                parser.add_mutually_exclusive_group(required=True)
                if prepare else parser
            )
            keys.add_argument(
                '--public-key', metavar='PATH',
                help='local OpenSSH public key to verify or install',
            )
        if prepare:
            keys.add_argument(
                '--generate-key', metavar='PATH',
                help='create a local Ed25519 CI key without a passphrase '
                'at PATH and install PATH.pub (never overwrite either)',
            )
            parser.add_argument(
                '--force', action='store_true',
                help='resume safe setup within the same profile or '
                'transfer a verified running reverse-proxy checkout '
                'from the SSH owner to deployer',
            )


def _run(args):
    try:
        server = ops.load_server_map().resolve(args.alias)
        args.profile = args.profile or server.profile
        if not args.profile:
            raise ValueError(
                f'No profile for {server.name}. Run again with '
                '-p deployer or -p proxy.',
            )
        if args.path is None:
            args.path = PATHS[args.profile]
        result = transport.execute(server, args)
        status = report.display(server, args.path, result, creds=args.creds)
        if args.prepare and not status:
            ops.remember_profile(server, args.profile)
    except (errors.UserError, OSError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        raise SystemExit(2) from exc
    if status:
        raise SystemExit(status)
