# host-preparation Specification

## Purpose

Check and prepare an Ubuntu host for noninteractive deployment over a restricted SSH key with rootless Docker.

## Requirements

### Requirement: Select a host
`davo ops host check <alias>` and `prepare <alias>` SHALL resolve active primary or additional names through the existing map and honour SSH user, identity and port. Both accept `-p/--profile deployer|proxy`, `--path` and `--public-key`. Only prepare accepts `--force` and requires either `--public-key` or `--generate-key`, never both. All host commands SHALL prefer the explicit profile over the map, with no fallback. The default path is `/opt/www` for deployer and `/opt/reverse-proxy` for proxy.

#### Scenario: Invalid input or connection
- **WHEN** arguments, configuration, public key or SSH connection are invalid
- **THEN** exit 2 without provisioning the server

#### Scenario: Existing invocation
- **WHEN** neither CLI nor map specifies a profile
- **THEN** exit 2 before SSH with a hint to supply -p

#### Scenario: Explicit path
- **WHEN** either command sets a safe service path with the proxy profile
- **THEN** use that path throughout diagnostics, preparation and reporting

### Requirement: Read-only readiness report
Check SHALL run every accessible probe, grouping OK, FAIL, WARN and explained SKIP results with counts, readiness, remedies and the deployer socket when available. Check MUST omit Deployment settings and both known_hosts forms. Only confirmed mandatory checks permit exit 0. Failures and indeterminate readiness MUST return 1.

#### Scenario: Check as deployer
- **WHEN** passwordless administrative access is unavailable
- **THEN** inspect accessible tools, account, keys, user services and directory, explain unavailable checks and exit 1 without changing configuration

#### Scenario: Key identity
- **WHEN** a public key is supplied
- **THEN** verify its fingerprint in addition to checking key presence and restrictions regardless of comments

### Requirement: Guard existing state
Prepare MUST run the same diagnostics before mutation and require supported Ubuntu LTS with systemd and root or passwordless sudo. It MUST refuse active system Docker for deployer, an overprivileged deployment account, unsafe paths, symlinks and unverified nonempty foreign directories even with force. Only explicit proxy host preparation with `--force` may transfer a verified live reverse-proxy checkout. It MUST refuse automatic profile conversion or disruption of a working Docker installation.

#### Scenario: Existing deployment state
- **WHEN** deployer, partial rootless setup, user uv or the service directory exists for the deployer profile
- **THEN** stop unless forced, while ordinary system dependencies alone allow preparation

#### Scenario: Safe retry
- **WHEN** forced on a safe host
- **THEN** allow transfer of an empty foreign directory and preserve existing keys, working uv, service data, containers and volumes without duplicating a key

#### Scenario: Existing proxy owned by the operator
- **WHEN** the operator forces proxy host preparation on their clean Bitbucket davo/reverse-proxy checkout with a verified running Compose Caddy and persistent volumes
- **THEN** transfer the checkout including Git metadata to deployer:deployer, set the service root to 0750 and remove group write permission while preserving executable bits
- **AND** preserve files, revision, deployment target, running containers, Docker settings and volumes, and verify the result

#### Scenario: Running Caddy predates the clean checkout
- **WHEN** a verified Caddy still binds the old `conf/Caddyfile` read-only and the clean checkout tracks `compose.yaml`, `conf/Caddyfile.full` and `conf/Caddyfile.ps`
- **THEN** forced transfer SHALL warn about the old path and preserve the service without reading container contents, requiring the old file on disk or comparing configuration versions
- **AND** retain all owner, tree, Git, Compose identity, read-only bind, port and volume guards

#### Scenario: Bitbucket Cloud SSH hostnames
- **WHEN** the verified reverse-proxy checkout uses bitbucket.org or ssh.bitbucket.org for SSH
- **THEN** host preparation SHALL accept either hostname for the exact expected repository and preserve all remote URLs during transfer

#### Scenario: Additional Git remotes in a clean checkout
- **WHEN** a verified checkout also has a conventional GitHub or Bitbucket remote without embedded credentials
- **THEN** preserve that remote without contacting it and still require the expected Bitbucket origin
- **AND** refuse unsafe or ambiguous settings before provisioning without disclosing URLs or credentials

#### Scenario: Unsafe or unauthorized transfer
- **WHEN** force is absent or the checkout, owner, tree, deployment lock, service or mounts cannot be verified
- **THEN** refuse the nonempty foreign directory before provisioning and report the reason without disclosing credentials
- **AND** keep check read-only and forbid such transfers for the deployer profile or project commands

#### Scenario: Wrong or uncertain profile
- **WHEN** diagnostics find a configured host of the other profile or cannot establish that existing deployment state is compatible
- **THEN** report the conflict and exit 1 without changing accounts, files, Docker configuration, services, containers or volumes even with `--force`
- **AND** detect incompatible installations that predate profile records

### Requirement: Prepare and verify deployment tools
For deployer, prepare SHALL create a Bash deployer with a home, locked password, no sudo or system Docker access and a restricted CI key without PTY or forwarding. It SHALL create a writable deployer:deployer directory with mode 0750, install Git, curl, flock and dependencies, prevent system Docker startup, install Docker Engine, Compose and Buildx from Docker's repository and provision user uv and rootless Docker for noninteractive SSH.

#### Scenario: New host
- **WHEN** deployer setup finishes
- **THEN** repeat the full diagnostics including subordinate UID/GID ranges, linger, enabled and running user service, rootless engine and context, Compose with wait timeout, Buildx, uv, account and directory checks
- **AND** succeed only on confirmed readiness

#### Scenario: Interrupted setup
- **WHEN** a provisioning step fails
- **THEN** exit nonzero with the stage, cause and guidance for resuming with force when safe

### Requirement: CI handoff
Read-only `davo ops host creds <alias>` SHALL work independently of preparation and print available deployment host, deployment user, path and SSH host key acquired over trusted SSH as plain and base64 known_hosts. Include available CI fingerprints, public Git key and fingerprint, missing-key remedies, CI setup and GitHub and Bitbucket account and repository registration instructions. Never disclose private keys or secrets.

#### Scenario: Alternate port
- **WHEN** the server uses a nonstandard SSH port
- **THEN** print DEPLOY_PORT and ensure both forms contain the same bracketed address and port

#### Scenario: Proxy handoff
- **WHEN** a proxy host is ready
- **THEN** identify the restricted deployment user and path without directing CI to a Docker socket

### Requirement: Remote Python compatibility
Both host commands SHALL report the version of `/usr/bin/python3` under System and require Python 3.6 or later for diagnostics and preparation. Neither command SHALL upgrade system Python.

#### Scenario: Interpreter unavailable
- **WHEN** the system interpreter cannot start
- **THEN** exit 2 without provisioning

#### Scenario: Interpreter too old
- **WHEN** the remote Python version is below 3.6
- **THEN** report FAIL with the version and minimum, count the failure and exit 1 without parsing the main script, printing a traceback or provisioning even with force

#### Scenario: Older compatible interpreter
- **WHEN** Python 3.6 through 3.8 runs the diagnostics
- **THEN** report WARN, recommend 3.9 or later and continue all accessible probes, returning 0 when all mandatory checks pass

#### Scenario: Recommended interpreter
- **WHEN** Python 3.9 or later runs the diagnostics
- **THEN** report OK for Python in each diagnostic phase

#### Scenario: Older Ubuntu host
- **WHEN** Python is compatible but the Ubuntu release is unsupported
- **THEN** identify the release, continue accessible system, account, Docker, tool and directory checks and exit 1 without provisioning
- **AND** run deployer commands only with deployer privileges, including when connected as an administrator

### Requirement: Terminal formatting for host reports
`davo ops host check` and `prepare` SHALL style each diagnostic phase only when standard output is a terminal and `NO_COLOR` is absent. Styling MUST preserve the report text, column alignment and exit status.

#### Scenario: Interactive report
- **WHEN** the report goes to a terminal with `NO_COLOR` unset
- **THEN** show bold section headings and colour each bracketed status and its numeric summary count green for OK, red for FAIL, yellow for WARN and cyan for SKIP
- **AND** show `Server is ready.` in green or `Server is not ready.` in red
- **AND** leave descriptions, recommendation text, connection details and deployment values plain

#### Scenario: Plain output
- **WHEN** standard output goes to a file or pipe, or `NO_COLOR` is set even to an empty value
- **THEN** print the entire report without ANSI escape sequences

### Requirement: Generate a local CI key pair
Host prepare with `--generate-key PATH` SHALL create an unencrypted Ed25519 private key at the local PATH with mode 0600 and a public key at PATH.pub. It MUST never print or send private material or overwrite either destination, even with `--force`.

#### Scenario: First use and retry
- **WHEN** both paths are available and generation succeeds
- **THEN** send only the validated public key for CI installation, retain the pair even if SSH or host preparation fails and show how to reuse it with `--public-key`

#### Scenario: Invalid input or generation failure
- **WHEN** both key options are supplied, either destination exists including a dangling symlink, or local generation fails
- **THEN** exit 2 before SSH and preserve existing files without leaving a partial pair

### Requirement: Separate SSH directions
Host prepare SHALL install the inbound CI public key and generate just one outbound Ed25519 key pair as the checkout owner if absent. It MUST keep the private part on the server, reject damaged pairs, preserve existing keys and never accept a project or key selector for the outbound key.

#### Scenario: Retry
- **WHEN** preparation runs again for a compatible host
- **THEN** preserve the outbound pair and its fingerprint across all repositories

### Requirement: Prepare a system Docker proxy host
The proxy profile SHALL check and prepare Git, curl, flock, a protected service directory, system rootful Docker with `userland-proxy` set to false and Compose with wait timeout. It MUST preserve unrelated daemon settings, validate changes before applying them, repeat diagnostics and require neither Buildx nor uv nor a rootless engine.

#### Scenario: Clean installation
- **WHEN** preparing a new supported proxy host with a public key
- **THEN** configure and verify the system daemon, deployment access and service directory, exit 0 only on confirmed readiness and leave the application uninstalled

#### Scenario: Repeated preparation
- **WHEN** preparing a compatible proxy host again
- **THEN** preserve a working daemon, its configuration, key restrictions, checkout, running containers and volumes without unnecessary restarts or duplicate keys

#### Scenario: Live daemon would need disruption
- **WHEN** the requested setup would require restarting a daemon serving workloads or replacing invalid daemon configuration
- **THEN** exit 1 with an operator remedy and leave the existing state intact even with force

### Requirement: Check proxy listeners
The proxy profile SHALL verify local availability of TCP 80, TCP 443 and UDP 443, accepting existing bindings only for the verified proxy installation. Foreign or uncertain ownership MUST block preparation without stopping listeners.

#### Scenario: Occupied port
- **WHEN** another service or rootless port forwarder owns even one required binding
- **THEN** identify the affected protocol and port and exit 1 without reclaiming it

#### Scenario: Existing Caddy
- **WHEN** the expected system Docker Caddy service owns the bindings
- **THEN** accept the verified bindings without stopping or recreating the container

### Requirement: Restrict proxy deployment operations
Proxy preparation SHALL provision a restricted CI public key for a separate account with a forced command. Until reverse-proxy supplies a trusted handler the command MUST fail closed and reports MUST indicate unconfirmed deployment readiness. CI MUST have no arbitrary shell, PTY, forwarding, unrestricted sudo, Docker group membership or direct system Docker socket access. Only the trusted deployment mechanism may request narrowly defined Docker actions.

#### Scenario: Contract fixture
- **WHEN** the test-only handler receives `deploy <absolute-path> <full-sha> staging` for the bound checkout
- **THEN** accept that request in tests only and exclude the handler from distributions

#### Scenario: Unexpected command
- **WHEN** CI supplies shell commands, a script, arbitrary Docker arguments, a different target or a malformed revision
- **THEN** reject the request before any privileged action

#### Scenario: Excess privilege
- **WHEN** the deployment account can access the system socket directly or bypass the restricted command
- **THEN** fail diagnostics and refuse to declare the host ready
