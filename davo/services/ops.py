"""Server selection and administrative commands."""

import ipaddress
import os
import re
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

import yaml

from davo import errors
from davo.utils import conf


@dataclass(frozen=True)
class Server:  # pylint: disable=too-many-instance-attributes
    name: str
    address: str
    aliases: tuple[str, ...] = ()
    active: bool = True
    user: str | None = None
    port: int | None = None
    key: str | None = None
    profile: str | None = None


@dataclass
class ServerMap:
    path: Path
    servers: list[Server]
    by_alias: dict[str, Server]

    def resolve(self, alias: str) -> Server:
        """Select an active server for any operation."""
        server = self.by_alias.get(alias)
        if server is None:
            raise errors.UserError(
                f"unknown server '{alias}'.\n"
                "Run 'davo ops map list' to see available servers."
            )
        if not server.active:
            raise errors.UserError(f"server '{server.name}' is inactive.")
        return server


def _child(node, name):
    if not isinstance(node, yaml.MappingNode):
        return None
    matches = [value for key, value in node.value if key.value == name]
    if len(matches) > 1:
        raise yaml.YAMLError(f"duplicate configuration key '{name}'")
    return matches[0] if matches else None


def _parse_yaml(text):
    """Catch repeated primary names before PyYAML discards earlier values."""
    loader = yaml.SafeLoader(text)
    try:
        root = loader.get_single_node()
        if root is None:
            return None
        node = _child(_child(root, 'ops'), 'map')
        if isinstance(node, yaml.MappingNode):
            names = set()
            for key, _ in node.value:
                if not isinstance(key, yaml.ScalarNode):
                    raise yaml.YAMLError('Invalid server name')
                if key.value in names:
                    raise yaml.YAMLError(f"duplicate alias '{key.value}'")
                names.add(key.value)
        return loader.construct_document(root)
    finally:
        loader.dispose()


def _declares_map(layer):
    ops = layer.get('ops', {})
    if not isinstance(ops, dict):
        raise errors.UserError('Invalid ops: expected a mapping')
    return 'map' in ops


def _map_config():
    config, user_path, project_path = conf.load_davo_config(
        project_filter=_declares_map,
        parse_yaml=_parse_yaml,
    )
    if not _declares_map(config):
        return user_path, None
    servers = config['ops']['map']
    if not isinstance(servers, dict):
        raise errors.UserError('Invalid ops.map: expected a mapping')
    return project_path or user_path, servers


def _valid_text(value):
    return (
        isinstance(value, str) and bool(value.strip()) and value.isprintable()
    )


def _valid_address(value):
    if not _valid_text(value):
        return False
    if ':' in value or re.fullmatch(r'(?:[0-9]+\.){3}[0-9]+', value):
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return False
        return re.fullmatch(r'[\w.:%-]+', value) is not None
    return all(
        re.fullmatch(r'\w(?:[\w-]*\w)?', label)
        for label in value.removesuffix('.').split('.')
    )


def _parse_server(name, fields):
    if not _valid_text(name):
        raise errors.UserError(f'Invalid ops.map server name: {name!r}')
    label = f'Invalid ops.map.{name}'
    if not isinstance(fields, dict):
        raise errors.UserError(f'{label}: expected a mapping')
    address = fields.get('address')
    if not _valid_address(address):
        raise errors.UserError(f'{label}.address: expected a host or IP')
    aliases = fields.get('aliases', [])
    if not isinstance(aliases, list) or not all(map(_valid_text, aliases)):
        raise errors.UserError(f'{label}.aliases: expected a list of names')
    if not isinstance(fields.get('active', True), bool):
        raise errors.UserError(f'{label}.active: expected a boolean')
    port = fields.get('port')
    if 'port' in fields and (
        not isinstance(port, int)
        or isinstance(port, bool)
        or not 1 <= port <= 65535
    ):
        raise errors.UserError(f'{label}.port: expected an integer 1-65535')
    for field in ('user', 'key'):
        if field in fields and not _valid_text(fields[field]):
            raise errors.UserError(f'{label}.{field}: expected a string')
    if 'profile' in fields and fields['profile'] not in ('deployer', 'proxy'):
        raise errors.UserError(f'{label}.profile: expected deployer or proxy')
    key = fields.get('key')
    return Server(
        name=name,
        profile=fields.get('profile'),
        address=address,
        aliases=tuple(aliases),
        active=fields.get('active', True),
        user=fields.get('user'),
        port=port,
        key=os.path.expanduser(key) if key else None,
    )


def load_server_map() -> ServerMap:
    path, entries = _map_config()
    if entries is None:
        raise errors.UserError(
            "No server map. Run 'davo ops map init' to create one."
        )
    servers = []
    by_alias = {}
    for name, fields in entries.items():
        server = _parse_server(name, fields)
        for alias in (name, *server.aliases):
            if alias in by_alias:
                previous = by_alias[alias].name
                raise errors.UserError(
                    f"duplicate alias '{alias}' for servers "
                    f"'{previous}' and '{name}'."
                )
            by_alias[alias] = server
        servers.append(server)
    servers.sort(key=lambda server: server.name)
    return ServerMap(path, servers, by_alias)


_EXAMPLE = {
    'example': {
        'aliases': ['ex', 'example-server'],
        'address': 'server.example.com',
        'user': 'root',
        'port': 22,
        'key': '~/.ssh/id_ed25519',
        'active': False,
    },
}


def _display_path(path):
    path = Path(path)
    home = Path.home()
    if path.is_relative_to(home):
        return f'~/{path.relative_to(home)}'
    return str(path)


def _insert_example(text):
    """Insert only the new YAML entry so existing comments survive."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    ops = _child(root, 'ops')
    target = ops or root
    template = {'ops': {'map': _EXAMPLE}}
    addition = template['ops'] if ops else template
    expected = conf.deep_merge(yaml.safe_load(text) or {}, template)
    if isinstance(target, yaml.MappingNode) and target.flow_style:
        # Insert inside the opening brace, even for an empty inline map.
        index = text.index('{', target.start_mark.index) + 1
        entry = yaml.safe_dump(
            addition, default_flow_style=True, sort_keys=False, width=1000,
        ).strip()[1:-1]
        if target.value:
            entry += ', '
    else:
        index = target.end_mark.index if target else len(text)
        if target and index < len(text):
            index -= target.end_mark.column
        indent = 0
        if isinstance(target, yaml.MappingNode):
            indent = target.value[0][0].start_mark.column
        block = yaml.safe_dump(
            addition, default_flow_style=None, sort_keys=False,
        )
        entry = textwrap.indent(block, ' ' * indent)
        if index and text[index - 1] != '\n':
            entry = '\n' + entry
    result = text[:index] + entry + text[index:]
    if _parse_yaml(result) != expected:
        raise errors.UserError('Could not preserve the existing configuration')
    return result


def command_map_init():
    path, entries = _map_config()
    if entries is not None:
        print(f'Server map already exists in {_display_path(path)}')
        return

    try:
        text = path.read_text(encoding='utf-8') if path.exists() else ''
        updated = _insert_example(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            temporary = Path(directory) / path.name
            temporary.write_text(updated, encoding='utf-8')
            if path.exists():
                temporary.chmod(path.stat().st_mode)
            temporary.replace(path)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise errors.UserError(f'Could not update {path}: {exc}') from exc
    print(f'Server map created in {_display_path(path)}')
    print('Edit the example entry and set active to true.')


def command_map_list(show_all=False):
    server_map = load_server_map()
    print(f'Config: {_display_path(server_map.path)}\n')
    header = ['Name', 'Aliases', 'Address', 'User', 'Port', 'Key', 'Profile']
    if show_all:
        header.insert(2, 'Active')
    rows = [header]
    for server in server_map.servers:
        if not show_all and not server.active:
            continue
        row = [
            server.name,
            ', '.join(server.aliases) or '-',
            server.address,
            server.user or '-',
            str(server.port or '-'),
            _display_path(server.key) if server.key else '-',
            server.profile or '-',
        ]
        if show_all:
            row.insert(2, 'yes' if server.active else 'no')
        rows.append(row)
    if not server_map.servers:
        print('No servers configured.')
    elif len(rows) == 1:
        print("No active servers. Run 'davo ops map list -a' to see all.")
    else:
        widths = [max(map(len, column)) for column in zip(*rows)]
        for row in rows:
            cells = (cell.ljust(w) for cell, w in zip(row, widths))
            print('  '.join(cells).rstrip())


def command_ssh(alias):
    server_map = load_server_map()
    print(f'Config: {_display_path(server_map.path)}', flush=True)
    server = server_map.resolve(alias)
    args = ['ssh']
    if server.user:
        args.extend(['-l', server.user])
    if server.port:
        args.extend(['-p', str(server.port)])
    if server.key:
        args.extend(['-i', server.key])
    args.extend(['--', server.address])
    try:
        os.execvp('ssh', args)
    except OSError as exc:
        raise errors.UserError(f'Could not start ssh: {exc}') from exc


def _profile_text(text, name, profile):
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    record = _child(_child(_child(root, 'ops'), 'map'), name)
    if not isinstance(record, yaml.MappingNode) or _child(record, 'profile'):
        raise errors.UserError('Server record changed during preparation')
    if record.flow_style:
        index = text.index('{', record.start_mark.index) + 1
        addition = f'profile: {profile}' + (', ' if record.value else '')
    else:
        mark = record.value[0][0].start_mark
        index = mark.index
        newline = '\r\n' if '\r\n' in text else '\n'
        addition = f'profile: {profile}{newline}' + ' ' * mark.column
    updated = text[:index] + addition + text[index:]
    expected = conf.deep_merge(
        _parse_yaml(text), {'ops': {'map': {name: {'profile': profile}}}},
    )
    if _parse_yaml(updated) != expected:
        raise errors.UserError('Could not safely insert the server profile')
    return updated


def remember_profile(server, profile):
    if server.profile:
        return

    def defines_server(layer):
        entries = layer.get('ops', {}).get('map')
        return isinstance(entries, dict) and server.name in entries

    _, shared, project = conf.load_davo_config(project_filter=defines_server)
    path = (project or shared).resolve(strict=True)
    try:
        original = path.read_bytes()
        if load_server_map().resolve(server.name) != server:
            raise errors.UserError('Server changed during preparation')
        updated = _profile_text(original.decode(), server.name, profile)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            temporary = Path(directory) / path.name
            temporary.write_bytes(updated.encode())
            temporary.chmod(path.stat().st_mode)
            if path.read_bytes() != original:
                raise errors.UserError('Configuration changed during update')
            temporary.replace(path)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise errors.UserError(f'Could not save profile in {path}') from exc
