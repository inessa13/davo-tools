"""Read-only application probes and exclusive scaffolding as deployer."""

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .caddy import CADDY_VARIANTS, CADDYFILE, caddy_bind

LAYOUT = {
    'harn': ('.env', '.env.example', 'compose.yaml'),
    'personal_site': ('deploy/env/prod.env', 'deploy/env/prod.example',
                      'deploy/compose/prod.yml'),
    'public-site': ('deploy/env/public.env', 'deploy/env/public.example',
                    'deploy/compose/public.yml'),
    'ru1': ('deploy/env/game.env', 'deploy/env/game.example',
            'deploy/compose/game.yml'),
    'reverse-proxy': (None, None, 'compose.yaml'),
}


class Refusal(ValueError):
    """Only static messages and reviewed identifiers may cross SSH."""


def fields(path):
    values = {}
    for line in path.read_text('utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = re.fullmatch(
            r'\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)', line, re.ASCII,
        )
        if not match or match[1] in values:
            raise Refusal('Review invalid or duplicate environment fields.')
        values[match[1]] = match[2].split(' #', 1)[0].strip().strip('"\'')
    return values


def template(values):
    for key, value in values.items():
        safe = (
            key in ('DEBUG', 'PORT', 'TZ', 'COMPOSE_PROJECT_NAME')
            and re.fullmatch(r'[\w./+-]+', value, re.ASCII)
        )
        yield key + '=' + (value if safe else '') + '\n'


def sqlite_ok(database):
    if not database.exists():
        return True
    if not database.stat().st_size or any(
        Path(str(database) + suffix).exists()
        for suffix in ('-wal', '-journal')
    ):
        return False
    try:
        uri = database.as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            return connection.execute('PRAGMA quick_check').fetchall() == [
                ('ok',),
            ]
    except sqlite3.Error:
        return False


def compose_caddy_bind(config, root):
    service = config['services'].get('caddy', {})
    binds = [v for v in service.get('volumes', []) if v['type'] == 'bind']
    if len(binds) != 1 or not binds[0].get('read_only'):
        return None
    return caddy_bind(root, binds[0]['source'], binds[0]['target'])


def caddy_layout(config, root):
    service = config['services'].get('caddy', {})
    if config.get('name') != root.name:
        return []
    volumes = {}
    for mount in service.get('volumes', []):
        if mount['type'] == 'volume':
            record = config.get('volumes', {}).get(mount.get('source'))
            if not record or not record.get('name'):
                return []
            if (record.get('external') or record.get('driver_opts')
                    or record.get('driver', 'local') != 'local'):
                return []
            volumes[mount['target']] = record['name']
    if not {'/data', '/config'}.issubset(volumes):
        return []
    names = [volumes['/data'], volumes['/config']]
    if names[0] == names[1] or not all(
        re.fullmatch(r'[a-zA-Z0-9][\w.-]*', name) for name in names
    ):
        return []
    return names


class Application:
    def __init__(self, checkout, invoke, guarded, git):
        self.job = checkout
        self.root = checkout.path
        self.invoke = invoke
        self.guarded = guarded
        self.git = git
        self.ready = checkout.application
        self.compose = []

    def safe(self, path, directory=False):
        if '..' in path.parts or self.root not in path.parents:
            raise Refusal('Review mount path outside the checkout.')
        for parent in path.parents:
            if parent == self.root:
                break
            self.guarded(parent)
        return self.guarded(path, directory)

    def directory(self, path):
        if not self.safe(path, True) and self.job.prepare:
            path.mkdir(mode=0o750, parents=True)
        exists = self.safe(path, True) and os.access(str(path), os.W_OK)
        self.job.check(exists, 'Writable application directory',
                       'Supply safe writable storage or run project prepare.')
        return exists

    def environment(self, env, example):
        if not self.safe(example):
            raise Refusal('Missing environment example in the checkout.')
        required = fields(example)
        relative = str(env.relative_to(self.root))
        if self.git(self.root, 'ls-files', '--', relative):
            raise Refusal('Refusing a tracked environment file.')
        if not self.safe(env) and self.job.prepare:
            self.git(self.root, 'check-ignore', '--', relative)
            fd = os.open(str(env), os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                stream.writelines(template(required))
        exists = self.safe(env) and not env.stat().st_mode & 0o077
        self.job.check(exists, 'Private ' + relative,
                       'Use an owner-only env file or run project prepare.')
        if not exists:
            return None
        values = fields(env)
        missing = [key for key in required if not values.get(key)]
        self.ready(
            bool(required) and not missing, 'Required environment fields',
            'Review empty fields in ' + relative + ' ' + ', '.join(missing),
        )
        return values

    def config(self, file, env):
        if not self.safe(file):
            raise Refusal('Missing Compose file')
        self.compose = ['docker', 'compose', '-f', str(file)]
        if env:
            self.compose.extend(['--env-file', str(env)])
        result = self.invoke(*self.compose, 'config', '--format', 'json',
                             cwd=self.root)
        self.ready(not result.returncode, 'Compose configuration',
                   'Review Compose and env locally. Output suppressed.')
        if result.returncode:
            return None
        return json.loads(result.stdout)

    def harn(self, values, mounts):
        socket = Path('/run/user/%d/docker.sock' % os.getuid())
        valid = values.get('HARN_DOCKER_SOCKET') == str(socket)
        self.ready(valid and socket.is_socket()
                   and os.access(str(socket), os.W_OK), 'Rootless socket',
                   'Set HARN_DOCKER_SOCKET to the reported deployer socket.')
        workspaces = [p for role, p in mounts if 'workspace' in role]
        configured = values.get('HARN_WORKSPACE_ROOT')
        if configured:
            workspaces.append(self.root / configured)
        self.ready(bool(workspaces) and all(
            self.directory(p) for p in workspaces
        ), 'Workspace access')
        stores = [
            p for role, p in mounts if 'data' in role or 'sqlite' in role
        ]
        configured = values.get('HARN_SQLITE_PATH')
        database = self.root / configured if configured else None
        if not database and stores:
            storage = stores[0]
            if storage.suffix in ('.db', '.sqlite', '.sqlite3'):
                database = storage
            elif self.directory(storage):
                files = [p for p in storage.iterdir()
                         if p.suffix in ('.db', '.sqlite', '.sqlite3')]
                if len(files) <= 1:
                    database = files[0] if files else storage / 'harn.sqlite3'
        ok = False
        if database and (database.parent == self.root
                         or self.directory(database.parent)):
            self.safe(database)
            ok = sqlite_ok(database)
        self.ready(ok, 'SQLite storage and integrity',
                   'Review SQLite path, permissions and database integrity.')

    def personal(self, mounts):
        for name in ('mysql', 'upload', 'media', 'archive', 'thumb'):
            paths = [p for role, p in mounts if name in role]
            valid = bool(paths)
            for path in paths:
                valid &= self.directory(path)
                if name == 'mysql':
                    valid &= (path / 'mysql').is_dir()
            self.ready(valid, name + ' storage',
                       'Check MySQL data and all configured file mounts.')

    def running(self, config, role):
        services = [
            (name, service) for name, service in config['services'].items()
            if role in (name + ' ' + service.get('image', '')).lower()
        ]
        if len(services) != 1:
            return None
        name, service = services[0]
        result = self.invoke(*self.compose, 'ps', '-q', name, cwd=self.root)
        if result.returncode or not re.fullmatch('[0-9a-f]{12,64}',
                                                 result.stdout.strip()):
            return None
        info = self.invoke('docker', 'inspect', result.stdout.strip())
        if info.returncode:
            return None
        details = json.loads(info.stdout)[0]
        expected = {
            config['volumes'][m['source']]['name']
            for m in service.get('volumes', []) if m['type'] == 'volume'
        }
        mounted = {m.get('Name') for m in details['Mounts']
                   if m['Type'] == 'volume' and m.get('RW')}
        if details['State']['Running'] and expected and expected <= mounted:
            return name
        return None

    def ws2(self, config, values, mounts, game):
        hosts = values.get('ALLOWED_HOSTS') or values.get(
            'DJANGO_ALLOWED_HOSTS',
        )
        self.ready(bool(hosts and '*' not in hosts), 'Explicit allowed hosts')
        postgres = self.running(config, 'postgres')
        redis = self.running(config, 'redis')
        self.ready(bool(postgres), 'Running PostgreSQL with expected volumes')
        self.ready(bool(redis), 'Running Redis with expected volumes')

        def query(sql):
            if not postgres:
                return ''
            result = self.invoke(
                *self.compose, 'exec', '-T', postgres, 'sh', '-ec',
                'exec psql -XAtw -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" '
                '-d "$POSTGRES_DB" -c "$1"', 'sh',
                'SET default_transaction_read_only=on; ' + sql, cwd=self.root,
            )
            return result.stdout.strip() if not result.returncode else ''

        files = self.git(self.root, 'ls-files', '*/migrations/*.py')
        expected = {
            p.split('/')[-3] + ':' + Path(p).stem for p in files.splitlines()
            if re.search(r'/migrations/\d+[^/]*\.py$', p)
        }
        applied = query("SELECT app||':'||name FROM django_migrations")
        self.ready(bool(expected) and expected <= set(applied.splitlines()),
                   'Database migrations', 'Review schema compatibility.')
        if game:
            media = [p for role, p in mounts if 'media' in role]
            self.ready(bool(media) and all(
                self.directory(p) and any(p.iterdir()) for p in media
            ), 'Game media populated')
            world = query('SELECT 1 FROM game_world LIMIT 1')
            self.ready(world.splitlines()[-1:] == ['1'], 'World data present',
                       'Verify game world data manually.')

    def layout(self):
        target = self.job.target
        name = target['name']
        if name == 'ws2':
            name = target['environment']
        return (name, *LAYOUT[name])

    def preflight(self):
        name, env, example, file = self.layout()
        self.safe(self.root / file)
        if name == 'reverse-proxy':
            for filename in (CADDYFILE, *CADDY_VARIANTS):
                self.safe(self.root / filename)
        if env:
            self.safe(self.root / example)
            self.safe(self.root / env)
            if self.git(self.root, 'ls-files', '--', env):
                raise Refusal('Refusing a tracked environment file.')

    def caddy_syntax(self, source):
        if not source:
            self.ready(False, 'Expected a read-only Caddyfile mount')
            return
        caddy = self.root / (CADDYFILE if source == 'conf' else source)
        if not self.safe(caddy):
            self.ready(False, 'Missing ' + str(caddy.relative_to(self.root)))
            return
        result = self.invoke(
            'caddy', 'adapt', '--adapter', 'caddyfile',
            '--config', str(caddy), cwd=self.root,
        )
        if result.returncode == 127:
            if (source == CADDYFILE and self.job.target.get('verified_handler')
                    and self.job.target.get('caddy_sources') == [source]):
                self.ready(True, 'Caddyfile verified by active v1 handler')
                return
            self.job.checks.append((
                'Application', 'SKIP', 'Caddyfile syntax — CLI unavailable',
                'Verify that deployer can run caddy adapt on the host.',
            ))
            return
        self.ready(not result.returncode, 'Caddyfile syntax',
                   'Review the selected file with caddy adapt.')

    def proxy(self, config):
        source = compose_caddy_bind(config, self.root)
        live = self.job.target.get('caddy_sources')
        if live:
            self.ready(bool(source) and live == [source],
                       'Running Caddy mount matches Compose',
                       'Review the active Caddy configuration before '
                       'a separate deployment. Keep Caddy running.')
        self.caddy_syntax(source)
        service = config['services'].get('caddy', {})
        ports = {
            (str(p.get('target')), str(p.get('published')), p.get('protocol'))
            for p in service.get('ports', []) if not p.get('host_ip')
        }
        for port, protocol in (('80', 'tcp'), ('443', 'tcp'), ('443', 'udp')):
            self.ready((port, port, protocol) in ports,
                       f'Compose publishes {port}/{protocol}',
                       'Review Caddy port mappings before deployment.')
        self.job.volumes = caddy_layout(config, self.root)
        self.ready(bool(self.job.volumes), 'Caddy named volume definitions',
                   'Verify the Compose project name, /data and /config.')

    def inspect(self):
        name, env, example, file = self.layout()
        values = {}
        if env:
            env = self.root / env
            values = self.environment(env, self.root / example)
            if values is None:
                self.job.checks.append(('Application', 'SKIP',
                                        'Compose requires a private env', ''))
                return
        config = self.config(self.root / file, env)
        if not config:
            return
        if name == 'reverse-proxy':
            self.proxy(config)
            return
        mounts = [
            ((m['target'] + ' ' + m['source']).lower(), Path(m['source']))
            for service in config['services'].values()
            for m in service.get('volumes', []) if m['type'] == 'bind'
        ]
        if name == 'harn':
            self.harn(values, mounts)
        elif name == 'personal_site':
            self.personal(mounts)
        else:
            self.ws2(config, values, mounts, name == 'ru1')
