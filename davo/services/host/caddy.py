"""Recognized read-only Caddy configuration sources in both SSH workers."""

CADDYFILE = 'conf/Caddyfile'
CADDY_VARIANTS = ('conf/Caddyfile.full', 'conf/Caddyfile.ps')


def caddy_bind(root, source, destination):
    """Return only a recognized checkout-relative source for this target."""
    if destination == '/etc/caddy' and source == str(root / 'conf'):
        return 'conf'
    if destination == '/etc/caddy/Caddyfile':
        for name in (CADDYFILE, *CADDY_VARIANTS):
            if source == str(root / name):
                return name
    return None
