# Design

## Context

The shipped host CLI resolves aliases in `davo/services/ops.py`. The host package sends probes and provisioning over SSH and renders grouped results. Its active-system-Docker guard, user socket output and default service path all assume rootless deployment. The remote Python compatibility checks already cover older hosts. See [the proposal](proposal.md) for the scope of this extension.

## Goals / Non-Goals

Keep interactive SSH usable without a profile. Make each write conditional on verified ownership, destination and current state. Give operators a repeatable path from an empty directory to a validated checkout, including pauses for Git authorization and application inputs.

Host provisioning ends before repository setup. Project preparation ends before deployment. Identity registration, secret entry, network changes, database maintenance, game imports and service activation remain separate operations.

## Decisions

### Resolve profiles before diagnostics

Require an explicit or mapped profile (CLI first) and resolve the path after parsing the profile. Keep the common Ubuntu, systemd, Python, SSH, key, privilege and path probes. Scope the rootless-only probes, package actions and user socket report to deployer. Proxy inspects the system daemon explicitly regardless of the SSH user's Docker context. Neither profile may start the application.

```sh
davo ops host check proxy --profile proxy
davo ops host prepare proxy --profile proxy --public-key ~/.ssh/proxy-deploy.pub
```

Record successful preparation in administrator-owned host state outside the checkout. Cross-check that record against accounts, daemon mode, services, directory and existing deployments. On older hosts use those same observations to identify compatible state. A marker alone cannot establish safety. Reject conflicting or ambiguous evidence before any mutation. Keep the existing deployer retry rules. Force can resume safe partial work only within the same profile.

For proxy, inspect host listeners and Docker port publications, including UDP and bindings without a userland process. Correlate existing bindings with the expected Compose project, service and path. Never stop another listener. On a clean host merge `userland-proxy: false` into validated daemon settings, preserving other keys. Apply only a validated change and avoid restarting a working daemon serving workloads. Report manual remediation if a disruptive change is needed. Host readiness covers local bindings. External access belongs to Stage B.

### Transfer a verified live checkout

Only an explicit forced proxy host preparation can transfer a nonempty checkout. Inspect the current operator's local Git repository with their privileges, require a clean Bitbucket davo/reverse-proxy checkout and match its Compose file to the running Caddy service, TCP publications and persistent data and config volumes. Never fetch or start a container during the transfer. UDP 443 may still be free on an older installation.

Check the deployment origin independently of other Git remotes. During ownership transfer preserve ordinary additional GitHub and Bitbucket remotes with one credential-free SSH or HTTPS URL and conventional fetch mappings limited to their own remote-tracking namespace. Never contact them or use them as a fallback. Reject custom transports, ambiguous URLs, executable settings and URL rewrites. Omit values and private subsections from errors.

Verify tracked `compose.yaml` with either `conf/Caddyfile` or the pair `conf/Caddyfile.full` and `conf/Caddyfile.ps`. Accept the original read-only file bind on a verified live installation even after the checkout moved to the pair. The mounted contents need no comparison with Git. Preserve the bind identity, report the stale path and never create a replacement file. Project diagnostics validate the configuration selected by resolved Compose and flag a different live source as an application issue. Keep the host profile independent of EDGE_PROFILE.

Lock the service directory against concurrent preparation and deployment. Before provisioning, reject links, special files, shared inodes, nested mounts, mixed ownership and ambiguous Git state. Revalidate the checkout and Docker evidence before ownership changes. Use descriptor-based ownership and permission updates, remove group write access and set the service root to 0750. Preserve executable bits. Verify the new owner's Git view and the original running service, restoring file metadata on a failed handoff. The deployer profile and project commands retain their existing guards.

### Separate administrative access, CI and repository access

The operator uses mapped SSH credentials. Host preparation installs the inbound CI public key. Choose one existing public key with `--public-key` or generate a new local pair with `--generate-key PATH`. Use local ssh-keygen for unattended Ed25519 generation without a passphrase. Stage the files privately beside the destination, validate the public key and publish both without overwriting either path. Keep completed files on SSH or host failure and show the public path for retries. Only the validated public key enters the SSH payload.

Proxy CI uses a restricted account and a forced command with no interactive access, forwarding, arbitrary sudo or Docker group membership. Keep the checkout owner's outbound credentials inaccessible to this account.

Use a fail-closed forced command until reverse-proxy implements the trusted handler. Exercise only the contract `deploy <absolute-path> <full-sha> staging` in tests outside the package. Permit repository preparation with safe CI isolation while reporting the missing handler separately.

Host prepare generates one protected Ed25519 pair as the repository owner. Host creds reads public information independently, including deployment settings, known_hosts, fingerprints and registration guidance. Insert a missing profile into the primary server mapping after successful host preparation using YAML node offsets, semantic verification and atomic replacement.

### Use the existing YAML loader

Resolve the server using the existing active alias rules. Load `ops.projects` from the same shared and ancestor files with recursive mapping merge, list/scalar replacement and source diagnostics. Keep repository identity and profile at project level, with environment records for absolute remote paths and activation. The sole active environment is the implicit default. Multiple active targets require an explicit selection. Reject invalid types, unsafe paths, unsupported combinations and inactive targets locally. Keep ru2 disabled in examples and normal selection.

Example configuration fragment with illustrative application paths follows.

```yaml
ops:
  projects:
    reverse-proxy:
      repository: git@ssh.bitbucket.org:davo/reverse-proxy.git
      profile: proxy
      environments:
        staging: {path: /opt/reverse-proxy, active: true}
    ws2:
      repository: git@ssh.bitbucket.org:davo/ws2.git
      profile: deployer
      environments:
        public-site: {path: /opt/www/ws2, active: true}
        ru1: {path: /opt/www/ws2, active: true}
        ru2: {path: /opt/www/ws2, active: false}
```

The ws2 records refer to distinct hosts. Check the destination against the selected host's prepared directory and existing target binding. Use explicit installation paths to preserve existing Compose project names. Resolve GitHub harn and Bitbucket personal_site in the same format, with staging and the deployer profile. No selfmeta catalog or provider write API is needed.

```sh
davo ops project check proxy reverse-proxy
davo ops project prepare proxy reverse-proxy
davo ops project prepare personal personal_site
davo ops project prepare harn-staging harn
davo ops project prepare ws-public ws2 --environment public-site
davo ops project prepare ws-ru1 ws2 --environment ru1
```

### Make preparation resumable from observed state

1. Inspect the host profile, owner, writable boundaries, path components, checkout root, worktree, origin and any existing target before writing. Compare normalized provider and repository identities, allowing existing supported SSH and HTTPS forms. Never follow an unexpected redirect or symlink. Recheck under an exclusive preparation lock coordinated with deployment before mutation.
2. Probe repository read access noninteractively as the checkout owner. Verify SSH host keys against trusted known hosts or TLS for HTTPS. For a missing SSH host key on a supported provider, project prepare retries with the provider's published Ed25519 key in a temporary known_hosts file. Require strict verification and successful repository read access before adding the reviewed entry to the checkout owner's known_hosts. Check never writes. Preserve existing and hashed entries, refuse conflicts and require independent review of key rotations. Never trust an unauthenticated scan. Apply the same rule to the pinned GitHub submodule. Distinguish trust, network and credential failures.
   For Bitbucket SSH, normalize only the legacy host in scp-style and ssh:// URLs to ssh.bitbucket.org. Authenticate that hostname against its published key. A legacy YAML entry remains valid. For an existing legacy origin, check reports the pending migration. Prepare verifies read access, rechecks the clean checkout and exact original URL under lock, and replaces only that URL before confirming subsequent reads. Keep HTTPS, other remotes, credentials, revisions, YAML and existing known_hosts lines intact. Host transfer recognizes both SSH names without rewriting either.
3. On denial, direct operators to host creds to register the shared host key and retry. Project commands never generate keys.
4. Clone into the validated empty location or retain the current clean revision. Bind the working identity to repository-local Git settings for noninteractive fetches. Recheck access without the operator's agent. Add a missing Bitbucket target only after verifying identity. Never replace an existing conflicting target. Preserve working token-based access.
5. Create missing files and directories using exclusive writes as the intended owner. Only copy reviewed non-secret defaults from the expected examples. Blank secret and unknown fields, including sample passwords. Reject tracked env destinations, symlinks, unexpected submodule origins and unsafe external mount paths. Avoid implicit downloads or service starts in diagnostics.
6. Rerun accessible checks. Reuse the host report format, track preparation separately from readiness and derive exit status from the final mandatory results. An operator can resume by running the same command after registering a key or filling inputs. Read-only checks avoid writes including Git index refreshes and secret-bearing Compose output.

### Match the actual deployment inputs

Use the files and services in the [project requirements](specs/project-preparation/spec.md). Run quiet Compose validation as the intended owner with the selected env file. Report field names and safe remedies only. Use read-only service queries and metadata to inspect existing data stores. Treat inaccessible evidence as incomplete.

- For harn, check the rootless socket and workspace bind paths and inspect existing SQLite storage read-only. A supported fresh database can be initialized later by the application.
- For personal_site, verify the pinned GitHub submodule separately, preserve MySQL and upload paths and validate all configured media, archive and thumbnail mounts.
- For ws2, inspect the selected project's running PostgreSQL and Redis volumes and schema without building migration images. Check the game media mount and world independently. Empty directories cannot certify populated data.
- For the proxy, inspect the protected helper, validate Compose and Caddy configuration without activating the candidate and distinguish first-use volume definitions from missing volumes on an existing installation.

## Risks / Trade-offs

- An application example may gain a credential field → default unfamiliar values to empty and test redaction across successful and failed probes.
- A live host can change between inspection and mutation → lock and revalidate identity, directory and workload evidence, then stop on drift.
- The proxy handler is pending. Keep CI disabled and deployment readiness unconfirmed until integration.

## Migration Plan

Stage A adds the optional profile and new commands with isolated SSH, Git, Docker and filesystem fixtures. Explain the required profile and document configuration examples. Stage B uses an authorized VM and the shared first-run guide. Inspect before provisioning, preserve existing installations and hand off only after readiness is confirmed. To withdraw the tooling, stop new preparation attempts and use the previous CLI for compatible deployer hosts. Leave credentials, application data and working Docker installations intact. Profile conversion requires separate operator planning.
