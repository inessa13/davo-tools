"""Accepted Git URL forms shared by local selection and remote checks."""

import re

# Reviewed against https://bitbucket.org/site/ssh and GitHub's published
# SSH fingerprints. Rotation requires a reviewed update, never a scan.
HOST_KEYS = {
    'ssh.bitbucket.org': (
        'AAAAC3NzaC1lZDI1NTE5AAAAIIazEu89wgQZ4bqs3d63QSMzYVa0MuJ2e2gKTKqu+UUO'
    ),
    'github.com': (
        'AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'
    ),
}

BITBUCKET_PREFIX = (
    r'(?:git@(?:ssh\.)?bitbucket\.org:|ssh://git@(?:ssh\.)?bitbucket\.org/'
    r'|https://bitbucket\.org/)'
)
GITHUB_PREFIX = r'(?:git@github\.com:|(?:ssh://git@|https://)github\.com/)'


def repository_url(url):
    """Change only Bitbucket Cloud's legacy SSH hostname."""
    if url.startswith(('git@bitbucket.org:', 'ssh://git@bitbucket.org/')):
        return url.replace('@bitbucket.org', '@ssh.bitbucket.org', 1)
    return url


def repository_identity(url):
    """Keep repository identity independent of its access protocol."""
    if isinstance(url, str):
        for host, prefix in (('bitbucket.org', BITBUCKET_PREFIX),
                             ('github.com', GITHUB_PREFIX)):
            match = re.fullmatch(prefix + r'([\w-]+/[\w.-]+)', url, re.ASCII)
            if match:
                return host, re.sub(r'\.git$', '', match[1])
    return None
