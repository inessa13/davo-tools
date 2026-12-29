# Design

## Context

The v1 handler verifies the routes for its revision. The installer receives a verification result without a route count.

## Goals / Non-Goals

Keep the success label accurate for every revision. Leave protocol v1, APIs, trust decisions, readiness checks and dry runs unchanged.

## Decisions

Change the label in the existing final verification block. A local host list could drift from the installed revision, and a dynamic count would require new information from the handler.

## Risks / Trade-offs

An early success message could mislead operators after a failed check. Exercise both outcomes and inspect the recorded checks in each case.
