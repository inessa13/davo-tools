# Design

## Context

Implement the selfmeta add-ops-project-install contract on top of add-ops-project-preparation and proxy-deployment-readiness.

## Goals / Non-Goals

One administrative operation installs prepared infrastructure. Deploy owns updates. Network policy, key generation, live migration and automatic repair remain outside this operation.

## Decisions

Use the existing isolated SSH payload and split preparation from application probes. Select the endpoint in code and read regular blobs by object ID from a temporary bare repository to avoid checkout filters. Pass a fixed argument vector and no stdin. Keep operator reports limited to reviewed stages and verified identifiers.

The project holds its existing state and checkout locks, validates the candidate against master and the delivered inputs, and records the installed helper under /var/lib/reverse-proxy. Keep the application revision in current.json. Persist a pending CI stage until restricted access works. Check the installed protocol and application after the installer exits.

## Risks / Trade-offs

Master maintainers control root code on explicit first installation. A changed handler without a matching administrative record fails closed. A transport interruption requires inspection. Rehearse with disposable keys, local TLS and test origins before live acceptance.
