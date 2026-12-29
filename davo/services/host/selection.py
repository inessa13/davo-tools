"""Resolve a single supported project target before SSH starts."""

import re

from davo.utils import conf

from .repositories import repository_identity

TARGETS = {
    'harn': ('staging',),
    'personal_site': ('staging',),
    'ws2': ('public-site', 'ru1', 'ru2'),
    'reverse-proxy': ('staging',),
}


def select(project, environment, profile):
    config, shared, local = conf.load_davo_config(
        project_filter=lambda layer: 'projects' in layer.get('ops', {}),
    )
    label = f'{local or shared} ops.projects.{project}'
    projects = config.get('ops', {}).get('projects')
    record = projects.get(project) if isinstance(projects, dict) else None
    if not isinstance(record, dict) or project not in TARGETS:
        raise ValueError(f'{label}: missing or unsupported project')
    expected = 'proxy' if project == 'reverse-proxy' else 'deployer'
    if profile != expected or record.get('profile') != profile:
        raise ValueError(f'{label}: project and host must use {expected}')
    repository = record.get('repository')
    provider = 'github.com' if project == 'harn' else 'bitbucket.org'
    identity = repository_identity(repository)
    if not identity or identity[0] != provider or (
        identity[1].split('/')[1] != project
    ):
        raise ValueError(f'{label}: invalid {provider} repository URL')
    environments = record.get('environments')
    if not isinstance(environments, dict):
        raise ValueError(f'{label}: expected environments mapping')
    active = {}
    for name, target in environments.items():
        if name not in TARGETS[project] or not isinstance(target, dict):
            raise ValueError(f'{label}: invalid environment')
        enabled = target.get('active', True)
        path = target.get('path')
        if not isinstance(enabled, bool) or (name == 'ru2' and enabled):
            raise ValueError(f'{label}.{name}: invalid active flag')
        if not isinstance(path, str) or not re.fullmatch(
            r'/(?:opt|srv|mnt|data|var/www)(?:/[\w][\w.-]*)+', path, re.ASCII,
        ):
            raise ValueError(f'{label}.{name}: unsafe checkout path')
        if enabled:
            active[name] = path
    if environment is None and len(active) == 1:
        environment = next(iter(active))
    if environment not in active:
        raise ValueError(f'{label}: specify an active --environment')
    return {
        'name': project, 'environment': environment, 'profile': profile,
        'repository': repository, 'path': active[environment],
    }


# Configuration selects a registered target. Only code grants root execution.
INSTALLERS = {
    'reverse-proxy': ('proxy', 'staging', '/opt/reverse-proxy',
                      ('bitbucket.org', 'davo/reverse-proxy')),
}


def authorize_install(target):
    identity = repository_identity(target['repository'])
    if INSTALLERS.get(target['name']) != (
        target['profile'], target['environment'], target['path'], identity,
    ):
        raise ValueError('Unsupported project installation target')
    target['repository'] = f'git@ssh.bitbucket.org:{identity[1]}.git'
