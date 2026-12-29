"""Shared primitives for isolated SSH payloads on Python 3.6+."""

import os
import re
import subprocess
import sys
from pathlib import Path

USER = 'deployer'
HOME = Path('/home/deployer')
KEYS = HOME / '.ssh/authorized_keys'
PROFILE = Path('/etc/davo-host-profile')
GIT_KEY = HOME / '.ssh/id_ed25519'
CI = 'proxy-ci'
CI_HOME = Path('/home/proxy-ci')
CI_KEYS = CI_HOME / '.ssh/authorized_keys'
CI_OPTIONS = 'restrict,command="/bin/false"'
SYSTEM_PATH = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'


def run(*command, account=None, stdin='', timeout=30, required=False):
    """Run user tools with a clean environment and dropped privileges."""
    env = {
        'PATH': SYSTEM_PATH, 'LC_ALL': 'C',
        'DEBIAN_FRONTEND': 'noninteractive',
    }
    credentials = {}
    cwd = '/'
    if account:
        uid = account.pw_uid
        runtime = f'/run/user/{uid}'
        cwd = account.pw_dir
        name = getattr(account, 'pw_name', USER)
        env.update(
            HOME=cwd, USER=name, LOGNAME=name, SHELL='/bin/bash',
            XDG_RUNTIME_DIR=runtime,
            DBUS_SESSION_BUS_ADDRESS=f'unix:path={runtime}/bus',
        )
        if os.geteuid() == 0:
            gid = account.pw_gid
            groups = os.getgrouplist(name, gid)
            if sys.version_info >= (3, 9):
                credentials = {
                    'user': uid, 'group': gid, 'extra_groups': groups,
                }
            else:
                command = (
                    '/usr/bin/setpriv', f'--reuid={uid}', f'--regid={gid}',
                    '--groups=' + ','.join(map(str, groups)), '--', *command,
                )
    try:
        result = subprocess.run(
            command, input=stdin, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding='utf-8',
            check=False, env=env, cwd=cwd, timeout=timeout, errors='replace',
            **credentials,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        result = subprocess.CompletedProcess(command, 127, '', str(exc))
    if required and result.returncode:
        detail = '\n'.join(
            text.strip() for text in (result.stderr, result.stdout) if text
        )
        raise RuntimeError(
            f'{command[0]} exited {result.returncode}: {detail[-800:]}',
        )
    return result


def sudo_denied(result, name=USER):
    # Ubuntu sudo can exit 0 even when listing an empty policy as root.
    output = (result.stdout + result.stderr).strip()
    return result.returncode in (0, 1) and bool(re.fullmatch(
        rf'User {name} is not allowed to run sudo on [^\s]+', output,
    ))
