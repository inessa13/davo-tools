"""Noninteractive server diagnostics and deployment setup."""

import sys

from davo import errors
from davo.services import ops

from . import report, transport


def add_commands(commands):
    group = commands.add_parser('host', help='manage deployment hosts')
    actions = group.add_subparsers(required=True)
    for action, help_text in (
        ('check', 'inspect deployment readiness without making changes'),
        ('prepare', 'prepare an Ubuntu LTS host for rootless deployment'),
    ):
        parser = actions.add_parser(action, help=help_text)
        prepare = action == 'prepare'
        parser.set_defaults(func=_run, prepare=prepare, force=False)
        parser.add_argument('alias', help='primary or additional server name')
        parser.add_argument(
            '--path', default='/opt/www',
            help='service path (default /opt/www)',
        )
        parser.add_argument(
            '--public-key', required=prepare, metavar='PATH',
            help='local OpenSSH public key to verify or install',
        )
        if prepare:
            parser.add_argument(
                '--force', action='store_true',
                help='resume safe existing deployment state',
            )


def _run(args):
    try:
        server = ops.load_server_map().resolve(args.alias)
        result = transport.execute(server, args)
        status = report.display(server, args.path, result)
    except (errors.UserError, OSError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        raise SystemExit(2) from exc
    if status:
        raise SystemExit(status)
