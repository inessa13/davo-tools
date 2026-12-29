"""Check host boundaries before passing work to the checkout owner."""

import json
import sys
from pathlib import Path

from .proxy import ENGINE, PENDING, handler_ready, handler_revision
from .remote import Host
from .runtime import PROFILE, run


def _volumes(host, names):
    listing = run(*ENGINE, 'volume', 'ls', '-q')
    existing = set(listing.stdout.split())
    installed = run(
        *ENGINE, 'ps', '-aq', '--filter',
        'label=com.docker.compose.project=' + host.path.name,
    )
    valid = bool(names) and not listing.returncode and not installed.returncode
    for name in names:
        if name not in existing:
            valid &= not installed.stdout.strip() and not existing & set(names)
            continue
        volume = run(*ENGINE, 'volume', 'inspect', name)
        if volume.returncode:
            return False
        info = json.loads(volume.stdout)[0]
        labels = info.get('Labels') or {}
        valid &= (
            labels.get('com.docker.compose.project') == host.path.name
            and info['Driver'] == 'local' and not info.get('Options')
        )
    return valid


def project_report(target, prepare, worker):
    checks = []
    data = {'login': sys.argv[1], 'project': True,
            'reports': [{'phase': target['environment'], 'checks': checks}]}
    path = Path(target['path'])
    try:
        if PROFILE.is_symlink():
            raise ValueError('Invalid profile marker')
        base = path
        if PROFILE.is_file():
            _, _, recorded = PROFILE.read_text('ascii').strip().partition('\n')
            if recorded:
                base = Path(recorded)
        if base != path and (base not in path.parents
                             or target['profile'] == 'proxy'):
            raise ValueError('Checkout outside the prepared service directory')
        host = Host(base, None, target['profile'])
        checks.extend(host.inspect('')['checks'])
        host.guard(True)
        if not host.can_probe() or not base.is_dir():
            raise ValueError('Prepare the host first')
        if prepare and any(c[1] in ('FAIL', 'SKIP') for c in checks):
            raise ValueError('Host prerequisites incomplete')
        if host.proxy and not target.get('install_probe'):
            target['caddy_sources'] = host.caddy_sources
            target['verified_handler'] = handler_ready(host)
        target['base'] = str(base)
        target['git_fingerprint'] = host.git_fingerprint
        source = worker + f'\ncheckout_main({target!r}, {prepare!r})\n'
        result = host.user('/usr/bin/python3', '-I', '-', stdin=source,
                           timeout=600)
        if result.returncode:
            raise ValueError('Cannot inspect checkout as deployer')
        report = json.loads(result.stdout)
        checks.extend(report['checks'])
        if host.proxy and not target.get('install_probe'):
            host.group = 'Application'
            if report['volumes']:
                host.check(_volumes(host, report['volumes']), 'Caddy volumes',
                           'Verify Caddy volume definitions and ownership.')
            else:
                host.skip('Caddy volumes', 'Verify Compose volumes first.')
            checks.append(host.checks[-1])
            ready = (
                target['verified_handler']
                and all(c[1] not in ('FAIL', 'SKIP') for c in checks)
                and handler_revision(host)
            )
            if ready:
                data['revision'] = ready
            checks.append(('Application', 'OK' if ready else 'FAIL',
                           'Verified reverse-proxy v1' if ready else PENDING,
                           '' if ready else PENDING))
    except (OSError, ValueError, RuntimeError, KeyError, IndexError):
        checks.append(('Preparation', 'FAIL', 'Host or checkout unavailable',
                       'Review host profile, service path and owner access.'))
        checks.append(('Application', 'SKIP', 'Requires safe host access', ''))
    return data


def project_main(target, prepare, worker):
    print(json.dumps(project_report(target, prepare, worker)))
