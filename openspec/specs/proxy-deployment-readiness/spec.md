# Proxy deployment readiness

## Purpose

Confirm that a prepared proxy checkout has a trusted, restricted deployment service.

## Requirements

### Requirement: Verify the restricted proxy installation
Proxy diagnostics SHALL verify the handler owner, permissions, approved protocol, exact forced command, socket, active checkout, deployment target and container binding before confirming readiness. Preparation MUST preserve a verified installation and coordinate with deployment through the same exclusive directory lock.

#### Scenario: Before trusted installation
- **WHEN** no trusted handler exists
- **THEN** provision only restricted /bin/false access and keep project deployment readiness pending

#### Scenario: Repeat preparation
- **WHEN** an administrator reruns preparation with the verified v1 handler installed
- **THEN** retain the existing command, identities and checkout and recognize the active Caddy snapshot

#### Scenario: Ambiguous or unsafe installation
- **WHEN** owner, permissions, command, protocol or binding cannot be verified or the installation is busy
- **THEN** withhold readiness and refuse conflicting writes without granting shell, sudo or Docker access
