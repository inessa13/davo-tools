## ADDED Requirements

### Requirement: Report HTTPS route verification
The CLI SHALL report `HTTPS routes verified` only after a new installation passes verification. The report MUST omit route counts and host lists.

#### Scenario: Successful verification
- **WHEN** a new proxy installation passes verification for the routes defined by its revision
- **THEN** the verification report includes the exact success label `HTTPS routes verified`

#### Scenario: Failed verification
- **WHEN** verification of the new installation fails
- **THEN** the installation fails without reporting HTTPS route success
