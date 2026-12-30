# Manual proxy acceptance on AWS EC2

Run this procedure yourself from a trusted workstation with davo-tools
1.12.0. Use only the intended test instance at `63.182.38.133`. Confirm
the current instance ID, address, Ubuntu image and SSH host fingerprint
out of band in your AWS account before connecting. Stop if they differ.
Keep private SSH keys local. Do not paste credentials into reports.

## 1. Check the destination

If `proxy` already resolves to the correct instance, keep that primary
record and its aliases. Avoid duplicate names. Otherwise merge this
fragment into your local `.davo-tools.yaml`. Keep existing
settings. Omit the server profile on the first run to test persistence.
Use your administrative SSH agent or configure the local map identity.

```yaml
ops:
  map:
    proxy:
      address: 63.182.38.133
      user: ubuntu
  projects:
    reverse-proxy:
      repository: git@ssh.bitbucket.org:davo/reverse-proxy.git
      profile: proxy
      environments:
        staging: {path: /opt/reverse-proxy, active: true}
```

```bash
davo ops map list
davo ops ssh proxy
```

Verify the fingerprint before accepting a first connection. In that SSH
session record a baseline, then exit. Run the Docker commands only if
the service is already active to avoid socket activation.

```bash
sudo -n true
sudo ss -lntup
if systemctl is-active --quiet docker.service; then
  sudo docker ps -a --no-trunc --format '{{.ID}} {{.Names}} {{.Status}}'
  sudo docker volume ls
  sudo sha256sum /etc/docker/daemon.json
  systemctl show docker.service -p ActiveEnterTimestamp
fi
```

Return to the workstation with `exit` when you finish inspecting the server.

Stop for an unexpected workload, a privileged CI account, rootless deployment
state, an unfamiliar checkout, unknown port ownership or an active daemon
requiring changes. Never stop containers or remove data to make checks pass.

## 2. Prepare the host

Back on the workstation, choose a dedicated CI key path. For a new pair
leave both filenames unused. For an existing pair verify the fingerprint
before using the public key.

```bash
key="$HOME/.ssh/proxy-deploy"
pub="$key.pub"
if test -f "$pub"; then ssh-keygen -lf "$pub"; fi
davo ops host check proxy -p proxy
```

The first-run examples generate a local Ed25519 key without a passphrase
at `$key` (0600) and install only its public key from `$pub`. Protect the
private file. **For an existing pair or a retry after generation**, replace
`--generate-key "$key"` with `--public-key "$pub"` in the chosen command.
Even with `--force`, generation refuses either existing file. Stop if only
one file exists or the key is unfamiliar.

A verified Caddy publication can also appear in `ss` as a socket held by
the system Docker daemon. Compare the endpoint, Compose labels and daemon
PID. An OK host port can also be free. A null Docker binding such as
`"443/udp": null` means the container has no host publication for that port.

Expect exit 1 on a clean instance for missing components. Exit 2 means
stop and repair the command, map, SSH trust or access. Proceed only after
reviewing every FAIL and SKIP, including OS, privileges and public ports.

Choose **one** of the following paths.

### New host

```bash
davo ops host prepare proxy -p proxy --generate-key "$key"
```

### Existing Caddy owned by ubuntu

Review the [transfer requirements](../../../../docs/context/ops.md#transfer-an-existing-reverse-proxy-checkout).
A missing deployer, missing proxy-ci and an existing ubuntu-owned checkout
can explain a failed initial check. Stop for any other unexpected failure.
Keep a recoverable backup including ownership and modes. Pause deployments
and other writers. Identify any additional containers before proceeding.
Leave Docker and the running proxy untouched.

In the operator's SSH session, record the revision and inspect local
changes and mount identity. Check origin privately and avoid sharing URLs
that contain credentials. Ordinary secondary GitHub or Bitbucket remotes
can stay configured. Stop if the expected Bitbucket repository is only a
secondary remote, or if any remote URL contains credentials.

```bash
dir=/opt/reverse-proxy
stat -c '%U:%G %a %n' "$dir"
git --no-optional-locks -C "$dir" rev-parse HEAD
git -C "$dir" ls-tree -r --name-only HEAD -- compose.yaml conf/
git --no-optional-locks -C "$dir" status --porcelain --ignored --untracked-files=all
sudo docker inspect reverse-proxy-caddy-1 --format '{{.Id}} {{.State.StartedAt}} {{json .Mounts}}'
sudo docker volume inspect reverse-proxy_caddy_data reverse-proxy_caddy_config --format '{{.Name}} {{.Driver}} {{index .Labels "com.docker.compose.project"}}'
```

Expect tracked `compose.yaml` and either the original `conf/Caddyfile` or
both `conf/Caddyfile.full` and `conf/Caddyfile.ps`. A verified read-only
bind of the old file can outlive its removal from Git. Expect a host
warning in that case. Leave the container running and the old path absent.
Project checks will flag a mismatch with the resolved Compose source.
Do not switch profiles or recreate Caddy as part of this procedure.

Stop for any status entries, unexpected mounts, foreign volumes or uncertain
ownership. Return to the workstation with `exit`. The following command
**changes the owner of the checkout and Git metadata**.

```bash
davo ops host prepare proxy -p proxy --generate-key "$key" --force
```

On failure, stop and inspect the named stage. Do not apply recursive chown
or chmod manually. After success compare the previous revision, container
ID, start time and volume names with the results from the instance.

```bash
stat -c '%U:%G %a %n' /opt/reverse-proxy
sudo -u deployer -H git -C /opt/reverse-proxy rev-parse HEAD
sudo docker inspect reverse-proxy-caddy-1 --format '{{.Id}} {{.State.StartedAt}} {{json .Mounts}}'
```

Expect `deployer:deployer 750` and the original revision and running service.
A free UDP 443 may still require a later Compose change. This command
does not change port publications.

### Verify either path

Back on the workstation run the read-only checks.

```bash
ssh-keygen -lf "$pub"
davo ops map list
davo ops host creds proxy
davo ops host check proxy
```

Expect system Docker, userland-proxy disabled, Compose, a deployer-owned
0750 directory, isolated proxy-ci and a deployment warning. Host success
stores profile proxy. If the profile was not saved, keep passing `-p proxy`
to creds, check and both project commands. Stop on any unexplained error.
Compare the incoming fingerprint to ssh-keygen and the server host key to
the trusted source. Do not give CI Docker access or enable deployment.

## 3. Verify repository access

On the workstation run `davo ops host creds proxy`. Register only the
outgoing public key in Bitbucket repository Access keys or the intended
account SSH keys. Keep the inbound CI key separate.

Project preparation handles first SSH trust for deployer. A first read-only
check can report an unknown SSH host and suggest preparation. During
preparation the published Bitbucket Ed25519 key must authenticate the
provider and repository access must succeed before the entry is saved.
A changed or mismatched key must stop preparation. Review it against
[Bitbucket's SSH host keys](https://support.atlassian.com/bitbucket-cloud/docs/configure-ssh-and-two-step-verification/).
Do not accept a scanned key or remove an existing entry to bypass the check.

On the workstation run the following commands.

```bash
davo ops project check proxy reverse-proxy
davo ops project prepare proxy reverse-proxy
davo ops project check proxy reverse-proxy
```

On a new host expect exit 1 for a missing checkout before preparation.
For a transferred checkout confirm the previous revision remains in place. After registration
expect the matching clean checkout and `davo/reverse-proxy:staging`.
For a legacy SSH checkout, expect the origin hostname to change from
`bitbucket.org` to `ssh.bitbucket.org` only after verified access.
Confirm a second check passes the Git checks without additional changes.
On trust or access failure stop and correct that prerequisite before retrying.
If SSH offered the outgoing key, compare the reported SHA256 fingerprint
with the repository Access key. If the offer is unconfirmed, check the
deployer SSH configuration. If SSH succeeded but Git could not read the
repository, check the workspace, repository slug and read permission of
the accepted identity. Keep the existing key pair and retry preparation
after resolving access. The missing target is set only after a successful read.
Review Compose, Caddy CLI availability, configuration and volume checks.
A free host UDP 443 and a missing Compose UDP 443 publication can coexist.
Expect a separate port failure for a TCP-only Compose file. Valid named
volumes are still inspected. A skipped Caddy CLI check leaves syntax
unverified. Do not restart the service to resolve these diagnostics.
The absent real handler keeps **application readiness unconfirmed**, so
exit 1 is expected even when preparation is complete.

## 4. Verify retries and preservation

```bash
davo ops host prepare proxy -p proxy --public-key "$pub"
davo ops host creds proxy -p proxy
davo ops project prepare proxy reverse-proxy -p proxy
davo ops ssh proxy
```

On the instance repeat the baseline checks and inspect the checkout.

```bash
sudo -u deployer -H git -C /opt/reverse-proxy rev-parse HEAD
sudo -u deployer -H git -C /opt/reverse-proxy config --local deployment.target
sudo -u deployer -H git --no-optional-locks -C /opt/reverse-proxy status --porcelain
sudo docker ps -a --no-trunc --format '{{.ID}} {{.Names}} {{.Status}}'
sudo docker volume ls
sudo sha256sum /etc/docker/daemon.json
systemctl show docker.service -p ActiveEnterTimestamp
```

Return to the workstation with `exit` when you finish inspecting the server.

Compare with the first preparation. Stop on duplicate or changed key
fingerprints, unexpected revision changes, a dirty checkout, a daemon
restart, new application containers or any lost volume. Record only
sanitized outcomes. Deployment, traffic changes and releases are separate.
