"""Accepted Git URL forms shared by local selection and remote checks."""

BITBUCKET_PREFIX = (
    r'(?:git@(?:ssh\.)?bitbucket\.org:|ssh://git@(?:ssh\.)?bitbucket\.org/'
    r'|https://bitbucket\.org/)'
)
GITHUB_PREFIX = r'(?:git@github\.com:|(?:ssh://git@|https://)github\.com/)'
