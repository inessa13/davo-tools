"""First-use provider SSH verification without external connections."""

import shlex
import subprocess
from pathlib import Path

import pytest

from davo.services.host import checkout
from davo.services.host.applications import Refusal

SSH_HOST = 'ssh.bitbucket.org'
BITBUCKET = 'git@ssh.bitbucket.org:davo/reverse-proxy.git'
GITHUB = 'ssh://git@github.com/inessa13/davo-tools.git'
MISSING = (
    'No ED25519 host key is known for {} and you have requested strict '
    'checking.\nHost key verification failed.\n'
)
FINGERPRINTS = {
    'ssh.bitbucket.org': 'SHA256:ybgmFkzwOSotHTHLJgHO0QN8L0xErw6vd0VhFA9m3SM',
    'github.com': 'SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU',
}


@pytest.fixture(name='hosts')
def _hosts(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    folder = tmp_path / '.ssh'
    folder.mkdir(mode=0o700)
    return folder / 'known_hosts'


def _simulate(monkeypatch, url, *errors):
    # Use real Git URL expansion and OpenSSH known_hosts lookup, but never
    # make a network connection.
    invoke = checkout.invoke
    provider = SSH_HOST if url == BITBUCKET else 'github.com'
    responses = iter(errors)
    calls = []

    def probe(*args, cwd=None, ssh=None):
        if '--exit-code' not in args:
            return invoke(*args, cwd=cwd, ssh=ssh)
        assert args[-2:] == (url, 'HEAD')
        if url.startswith('https:'):
            assert ssh is None
        else:
            assert ssh.endswith(' -v')
        override = ssh if ssh and 'UserKnownHostsFile=' in ssh else None
        calls.append(override)
        if override:
            assert 'StrictHostKeyChecking=yes' in ssh
            assert 'HostKeyAlgorithms=ssh-ed25519' in ssh
            path = next(Path(arg.split('=', 1)[1]) for arg in shlex.split(ssh)
                        if arg.startswith('UserKnownHostsFile='))
            assert path.stat().st_mode & 0o777 == 0o600
            assert path.read_text('ascii').split()[:2] == [
                provider, 'ssh-ed25519',
            ]
            fingerprint = subprocess.run(
                ['ssh-keygen', '-lf', str(path)], capture_output=True,
                check=True, text=True,
            )
            assert fingerprint.stdout.split()[1] == FINGERPRINTS[provider]
        error = next(responses)
        return subprocess.CompletedProcess(args, int(bool(error)), '', error)

    monkeypatch.setattr(checkout, 'invoke', probe)
    return calls


@pytest.mark.parametrize('url', [BITBUCKET, GITHUB])
@pytest.mark.parametrize('existing', [False, True])
def test_verifies_and_remembers_host(hosts, monkeypatch, url, existing):
    provider = SSH_HOST if url == BITBUCKET else 'github.com'
    original = '# keep this comment' if existing else ''
    if existing:
        hosts.write_text(original, 'ascii')
        hosts.chmod(0o640)
    calls = _simulate(monkeypatch, url, MISSING.format(provider), '', '', '')
    checkout.access(url, hosts.parent, prepare=True)
    saved = hosts.read_text('ascii')
    entry = f'{provider} ssh-ed25519 {checkout.HOST_KEYS[provider]}\n'
    assert saved == (original + '\n' if existing else '') + entry
    assert hosts.stat().st_mode & 0o777 == (0o640 if existing else 0o600)
    checkout.access(url, hosts.parent, prepare=True)
    assert [bool(call) for call in calls] == [False, True, False, False]
    assert hosts.read_text('ascii') == saved
    assert list(hosts.parent.iterdir()) == [hosts]


def test_check_only_suggests_prepare(hosts, monkeypatch):
    calls = _simulate(monkeypatch, BITBUCKET, MISSING.format(SSH_HOST))
    with pytest.raises(Refusal, match='project prepare'):
        checkout.access(BITBUCKET, hosts.parent)
    assert calls == [None]
    assert not list(hosts.parent.iterdir())


@pytest.mark.parametrize('error,remedy', [
    ('Permission denied (publickey)', 'host creds'),
    ('REMOTE HOST IDENTIFICATION HAS CHANGED!', 'independently'),
    ('Host key verification failed', 'independently'),
    ('Connection timed out', 'connectivity'),
])
def test_no_trust_on_failure(hosts, monkeypatch, error, remedy):
    calls = _simulate(monkeypatch, BITBUCKET, MISSING.format(SSH_HOST),
                      error + ' private diagnostic')
    with pytest.raises(Refusal, match=remedy) as failure:
        checkout.access(BITBUCKET, hosts.parent, prepare=True)
    assert 'private diagnostic' not in str(failure.value)
    assert len(calls) == 2
    assert not list(hosts.parent.iterdir())


@pytest.mark.parametrize('url,error', [
    (BITBUCKET, 'REMOTE HOST IDENTIFICATION HAS CHANGED!'),
    (BITBUCKET, MISSING.format('other.example')),
    ('https://bitbucket.org/davo/reverse-proxy.git',
     MISSING.format(SSH_HOST)),
])
def test_no_retry_of_changed_or_unrelated_host(hosts, monkeypatch, url, error):
    calls = _simulate(monkeypatch, url, error)
    with pytest.raises(Refusal, match='independently'):
        checkout.access(url, hosts.parent, prepare=True)
    assert calls == [None]
    assert not list(hosts.parent.iterdir())


@pytest.mark.parametrize('kind', ['hashed', 'plain', 'symlink', 'writable'])
def test_preserve_existing_trust(hosts, monkeypatch, kind):
    if kind == 'symlink':
        hosts.symlink_to('absent')
    else:
        hosts.write_text(
            'ssh.bitbucket.org ssh-ed25519 ' + checkout.HOST_KEYS['github.com']
            + '\n', 'ascii',
        )
        if kind == 'hashed':
            subprocess.run(['ssh-keygen', '-H', '-f', str(hosts)],
                           capture_output=True, check=True)
        if kind == 'writable':
            hosts.chmod(0o666)
        contents = hosts.read_bytes()
    calls = _simulate(monkeypatch, BITBUCKET, MISSING.format(SSH_HOST))
    with pytest.raises(Refusal):
        checkout.access(BITBUCKET, hosts.parent, prepare=True)
    assert calls == [None]
    if kind == 'symlink':
        assert hosts.is_symlink() and not hosts.exists()
    else:
        assert contents == hosts.read_bytes()


@pytest.mark.parametrize('trace,expected', [
    ('debug1: Offering public key: path ED25519 SHA256:local explicit\n'
     'git@ssh.bitbucket.org: Permission denied (publickey).',
     'SSH offered SHA256:local'),
    ('debug1: Offering public key: path ED25519 SHA256:other\n'
     'git@ssh.bitbucket.org: Permission denied (publickey).',
     'Could not confirm SSH offered SHA256:local'),
    ('debug1: Server accepts key: path ED25519 SHA256:local\n'
     'Authenticated to ssh.bitbucket.org ([address]:22) using "publickey".\n'
     'remote: Repository not found.',
     'succeeded with SHA256:local. Repository read failed'),
    ('debug1: Authentication succeeded (publickey).\n'
     'remote: You may not have access to this repository.',
     'succeeded. Repository read failed'),
    ('Connection timed out', 'connectivity'),
    ('Host key verification failed', 'independently'),
])
@pytest.mark.parametrize('first', [True, False])
def test_access_diagnostics(hosts, monkeypatch, trace, expected, first):
    banner = ('OpenSSH_9.6p1 Ubuntu, OpenSSL 3.0\n'
              'debug1: Server host key: ssh-ed25519 SHA256:other\n'
              'debug1: authentication methods SECRET\n')
    errors = [banner + trace + '\nSECRET']
    if first:
        errors.insert(0, banner + MISSING.format(SSH_HOST))
    calls = _simulate(monkeypatch, BITBUCKET, *errors)
    with pytest.raises(Refusal) as failure:
        checkout.access(BITBUCKET, hosts.parent, prepare=first,
                        fingerprint='SHA256:local')
    message = str(failure.value)
    assert expected in message
    assert 'SECRET' not in message and 'SHA256:other' not in message
    assert len(calls) == len(errors)
    assert not list(hosts.parent.iterdir())


def test_missing_head_is_not_key_denial(hosts, monkeypatch):
    monkeypatch.setattr(checkout, '_probe', lambda *_:
                        subprocess.CompletedProcess([], 2, '', 'SECRET'))
    with pytest.raises(Refusal, match='default branch') as failure:
        checkout.access(BITBUCKET, hosts.parent, prepare=True)
    assert 'SECRET' not in str(failure.value)


def test_verify_dedicated_endpoint_separately(hosts, monkeypatch):
    legacy = 'bitbucket.org ssh-ed25519 ' + checkout.HOST_KEYS[SSH_HOST]
    hosts.write_text(legacy, 'ascii')
    calls = _simulate(monkeypatch, BITBUCKET, MISSING.format(SSH_HOST), '', '')
    checkout.access('git@bitbucket.org:davo/reverse-proxy.git',
                    hosts.parent, prepare=True)
    assert len(calls) == 3
    assert hosts.read_text('ascii').splitlines() == [legacy, 'ssh.' + legacy]
