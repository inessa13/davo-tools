# project-preparation Specification

## Purpose

Prepare a server checkout for the first deployment and show operators which application prerequisites still need attention.

## Requirements

### Requirement: Resolve one project on an active host
`davo ops project check <host> <project>` and `davo ops project prepare <host> <project>` SHALL accept `--environment` and `-p/--profile` (CLI before map, no default), require a matching project profile, resolve SSH settings through `ops.map` and load `ops.projects` through the existing YAML hierarchy without selfmeta. They MUST resolve one enabled environment, expected repository, host profile and absolute server checkout path before connecting.

#### Scenario: Inherited project settings
- **WHEN** a nearer project file overrides only the staging path and the operator uses an additional server alias
- **THEN** both commands retain the inherited repository and profile, select staging for a single active target and use the mapped address, user, port and identity

#### Scenario: Unsafe or ambiguous selection
- **WHEN** the host is inactive, configuration is invalid, the target is unknown or disabled, or ws2 has multiple active targets and no environment was supplied
- **THEN** exit 2 with the cause before making an SSH connection
- **AND** recognize the ru2 game configuration while keeping it inactive and unavailable for preparation

### Requirement: Report preparation and application readiness independently
Both commands SHALL report grouped OK, WARN, FAIL and explained SKIP results, counts, remedies and separate preparation and first-deployment readiness outcomes without secret values. Check MUST run all accessible diagnostics without mutation. Exit 0 requires confirmed mandatory readiness, exit 1 indicates failure or incomplete evidence, and exit 2 indicates invalid input, configuration or inability to connect or start diagnostics.

#### Scenario: Read-only inspection
- **WHEN** check finds a missing checkout or lacks permission to inspect a required resource
- **THEN** report the blocker, mark dependent probes SKIP with reasons and exit 1 without creating files, keys or directories, fetching into the checkout or changing services

#### Scenario: Configuration remains for the operator
- **WHEN** preparation completes but required env values or application data are missing
- **THEN** show preparation complete and application not ready, list the remaining actions and exit 1

#### Scenario: Fully prepared project
- **WHEN** all mandatory checks pass with only advisory warnings
- **THEN** show both outcomes as successful and exit 0

### Requirement: Establish repository read access
Prepare SHALL first test noninteractive read access to the expected repository as the checkout owner. Both commands MUST authenticate the Git host and distinguish denied access from unavailable transport or untrusted identity. Prepare SHALL preserve existing credentials and reuse working access for subsequent updates.

#### Scenario: Existing access works
- **WHEN** the owner can read the repository with an existing identity
- **THEN** use that access without generating a key or changing unrelated SSH or Git settings

#### Scenario: First SSH access to Bitbucket Cloud or GitHub
- **WHEN** the repository host key is unknown to the checkout owner
- **THEN** check SHALL suggest project prepare without writing files
- **AND** prepare SHALL verify the provider's published Ed25519 key with strict SSH checking and confirm read access before persisting only the missing entry for future Git operations
- **AND** preserve existing entries, permissions and credentials without duplicating lines on retries

#### Scenario: Bitbucket Cloud SSH endpoint transition
- **WHEN** a configured Bitbucket SSH repository or an existing checkout uses the legacy bitbucket.org host
- **THEN** both commands SHALL probe the same workspace and repository at ssh.bitbucket.org with strict verification of that hostname, and check SHALL report a pending origin change without writing
- **AND** prepare SHALL clone using the dedicated endpoint or migrate only the hostname of the validated legacy SSH origin after successful read access and a fresh checkout check
- **AND** preserve the original URL on access failure and preserve other remotes, HTTPS URLs, YAML, keys, revisions and existing trust records on retries

#### Scenario: Untrusted or unreachable provider
- **WHEN** a Git host key changed or cannot be verified, TLS verification fails or the host is unreachable
- **THEN** stop with a trust or connectivity remedy without accepting an unverified identity, generating replacement credentials or cloning

### Requirement: Wait for manual registration of a server key
On denial, project commands SHALL refer the operator to `host creds` for the single server public key and manual registration. Neither command may generate credentials.

#### Scenario: First or repeated denial
- **WHEN** the owner cannot read the repository
- **THEN** identify the provider, recommend host creds and retry, and exit 1 without cloning or changing keys

#### Scenario: Registration complete
- **WHEN** the operator reruns prepare after registration
- **THEN** verify access using the same key, persist its selection for this repository and verify that unattended future reads succeed

### Requirement: Preserve checkout identity and data
Prepare SHALL clone into a safe empty destination on the matching prepared host or reuse a verified clean checkout in place. Both commands MUST inspect the path, owner, permissions, origin, worktree and deployment target. Prepare MUST refuse unsafe or conflicting state before writes and preserve existing revisions, settings and data.

#### Scenario: First Bitbucket checkout
- **WHEN** the directory is ready and repository read access succeeds
- **THEN** clone as the intended owner and set missing repository-local `deployment.target` to `davo/<repository>:<environment>` for Bitbucket
- **AND** leave GitHub checkouts without a new Bitbucket target

#### Scenario: Safe repeat
- **WHEN** a clean matching checkout already exists on master or at a detached deployment commit
- **THEN** verify its identity, reuse its revision and Compose project, and supply only missing preparation artifacts

#### Scenario: Existing state conflicts
- **WHEN** the host profile, origin, owner, permissions or target conflict, a path traverses a symlink, a foreign directory is nonempty or the worktree has staged, unstaged or unexpected untracked content
- **THEN** fail without overwriting, cleaning, resetting, changing ownership or generating keys for that destination

### Requirement: Supply application scaffolding safely
Prepare SHALL create missing private env templates from the selected repository examples with secret fields empty and create required missing empty directories only at validated destinations. It MUST preserve existing files and populated paths. Neither command SHALL fill secrets, initialize or restore databases, apply migrations, load game data, start applications or deploy.

#### Scenario: Missing files and directories
- **WHEN** the required example contains sample credentials and the destination is absent
- **THEN** preserve useful non-secret settings and field names, leave credentials blank and restrict the new file to the owner
- **AND** identify missing inputs without echoing values or treating empty storage as proof of readiness

#### Scenario: Existing configuration
- **WHEN** the operator edited an env file or supplied database or media content before a repeat run
- **THEN** inspect it without changing its contents or permissions and report unsafe paths or settings for manual repair

### Requirement: Inspect application prerequisites
Both commands SHALL validate the selected Compose configuration and check the corresponding application prerequisites without changing runtime state. They MUST report missing or unverifiable mandatory inputs as blockers and distinguish a supported fresh data store from one requiring manual initialization or recovery.

#### Scenario: harn staging
- **WHEN** inspecting harn
- **THEN** check `.env` against `.env.example`, the configured rootless Docker socket, workspace access and the SQLite storage location and integrity of any existing database

#### Scenario: Personal site staging
- **WHEN** inspecting personal_site
- **THEN** check `deploy/env/prod.env` against `prod.example`, `deploy/compose/prod.yml`, the pinned `vendor/davo-tools` submodule, MySQL storage, upload, media, archive and thumbnail paths
- **AND** prepare initializes a missing verified submodule at its pinned commit without replacing local changes

#### Scenario: Public site
- **WHEN** inspecting ws2 public-site
- **THEN** check `deploy/env/public.env` against `public.example`, `deploy/compose/public.yml`, allowed hosts, PostgreSQL and Redis services and volumes and database schema compatibility

#### Scenario: Game server
- **WHEN** inspecting ws2 ru1
- **THEN** check `deploy/env/game.env` against `game.example`, `deploy/compose/game.yml`, allowed hosts, PostgreSQL and Redis services and volumes, schema, game media and world readiness independently of public-site

#### Scenario: Reverse proxy
- **WHEN** inspecting reverse-proxy staging
- **THEN** check system Docker, `compose.yaml`, the read-only Compose selection of `conf/Caddyfile`, `conf/Caddyfile.full` or `conf/Caddyfile.ps`, TCP 80/443, UDP 443, named volume definitions and any existing volumes, and restricted deployment access
- **AND** a different running bind SHALL block application readiness without changing checkout preparation or switching the running service
- **AND** invalid Caddy configuration, a foreign listener or missing deployment permissions block readiness without starting Caddy
