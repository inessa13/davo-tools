# Proposal

## Why

The released host commands prepare rootless application servers. Operators still have to arrange repository access and application files by hand, and the public Caddy edge needs a different Docker setup.

## What Changes

- **BREAKING** Require a host profile from the CLI or map. Save missing profiles after successful preparation. Move CI settings to read-only `host creds`. Add an explicit proxy profile that checks public ports and restricts access to system Docker. Refuse automatic profile changes even with force.
- Allow `host prepare --force` to transfer the operator's verified running reverse-proxy checkout to deployer. Support tracked full and ps Caddy configurations alongside the original layout. Preserve the Git revision, Caddy and named volumes. Other nonempty foreign directories remain protected.
- Add read-only project checks and repeatable preparation using the existing YAML hierarchy, server aliases and new project records.
- Allow host prepare to generate a dedicated inbound CI SSH pair at an operator-selected local path. Send only its public key.
- Automate first SSH trust for Bitbucket Cloud and GitHub during project preparation using independently published Ed25519 host keys. Preserve existing trust and leave provider-side registration to the operator.
- Use Bitbucket Cloud’s dedicated SSH endpoint for new and existing projects. Migrate a verified legacy SSH origin only after read access succeeds.
- Let an operator register a server-generated public key shared across repositories. Reuse existing access and protect local configuration and data.
- Distinguish a prepared checkout from an application ready for its first deployment. Cover harn, personal_site, both active ws2 environments and reverse-proxy.

## Capabilities

### New Capabilities

- `project-preparation` defines target selection, repository access, safe setup and application readiness reports.

### Modified Capabilities

- `host-access` adds an optional profile to mapped servers and listings.
- `host-preparation` scopes the existing Docker and directory rules to the deployer profile and adds a restricted proxy profile.

## Impact

Changes will affect the ops CLI, remote probes, provisioning, reports, example configuration, tests and operator documentation. Only tests exercise the proxy command contract until reverse-proxy supplies its handler. davo-tools will have no runtime dependency on selfmeta.

This proposal requires no second release of the existing host feature. Implementation and isolated acceptance precede a separately authorized live rollout. Preparation never deploys applications, supplies secrets, restores data or changes DNS or firewalls.
