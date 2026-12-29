# Spec Delta

## ADDED Requirements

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
