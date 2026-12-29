"""Guarded provisioning steps included only in the prepare payload."""

import time
from pathlib import Path

PACKAGES = (
    'docker-ce', 'docker-ce-cli', 'containerd.io', 'docker-ce-rootless-extras',
    'docker-compose-plugin', 'docker-buildx-plugin',
)
DOCKER_URL = 'https://download.docker.com/linux/ubuntu'
DOCKER_KEY = Path('/etc/apt/keyrings/docker.asc')
DOCKER_SOURCE = Path('/etc/apt/sources.list.d/docker.sources')


def _check_repository():
    for path in (DOCKER_KEY, DOCKER_SOURCE):
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError(f'Unsafe repository symlink: {path}')
        if path.exists() and not path.is_file():
            raise ValueError(f'Invalid repository file: {path}')
    if DOCKER_SOURCE.exists():
        content = DOCKER_SOURCE.read_text(encoding='ascii')
        if DOCKER_URL not in content:
            raise ValueError(f'Conflicting repository: {DOCKER_SOURCE}')


def _repository(host):
    key, source = DOCKER_KEY, DOCKER_SOURCE
    key.parent.mkdir(mode=0o755, exist_ok=True)
    if not key.exists():
        content = host.run('curl', '-fsSL', DOCKER_URL + '/gpg', required=True)
        if not content.stdout.startswith('-----BEGIN PGP PUBLIC KEY BLOCK'):
            raise ValueError('Unexpected Docker signing key')
        with key.open('x', encoding='ascii') as stream:
            stream.write(content.stdout)
        key.chmod(0o644)
    if not source.exists():
        arch = host.run('dpkg', '--print-architecture', required=True)
        with source.open('x', encoding='ascii') as stream:
            stream.write(
                f'Types: deb\nURIs: {DOCKER_URL}\nSuites: {host.codename}\n'
                f'Components: stable\nArchitectures: {arch.stdout.strip()}\n'
                f'Signed-By: {key}\n',
            )
        source.chmod(0o644)


def _installed(host, packages):
    result = host.run(
        'dpkg-query', '-W', '-f=${db:Status-Status}\n', *packages,
    )
    return (
        result.returncode == 0
        and result.stdout.splitlines() == ['installed'] * len(packages)
    )


def _packages(host):
    def apt(*args):
        host.run('apt-get', *args, required=True, timeout=1200)

    _check_repository()
    host.progress('system packages')
    host.run(
        'systemctl', 'mask', 'docker.service', 'docker.socket', required=True,
    )
    install = (
        '-y', '--no-remove', '--no-install-recommends',
        '-o', 'DPkg::Lock::Timeout=120', 'install',
    )
    dependencies = (
        'ca-certificates', 'git', 'curl', 'util-linux', 'uidmap',
        'dbus-user-session', 'libpam-systemd', 'slirp4netns', 'iptables',
        'fuse-overlayfs', 'python3-venv', 'kmod',
    )
    if not _installed(host, dependencies):
        apt('update', '--error-on=any')
        apt(*install, *dependencies)
    host.progress('Docker packages')
    _repository(host)
    if not _installed(host, PACKAGES):
        apt('update', '--error-on=any')
        apt(*install, '--no-upgrade', *PACKAGES)


def ensure_subids(host):
    for kind in ('uid', 'gid'):
        rows = host.ranges(kind, host.uid)
        if any(own and count >= 65536 for own, _, count in rows):
            continue
        start = 100000
        for _, low, count in sorted(rows, key=lambda row: row[1]):
            if start + 65536 <= low:
                break
            start = max(start, low + count)
        host.run(
            'usermod', f'--add-sub{kind}s', f'{start}-{start + 65535}',
            'deployer', required=True,
        )


def _account(host):
    host.progress('deployment user')
    if not host.account:
        host.run(
            'useradd', '--create-home', '--user-group', '--shell',
            '/bin/bash', 'deployer', required=True,
        )
        # A previously dormant sudoers entry may apply to the new user.
        host.account_checks()
        host.guard(True)
    else:
        if not Path(host.account.pw_dir).exists():
            Path(host.account.pw_dir).mkdir(mode=0o750)
            host.run(
                'chown', 'deployer:deployer', host.account.pw_dir,
                required=True,
            )
        if host.account.pw_shell != '/bin/bash':
            host.run('usermod', '-s', '/bin/bash', 'deployer', required=True)
    password = host.run('passwd', '-S', 'deployer', required=True)
    if password.stdout.split()[1:2] != ['L']:
        host.run('passwd', '-l', 'deployer', required=True)
    host.safe_home(host.uid)
    ensure_subids(host)
    host.progress('authorized_keys')
    host.user(
        'bash', '-ec',
        'umask 077; mkdir -p .ssh; chmod 700 .ssh; '
        'touch .ssh/authorized_keys; chmod 600 .ssh/authorized_keys',
        required=True,
    )
    if not host.installed:
        host.user(
            'bash', '-ec',
            'f=.ssh/authorized_keys; '
            'if [[ -s $f && -n $(tail -c 1 "$f") ]]; then echo >>"$f"; fi; '
            'cat >>"$f"',
            stdin=f'restrict {host.key}\n', required=True,
        )


def _directory(host):
    host.progress('service directory')
    path = host.path
    host.safe_directory(path)
    path.mkdir(mode=0o750, parents=True, exist_ok=True)
    if path.stat().st_uid != host.uid and any(path.iterdir()):
        raise ValueError(f'Nonempty foreign directory: {path}')
    host.run('chown', 'deployer:deployer', str(path), required=True)
    path.chmod(0o750)


def setup_rootless(host):
    host.progress('rootless Docker')
    # Match the rootless setup tool's prerequisite without changing rules.
    version = host.run('iptables', '--version', required=True)
    module = 'ip_tables' if 'legacy' in version.stdout else 'nf_tables'
    if not (Path('/sys/module') / module).exists():
        host.run('modprobe', module, required=True)
    host.run('loginctl', 'enable-linger', 'deployer', required=True)
    host.run('systemctl', 'start', f'user@{host.uid}.service', required=True)

    def docker(*args):
        return host.user('docker', *args, required=True, timeout=120)

    service = Path(host.account.pw_dir) / '.config/systemd/user/docker.service'
    if not service.exists():
        host.user(
            'dockerd-rootless-setuptool.sh', 'install', required=True,
            timeout=180,
        )
    host.user('systemctl', '--user', 'daemon-reload', required=True)
    host.user(
        'systemctl', '--user', 'enable', '--now', 'docker.service',
        required=True, timeout=120,
    )
    context = host.user(
        'docker', 'context', 'inspect', 'rootless',
        '--format', '{{.Endpoints.docker.Host}}',
    )
    socket = f'unix:///run/user/{host.uid}/docker.sock'
    endpoint = f'host={socket}'
    if context.returncode:
        docker('context', 'create', 'rootless', '--docker', endpoint)
    elif context.stdout.strip() != socket:
        docker('context', 'update', 'rootless', '--docker', endpoint)
    docker('context', 'use', 'rootless')
    for _ in range(20):
        if host.user('docker', 'info').returncode == 0:
            return
        time.sleep(1)
    docker('info')


def install_uv(host):
    host.progress('uv and noninteractive PATH')
    if host.has_uv:
        return
    if host.user('.local/bin/uv', '--version').returncode:
        host.user(
            'bash', '-ec',
            'venv=$(mktemp -d); trap \'rm -rf "$venv"\' EXIT; '
            'python3 -m venv "$venv"; '
            '"$venv/bin/pip" install --disable-pip-version-check '
            '--only-binary=:all: --no-deps --prefix "$HOME/.local" uv',
            required=True, timeout=600,
        )
    # Ubuntu Bash returns early in .bashrc for noninteractive SSH.
    host.user(
        'bash', '-ec',
        'umask 077; tmp=$(mktemp .bashrc.XXXXXX); '
        'cat >"$tmp"; if test -f .bashrc; then cat .bashrc >>"$tmp"; fi; '
        'mv "$tmp" .bashrc',
        stdin='export PATH="$HOME/.local/bin:$PATH"\n', required=True,
    )


def provision(host):
    _packages(host)
    _account(host)
    _directory(host)
    setup_rootless(host)
    install_uv(host)
