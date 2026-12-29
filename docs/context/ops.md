# Server operations

The `ops` group in [the CLI](../../davo/cli.py) delegates to
[the server service](../../davo/services/ops.py). Its CLI handler converts
user errors into a nonzero exit status.

The [configuration loader](../../davo/utils/conf.py) resolves relative paths
before merging. The service tracks the closest file declaring `ops.map`.
Initialization uses the shared file only, checks that inserting the example
preserves existing YAML values, then replaces the file atomically.

`load_server_map()` checks all names before listing active servers.
`ServerMap.resolve()` checks activity for both primary and additional names.
Project files can change the destination or disable an inherited server.
See [usage](../../README.md#server-operations) and
[command tests](../../tests/services/test_ops.py).

`command_ssh()` prints and flushes the source path before replacing the
process with the system SSH client. It passes arguments directly and leaves
standard streams and host verification under SSH control.

## Deployment hosts

Start with a dedicated Ubuntu 22.04, 24.04 or 26.04 LTS server running
systemd and OpenSSH with Python 3.6+ at `/usr/bin/python3`. Check the effective
map with `davo ops map list` from a trusted working directory. Use the real
CI address and set the port in the map when it differs from 22. Verify the
server key against an independent source before trusting it locally. Use
a local SSH agent or an administrative identity that works in batch mode.
The local commands need OpenSSH's `ssh` and `ssh-keygen`.

```bash
davo ops host check ws-public
davo ops host prepare ws-public --public-key ~/.ssh/ws-public-deploy.pub
davo ops host check ws-public --public-key ~/.ssh/ws-public-deploy.pub
davo ops host prepare ws-public --public-key ~/.ssh/ws-public-deploy.pub --force
```

Use `--path` consistently for a custom directory. Choose an absolute service
directory below `/opt`, `/srv`, `/mnt`, `/data` or `/var/www` with root-owned parents that
only root can write. Avoid symlinks, whitespace and shell metacharacters.
Use a dedicated CI key pair. Pass one public key without options.
Keep the private half in the CI secret store.

### Interpret the report

The [host commands](../../davo/services/host/) send Python over verified
SSH. Check runs only the probes. Prepare runs those probes before and after
setup. Each section lists confirmed settings (`OK`), problems (`FAIL`),
advisories (`WARN`) and unavailable checks with reasons (`SKIP`).
Without a public key, check examines existing entries and restrictions.
With one, it also compares SHA256 fingerprints, ignoring comments.

In a terminal, both commands use bold headings and colour the status
labels, summary counts and readiness message. Set `NO_COLOR` to disable
formatting. Files and pipes always receive plain text.

Both commands check the remote system interpreter before loading the host
script. The System section reports `FAIL` below 3.6 and stops even with
`--force`. Python 3.6–3.8 gets `WARN` with a recommendation to upgrade.
Python 3.9 and later get `OK`. Neither command upgrades Python. With a
compatible interpreter, unsupported Ubuntu releases still get all accessible
checks. Preparation remains limited to the LTS releases listed above.

| Exit | Meaning |
| --- | --- |
| 0 | All mandatory checks passed, possibly with warnings. |
| 1 | Python is below 3.6, preparation stopped, a check failed or readiness remains unconfirmed. An unprivileged deployer can inspect its tools but cannot confirm sudo policy. |
| 2 | Invalid arguments, key or map, SSH failure or unavailable remote Python. |

Use root or a passwordless sudo administrator for a full report. Follow
the recommendations and investigate the named stage on failure. Recheck
the host before retrying. No rollback deletes deployment data.

### What changes

Preparation installs system dependencies and masks both system Docker
units before installing [Docker's Ubuntu packages](https://docs.docker.com/engine/install/ubuntu/).
It creates a Bash user with a locked password, a private home and
`restrict` in authorized_keys. [OpenSSH restrictions](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT)
disable PTY and forwarding. The key can still execute commands as deployer.
The service directory belongs to `deployer:deployer` with mode `0750`.

[Rootless Docker](https://docs.docker.com/engine/security/rootless/) runs
under the deployer user manager with linger, subordinate IDs, a persistent
rootless context, Compose with wait timeout support and Buildx.
The installer uses a temporary virtual environment to install
[uv](https://docs.astral.sh/uv/getting-started/installation/) from PyPI
as deployer. It places the local bin directory on PATH before Ubuntu's
noninteractive Bash return. Allow outbound access to Ubuntu repositories,
download.docker.com and PyPI. Preparation loads the iptables kernel module if needed. It
does not alter host firewall rules or sysctl values. After a reboot, wait for
the user service to finish starting before checking readiness.

Existing system tools alone are fine. An existing account, its tools or
the destination require explicit `--force`. A retry keeps working uv,
existing restricted keys, service files, containers and volumes. It can
transfer an empty foreign directory. Even with force, stop for active
system Docker, elevated deployer privileges, unsafe paths or a nonempty
foreign directory. Review unsafe existing keys manually. No recursive
ownership change is performed.

### CI handoff

Copy the reported `DEPLOY_HOST`, `DEPLOY_USER` and `DEPLOY_PATH` after a
successful check. The host public key is read over authenticated SSH.
For port 22 the line starts with the address. Other ports use
`[address]:port`. The base64 form encodes the same line with a trailing
newline. Both current project pipelines assume port 22. Adjust the
pipeline's SSH arguments, host lookup and firewall rules separately
before using a different port.

- **harn** uses `--path /opt/harn/harn`. Provide separate Git read access,
  the checkout, `.env` and writable workspaces. Set `HARN_DOCKER_SOCKET`
  in `.env` to the reported absolute socket path, for example
  `/run/user/1001/docker.sock`. GitHub Actions takes the plain line in
  `DEPLOY_KNOWN_HOSTS` and the private credential in `DEPLOY_SSH_KEY`.
- **ws2/public-site** uses a clean checkout with read access to Bitbucket.
  Run `git config --local deployment.target davo/ws2:public-site` there.
  Supply `deploy/env/public.env` and use `deploy/compose/public.yml`.
  Verify the Compose project name, running PostgreSQL and Redis services,
  mounted volumes and restored data before deployment. Bitbucket takes
  `DEPLOY_KNOWN_HOSTS_B64` and a separately managed `DEPLOY_SSH_KEY_B64`.

### ws2 networking

Handle port 80 and nginx ACLs separately. Host preparation leaves network
policy unchanged. Prefer a reviewed ingress setup. If rootless Docker
must bind 80 directly, an administrator can grant
`CAP_NET_BIND_SERVICE` to the installed rootlesskit executable with
`sudo setcap cap_net_bind_service=ep "$(command -v rootlesskit)"`.
Review who can execute it and recheck after upgrades. Restart the user
service during planned maintenance. See [Docker's privileged port options](https://docs.docker.com/engine/security/rootless/tips/#exposing-privileged-ports).

For source IP propagation, check the installed RootlessKit version.
With the builtin port driver on RootlessKit 3 or later, merge
`"userland-proxy": false` into deployer's `~/.config/docker/daemon.json`.
For older versions use `systemctl --user edit docker` as deployer and
set both drivers in the override.

```ini
[Service]
Environment="DOCKERD_ROOTLESS_ROOTLESSKIT_NET=slirp4netns"
Environment="DOCKERD_ROOTLESS_ROOTLESSKIT_PORT_DRIVER=slirp4netns"
```

Restart with `systemctl --user restart docker` and verify nginx's
`$remote_addr` from known allowed and denied external addresses. Confirm
both ACL outcomes before cutover. See [Docker's source IP guidance](https://docs.docker.com/engine/security/rootless/troubleshoot/#docker-run--p-does-not-propagate-source-ip-addresses).

### Move CI from an administrator

1. Prepare a separate host and confirm readiness with the dedicated key.
2. Arrange Git credentials, clone the project, transfer configuration and
   restore data. Verify volumes, ownership, application health and backups.
3. Test noninteractive SSH as deployer with `docker info`,
   `docker compose version`, `docker buildx version` and `uv --version`.
4. Switch the CI destination, pinned host key and deployment credential.
   Verify the deployed revision, services, data and routes.
5. Revoke the old CI administrative access after successful verification.

Checkout, migration, pipeline secret changes and traffic switching are
operator tasks outside these commands.
