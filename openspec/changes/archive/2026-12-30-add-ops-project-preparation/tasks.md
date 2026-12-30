# Tasks

Stage A uses disposable hosts, repositories, credentials and data. The existing host release is the starting point. Stage B records separately authorized operator work and its evidence limits.

## 1. Stage A — Host profile selection and safety

- [x] 1.1 Resolve CLI and mapped profiles with no fallback. Test aliases, service paths, map listing, lossless profile insertion and error codes.
- [x] 1.2 Separate diagnostic output and read-only host creds. Test Python compatibility, key restrictions, known_hosts, ports, redaction and colour.
- [x] 1.3 Detect recorded and legacy profile state before mutation. Test conflicts in both directions, ambiguous state and forced retries with snapshots proving existing Docker, accounts and files survive.
- [x] 1.4 Document the profile matrix and retry rules in CLI help and the host guide. Verify both example invocations parse with the documented defaults.

## 2. Stage A — Restricted proxy preparation

- [x] 2.1 Provision and validate system Docker, Compose and the service path. Exercise clean setup, repeated runs, invalid settings and a running daemon requiring disruptive changes. Verify unrelated settings, containers and volumes remain intact.
- [x] 2.2 Check TCP 80/443 and UDP 443 against host listeners and Docker publications. Test each foreign binding, an unknown owner and the existing approved Caddy service without stopping any listener.
- [x] 2.3 Isolate proxy CI from owner, shell, forwarding, sudo and Docker. Test the deployment contract with an unpackaged fixture and report pending handler.
- [x] 2.4 Document CI handoff and verify proxy preparation needs no uv, Buildx or application startup.
- [x] 2.5 Support a verified proxy checkout transfer with host prepare --force. Test clean and dirty repositories, unsafe trees, locked or changed state, live Caddy and volume identity, preservation, rollback and repeat runs. Update CLI help and the EC2 guide.
- [x] 2.6 Generate an optional local CI key pair with host prepare --generate-key PATH. Test exclusive options, local permissions, non-overwrite, failure recovery and private key isolation. Update CLI and EC2 instructions.
- [x] 2.7 Support tracked full and ps variants and preserve a verified older Caddy bind without reading the container file. Test transfer, warnings, refusal of foreign mounts, Compose selection and separate application readiness. Update the EC2 procedure.
- [x] 2.8 Verify additional Git remotes locally during proxy transfer. Test preservation, strict origin identity, unsafe URLs and fetch mappings, redaction and no provisioning on refusal.

## 3. Stage A — Project commands and access

- [x] 3.1 Add both project commands and layered `ops.projects` validation alongside `ops.map`. Test inherited fields, local overrides, aliases, disabled hosts, missing or ambiguous targets and dormant ru2 without selfmeta.
- [x] 3.2 Implement non-mutating diagnostics and independent preparation and readiness summaries. Test status groups, counts, remedies, redaction and exit codes 0, 1 and 2 with before and after filesystem snapshots.
- [x] 3.3 Guard the destination before writes and coordinate with deployment locks. Test empty and existing directories, wrong profile, owner, mode, symlinks, foreign contents, wrong origin, conflicting target, dirty worktree and concurrent mutation.
- [x] 3.4 Probe read access as the checkout owner. Verify working SSH and HTTPS access is reused and unknown host keys, failed trust checks and transport errors stop without generating keys.
- [x] 3.5 Generate and reuse one protected host Ed25519 key during host prepare. Test damaged pairs, denial, registration guidance and secret protection.
- [x] 3.6 Clone or reuse the clean checkout and persist repository-local access and Bitbucket target settings. Test unattended reads, repeat preparation on master and detached HEAD and unchanged existing credentials and revisions.
- [x] 3.7 Add layered examples and operator instructions for all five active selections. Exercise each documented command using fixtures and verify the registration prompt identifies the correct provider and repeat command.
- [x] 3.8 Automate first SSH host verification on project prepare for Bitbucket Cloud and GitHub. Verify strict access, retries, preserved and conflicting entries, provider denial, HTTPS, read-only check and submodule handling. Update CLI help and remove manual first-login instructions.
- [x] 3.9 Support the dedicated Bitbucket SSH hostname in selection, host transfer, verification, examples and cloning. Test read-only checks, access failure, changed origins, migration and repeat preparation without modifying other remotes or HTTPS.

## 4. Stage A — Application readiness

- [x] 4.1 Implement exclusive template and directory creation and quiet Compose checks. Test absent examples, blank sample secrets, unsafe mount paths, partial setup and reruns preserving edited settings and populated directories byte for byte.
- [x] 4.2 Add harn probes and document the expected socket, workspace and SQLite storage. Test missing inputs, supported fresh storage and an unhealthy existing database without writing data.
- [x] 4.3 Add personal_site checks and pinned submodule preparation. Test prod.env, missing submodule access, local submodule changes, MySQL, upload and each media mount against the documented layout.
- [x] 4.4 Add ws2 public-site and ru1 checks and document the data handoff. Test separate env files, PostgreSQL and Redis state, schema mismatch and missing game media or world without migrations, imports or ru2 activation.
- [x] 4.5 Check proxy Compose, Caddyfile, ports, volumes and deployment permissions. Verify missing handler blocks readiness.
- [x] 4.6 Exercise isolated preparation and repeat checks. Prepare 1.12.0, write the EC2 operator guide and run make test, make test-lib, make lint, uv build and strict change validation.

## 5. Stage B — VM acceptance

- [x] 5.1 Close the [EC2 procedure](ops-ec2.md) with partial evidence for host preservation and repeat preparation. See the limits below.
- [x] 5.2 Prepare reverse-proxy on the authorized host, pausing for operator registration if necessary. Verify repeat access, local target, volume identity and both readiness outcomes with `davo ops project check proxy reverse-proxy`.
- [x] 5.3 Verify the real restricted handler and complete separately authorized rollout acceptance.

### Acceptance evidence and limits

[PR #22](https://github.com/inessa13/davo-tools/pull/22) records the operator's matching container IDs, volume names, daemon configuration checksum, activation time and checkout revision across ownership transfer. Git access, the local target and volume checks passed. There is no separate live record of repeating `host prepare` or verifying every Docker workload. The later unchanged repeat of `project install` covers only installation. The repeat-host safety requirement remains in force.

The [staging record](https://bitbucket.org/davo/selfmeta/src/fd33924/openspec/changes/archive/2026-12-30-add-reverse-proxy-release-versioning/stage-b.md) documents 42 successful independent checks and the restricted handler. [Deployment 18](https://bitbucket.org/davo/reverse-proxy/pipelines/results/18) verified v0.5.1 with temporary SSH access. [Deployment 22](https://bitbucket.org/davo/reverse-proxy/pipelines/results/22) verified v0.6.0, [23](https://bitbucket.org/davo/reverse-proxy/pipelines/results/23) rolled back to v0.5.1 and [24](https://bitbucket.org/davo/reverse-proxy/pipelines/results/24) restored v0.6.0. The handler checked the requested revision against the checkout and running service, both original volume identities and all five local HTTPS routes on each switch. No restore of the legacy volume contents was demonstrated.
