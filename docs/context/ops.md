# Server operations

Use [the example YAML](../../davo-tools.example.yaml) to define servers in
`ops.map` and checkouts in `ops.projects`. Run `davo ops map list` from a
trusted directory before making changes. A [local override](../../README.md#server-operations)
can redirect an alias or disable a server.

## Deployment hosts

Use Ubuntu 22.04, 24.04 or 26.04 LTS with systemd, OpenSSH and Python 3.6+
at `/usr/bin/python3` (3.9+ recommended). Verify the SSH host fingerprint
independently. Use a noninteractive login with root or passwordless sudo.

| Profile | Default path | Docker and tools | CI user | Public ports |
| --- | --- | --- | --- | --- |
| `deployer` | `/opt/www` | Rootless Docker, Compose, Buildx, uv | `deployer` | Unchanged |
| `proxy` | `/opt/reverse-proxy` | System Docker, Compose, `userland-proxy=false` | `proxy-ci` | TCP 80/443, UDP 443 |

`-p` or `--profile` takes precedence over the map. There is no default.
Successful preparation saves a missing profile under the primary name in
the defining YAML file. Even `--force` cannot switch a configured host.
For a custom `--path`, use an absolute path under `/opt`, `/srv`, `/mnt`,
`/data` or `/var/www` with root-owned parents writable only by root.

```bash
davo ops host check proxy -p proxy
davo ops host prepare proxy -p proxy --generate-key ~/.ssh/proxy-deploy
davo ops host check proxy --public-key ~/.ssh/proxy-deploy.pub
davo ops host creds proxy
```

For an existing key or a retry, replace `--generate-key` with
`--public-key ~/.ssh/proxy-deploy.pub`. Generation creates a local Ed25519
pair before SSH starts. Protect the passphrase-free private file (0600).
Neither file can be overwritten, even with `--force`.

On a deployer host, review existing accounts, tools and paths before
retrying with `--force`. Active system Docker, elevated deployer privileges
and nonempty foreign directories block setup. On a proxy, an active daemon
must already have compatible settings. Preparation leaves it running.

### Transfer an existing reverse-proxy checkout

Use this only as the current checkout owner with passwordless sudo.
Back up the checkout including ownership and modes, pause other writers
and keep Caddy running. Check these conditions before using `--force`.

- The clean, standalone `reverse-proxy` checkout has one Bitbucket origin
  for `davo/reverse-proxy`. Any local target is `davo/reverse-proxy:staging`.
  Review ignored and untracked files, hooks and custom Git settings.
- All entries including `.git` belong to the operator and primary group.
  Stop for links, nested mounts, special files or unsafe permissions.
- The running Compose service `reverse-proxy/caddy` uses this checkout's
  `compose.yaml`, TCP 80/443, a read-only Caddy configuration and the
  project's named volumes at `/data` and `/config`.

```bash
davo ops host prepare proxy -p proxy --public-key ~/.ssh/proxy-deploy.pub --force
```

This transfers the checkout and `.git` to `deployer:deployer`, sets the
root to 0750 and removes group write access. Verify the revision, container
ID, start time and mounts afterwards. If interrupted, inspect ownership and
modes before retrying. Accounts and keys may already exist.

## SSH and CI

`davo ops host creds HOST` is read-only and works before preparation.
Keep the two SSH identities separate.

- **CI → host.** Compare the installed fingerprints with the CI public key.
  Store its private counterpart in CI secrets. Copy `DEPLOY_HOST`,
  `DEPLOY_USER`, `DEPLOY_PATH`, any `DEPLOY_PORT` and the matching
  `known_hosts` line. Use the encoded form only for pipelines expecting
  `_B64` variables. For a custom port, verify the `[host]:port` entry.
- **Host → Git.** Register the outgoing public key as shown in your account,
  GitHub Deploy keys or Bitbucket Access keys. The private key stays in
  `deployer`'s `~/.ssh/id_ed25519` and is reused across repositories.

On a proxy, `deployer` owns the checkout. The restricted `proxy-ci` account
has no shell access, sudo or Docker socket access. Keep deployment disabled
until the administrator installs the reviewed v1 handler. It replaces
`/bin/false` with a fixed socket client. Repeat preparation preserves the
command and shares a checkout lock with deployment. Require a successful
`davo ops project check proxy reverse-proxy` after installation. The
verified active snapshot can confirm the Caddyfile when the host lacks
the Caddy CLI. Verify the new CI identity, revision, services and data
before revoking the old credential.

## Project preparation

Choose a project matching the host profile. Its path must be inside the
deployer service directory or match the proxy directory. The example
for harn needs `--path /opt/harn/harn` during host preparation. Specify
`--environment` when multiple environments are active. Use separate hosts
for the two active ws2 environments. `ru2` is inactive.

```bash
davo ops project check proxy reverse-proxy
davo ops project prepare proxy reverse-proxy
```

Check is read-only. Prepare verifies the Git provider's published SSH key
on first use and saves it only after a successful read. Stop on a changed
key. For HTTPS, configure unattended access separately. Keep credentials
out of URLs.

Prepare clones into an empty destination or keeps a clean checkout at its
current revision. It sets a missing Bitbucket `deployment.target` to
`workspace/repository:environment`. After verifying access it migrates a
legacy Bitbucket SSH origin to `ssh.bitbucket.org`, preserving other remotes,
HTTPS URLs and YAML. Pause concurrent deployments during preparation.

Prepare creates missing directories and ignored env files (0600) with blank
secrets. It preserves existing files and data. Supply secrets, restore data
and start applications separately, then rerun `project check`.

| Project | Inputs and readiness checks |
| --- | --- |
| `harn` | `.env`, `HARN_DOCKER_SOCKET` from the host report, writable workspace and SQLite storage |
| `personal_site` | `deploy/env/prod.env`, pinned `vendor/davo-tools` submodule, MySQL, upload, media, archive and thumbnail directories |
| `ws2 --environment public-site` | `deploy/env/public.env`, allowed hosts, PostgreSQL, Redis and applied Django migrations |
| `ws2 --environment ru1` | `deploy/env/game.env`, Allowed hosts, PostgreSQL, Redis, populated media and a world in `game_world` |
| `reverse-proxy` | Compose ports and volumes, active Caddy bind, `caddy adapt` as deployer and restricted deployment handler |

For ws2, review [privileged ports](https://docs.docker.com/engine/security/rootless/tips/#exposing-privileged-ports)
and [source IP forwarding](https://docs.docker.com/engine/security/rootless/troubleshoot/#docker-run--p-does-not-propagate-source-ip-addresses)
before switching traffic. Test nginx ACLs from allowed and denied addresses.
Host preparation leaves firewall rules and sysctl settings unchanged.

## Project installation

After registering the outgoing server key in Bitbucket, require
**Preparation complete**. Before first installation the application can
remain pending with exit 1. An old Compose model, missing Caddy CLI,
absent container and disabled handler are expected at this point.

```bash
davo ops project install proxy reverse-proxy --environment staging --dry-run
davo ops project install proxy reverse-proxy
davo ops project check proxy reverse-proxy
```

Use the saved host profile or pass `-p proxy`. Only the registered
`davo/reverse-proxy` staging checkout at `/opt/reverse-proxy` can install.
The v1 installer first ships in reverse-proxy 0.4.0. YAML cannot authorize
another repository. No project files, Git client, token or SCP are needed
on the workstation.

Each invocation resolves its own master when selecting a target. Dry run
fetches and inspects a temporary copy without running it. Installation
authorizes the server to execute that master as root. It uses the existing
outbound key, pinned SSH host and a private copy of one full commit.
Expect a matching revision, TCP 80/443 and UDP 443, and restricted CI.
`HTTPS routes verified` confirms the routes defined by the installed
revision. Require a successful project check.

On an already prepared EC2 with no Caddy container, verify backups,
certificates and origin access. Leave the old checkout and both named
volumes in place. Install also supports a fresh host without volumes.
Stop for a single volume, foreign configuration, busy ports or a running
legacy Caddy. For a legacy migration use the project's reviewed
`--preview` and separately confirmed `--migrate` procedure.

Repeat installation verifies the active application without switching or
restarting it. Deploy and rollback change the application independently
of the protected handler record in `/var/lib/reverse-proxy/installation.json`.
Without that record only the reviewed 0.3.0 handler is recognized.

If SSH breaks during activation, the outcome is unknown. Run project
check and inspect `sudo /usr/local/libexec/reverse-proxy status` on the
server. Keep the journal, container and volumes intact. Resolve any failed
route or partial CI activation first. Only after reviewing fresh evidence
and confirming the recovery action, use
`sudo /usr/local/libexec/reverse-proxy recover --revision FULL_SHA --confirm STATUS_DIGEST`.
For an interrupted first install use the original requested revision.
For a failed update use the previous verified revision.

## Interpret the report

**Preparation complete** means the host and checkout passed. Application
readiness is separate. For example, a free UDP 443 port passes the host
check even if Compose omits its publication. If Caddy still binds a removed
`conf/Caddyfile`, keep it running and review the selected `EDGE_PROFILE`
and tracked configuration before a separate deployment.

| Exit | Meaning |
| --- | --- |
| 0 | All required checks passed. Review any `WARN` entries. |
| 1 | Preparation stopped or a `FAIL` or `SKIP` left readiness unconfirmed. |
| 2 | Invalid input or configuration, SSH failure or unavailable remote interpreter. |
