"""Accepted Git URL forms shared by local selection and remote checks."""

import re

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
