# Production Deployment

Remote Ops Workspace is an operator workstation application with an optional
static Web/PWA container. It is not a multi-tenant remote-desktop gateway or a
central credential service. Keep the browser API loopback-only; it is not
available when the web server binds to a public interface.

## Container Web/PWA

The checked-in Compose file is a localhost-only deployment for a reverse proxy
on the same host:

```sh
docker compose -f docker/compose.yaml up -d --build
```

The image is built from an explicit Docker allowlist. Do not replace the
`.dockerignore` with a broad build context: `ROW_HOME`, vaults, profiles,
private keys and support bundles must never enter an image layer.

Terminate TLS and enforce authentication at a managed reverse proxy before
exposing the service beyond localhost. Proxy only the static application and
`/healthz`; do not publish `row serve-web --api-token` because that API is
intentionally loopback-only. Configure uptime checks against `/healthz`, retain
proxy access logs according to your policy, and back up the named `/data`
volume with encryption at rest. The checked-in Compose service uses Docker's
local log driver with bounded rotation; forward or retain proxy and container
logs in your operating environment according to its incident and compliance
requirements.

## Optional Local Browser Catalogue

The browser starts in demo mode. To use persisted public profile metadata,
start `row serve-web` on its default loopback host with `--api-token-env`
and the name of a separately provisioned per-launch token environment variable.
Open that same loopback server in the browser and select **Connect local catalogue**.
The UI accepts a printable token of 24 to 256 characters, keeps it only in page
memory, and clears the input immediately. Disconnect or leaving the page clears
the credential and returned catalogue. Authentication is refused on non-loopback
origins. Do not put the token in a URL or forward the API through a public proxy.

Catalogue creation accepts host/IP targets with an optional port, bracketed IPv6,
or an HTTPS origin without credentials, paths, queries or fragments. It requests
`replace: false`, obtains current public enterprise policy before writing, and
leaves final validation and policy enforcement to the server. Serial and local
device targets are unavailable for browser creation. Existing public metadata
for other protocols can still be read safely. No browser terminal or native
remote session is opened by this catalogue.

API failures stay visible; the UI never silently switches to demo storage.
A save timeout can occur after the server commits: reconnect and refresh before
retrying to inspect the stored catalogue. Requests have a five-second total
deadline and reject JSON above 256 KiB or catalogues above 1,000 rows. Larger
catalogues require a future paginated API. The service worker caches only the
listed public static assets; API, policy and authenticated requests bypass it.
Actual browser lifecycle, offline upgrade and operated-host persistence checks
remain required before claiming browser production readiness.

## Operational Go/No-Go

Before exposing the Web/PWA beyond localhost, record the managed reverse
proxy's TLS and authentication policy, an uptime check against `/healthz`, and
the encrypted backup location for the `remote-ops-data` volume. Perform and
record a restore drill in an isolated environment: restore a recent encrypted
volume backup, start the Compose stack, confirm `/healthz` responds through the
proxy, and confirm the restored data is the expected backup revision. A backup
job without a successful restore drill is not production recovery evidence.

Keep public Web/PWA exposure separate from the loopback browser API. The API
token must not be forwarded by a public proxy, and the static Web/PWA should
not be represented as a central credential, authorization, or session-control
service. Establish monitoring and incident ownership in the reverse-proxy or
endpoint-management platform that actually operates the public endpoint; this
repository does not provide a hosted operations control plane.

### Automated Application-Volume Recovery Evidence

CI runs a destructive recovery drill against an isolated Compose project. The
drill writes a source-bound revision marker through the non-root application
container, stops the service, creates and validates a backup archive, writes a
post-backup sentinel, removes the original named volume, creates a fresh
Compose-labeled volume, restores the archive, and proves that the expected
revision survived while the sentinel did not. It then restarts the hardened
container and requires `/healthz` to return HTTP 200 before and after recovery.

The runner retains only a sanitized JSON record; it never uploads the backup
payload or `/data` contents. The record binds the repository, source SHA,
workflow run URL and run attempt, backup digest, immutable image ID, health
responses, container hardening, destructive replacement and cleanup result.
Download a `web-recovery-evidence-<sha>-<attempt>` CI artifact and validate it
with:

```sh
python scripts/check_web_recovery_evidence.py \
  --evidence web-recovery-evidence.json \
  --repository <owner>/<repo> \
  --source-sha <40-character-git-sha> \
  --workflow-run-url <github-actions-run-url> \
  --run-attempt <positive-run-attempt>
```

This automated check proves the checked-in application's named-volume recovery
mechanics. It does not prove an operator's encrypted backup location, managed
reverse proxy, TLS/authentication policy, monitoring route, retention policy,
recovery time objective, or incident ownership. Production go/no-go still
requires a recorded site-specific restore through those operated controls.

## Native Releases

Production tags run in the protected GitHub `release` environment. Configure
these environment secrets before creating a release:

- `ROW_WINDOWS_CERTIFICATE_BASE64`, `ROW_WINDOWS_CERTIFICATE_PASSWORD`, and
  `ROW_WINDOWS_TIMESTAMP_URL` for Authenticode signing and timestamping.
- `ROW_MACOS_CERTIFICATE_BASE64`, `ROW_MACOS_CERTIFICATE_PASSWORD`,
  `ROW_MACOS_SIGN_IDENTITY`, and `ROW_MACOS_INSTALLER_SIGN_IDENTITY` for
  Developer ID signing.
- `ROW_MACOS_NOTARY_KEY_BASE64`, `ROW_MACOS_NOTARY_KEY_ID`, and
  `ROW_MACOS_NOTARY_ISSUER` for Apple notarization and stapling.

Dispatch `release.yml` from the exact `vX.Y.Z` tag to stage signed native candidates.
Production publication requires a separate `release-promotion.yml` manual
dispatch from that exact tag, using the bound candidate inventory and independent
signed evidence. For self-service unsigned downloads, manually dispatch
`versioned-unsigned-release.yml` from the exact version tag. It publishes an
`UNSIGNED PREVIEW` prerelease and does not satisfy production promotion.

Every GitHub Action used by release, CI, and protected-evidence workflows is
commit-pinned and checked locally. The Web/PWA Python base image is also
pinned to an immutable multi-architecture OCI digest. Its Docker build pins
the Python build tooling from `requirements-release.txt` and disables isolated
build-backend resolution. Review and pin any new action, container base image,
or image-build dependency before adding it to production automation.

Before uploading a GitHub Release, the workflow creates a pinned
Sigstore/SLSA provenance attestation for every validated `release-assets` file.
The core and protected-promotion publish jobs receive only the attestation,
artifact-metadata, OIDC, release-write, and Actions-read permissions needed for
that operation. Consumers should verify a promoted release's GitHub
attestation as well as its installer signatures and SHA-256 checksums.

Verify a downloaded asset using the approved release tag and full source
commit SHA. Run the verifier from a trusted checkout of the promotion source
with GitHub CLI available.

```sh
release_tag=REPLACE_WITH_RELEASE_TAG
release_sha=REPLACE_WITH_RELEASE_COMMIT_SHA
python scripts/check_release_provenance.py \
  --asset "./remote-ops-workspace-${release_tag}-linux-x86_64.AppImage" \
  --repository Yunushan/remote-ops-workspace \
  --tag "$release_tag" \
  --sha "$release_sha"
```

Keep the published filename for each Windows, macOS, Linux, source, or
protected-platform asset. The verifier checks the published SHA-256, SLSA
attestation, and exact promotion run. Verify native installer signatures
before installation. Use `--assets-dir` to verify the entire published release
inventory and its common promotion run.

The source/Python release also includes
`remote-ops-workspace-v<version>-sbom.cdx.json`, a deterministic CycloneDX 1.5
inventory of the pinned environment that built the source and Python assets.
It is covered by the release manifest, SHA-256 sidecar, and GitHub attestation.
Its scope is deliberately limited to that source/Python environment; inspect
each native artifact's manifest, signature state, checksums, and provenance
attestation separately before deployment.

### Web/PWA container evidence

The CI run for a push to `main` exports the Web/PWA image by ID after the
Compose smoke test. CI checks the OCI image manifest against that ID and
verifies the archived configuration and layer digests. The CycloneDX inventory
records the manifest SHA-256 and the Python distributions and Debian packages
installed in the tested container. A separate job attests the manifest with
SLSA provenance and the CycloneDX SBOM.

Download the `web-container-image-evidence-<attempt>` Actions artifact from the
successful run for the source commit you want to verify. The artifact contains
the OCI manifest and SBOM. Set `source_sha` to the run's full commit SHA and
verify both attestations for the extracted manifest.

```bash
source_sha=REPLACE_WITH_MAIN_COMMIT_SHA
for predicate in https://slsa.dev/provenance/v1 https://cyclonedx.org/bom; do
  gh attestation verify web-container-image-manifest.json \
    --repo Yunushan/remote-ops-workspace \
    --signer-workflow Yunushan/remote-ops-workspace/.github/workflows/ci.yml \
    --source-ref refs/heads/main \
    --source-digest "$source_sha" \
    --deny-self-hosted-runners \
    --predicate-type "$predicate" || exit 1
done
```

### Dependency checks

The repository-policy CI job also runs `pip-audit --strict` against the exact
release dependency pins. It uses the system trust store, so inspection remains
reliable on managed networks that add a trusted TLS interception certificate.
Dependabot tracks `pip`, GitHub Actions, and Docker updates weekly through
`.github/dependabot.yml`. Review dependency update pull requests through the
normal protected-branch policy; automated update tooling does not replace
release validation or platform signing.

All vault-capable release profiles require maintained `cryptography==51.0.1`,
and encrypted OpenSSH key generation additionally requires `bcrypt==5.1.0`.
Intel macOS builds bcrypt and cryptography from source. The Windows x86 compatibility
profile uses the same pinned `build`, `wheel`, and PyInstaller versions but
excludes bcrypt, cryptography, and truststore because no reviewed maintained
source-build chain exists for that architecture. Its release smoke requires
affected security commands to fail closed; no known-vulnerable fallback is
packaged.

Tag-triggered releases fail before building any partial asset set unless both
the Windows signing and macOS signing/notarization secret sets are available in
the protected `release` environment. This prevents a successful-looking tag
run that silently omits signed desktop installers or a GitHub Release.

Each Windows and macOS native manifest records whether its artifacts are a
`production-signed` release or an `unsigned-preview`. The publish gate checks
that metadata against the preflight release channel before upload. A
production-signed Windows manifest must report verified, timestamped
Authenticode; a production-signed macOS manifest must report verified Developer
ID signing, notarization, and stapling. Preview metadata is deliberately not
promotion evidence.

`.github/workflows/codeql.yml` scans the Python application and
JavaScript/TypeScript Web/PWA sources on main-branch changes, pull requests,
and a weekly schedule. Its CodeQL revision is immutable-pinned and checked by
the normal workflow-pin verifier. Triage every resulting alert before release;
CodeQL complements, but does not replace, dependency auditing or runtime
security testing.

Manual evidence-only dispatches can report missing signing material and skip
release publication; they never publish unsigned native assets. Check the
Authenticode signatures, macOS Gatekeeper assessment, release checksums, and
the generated manifests before promoting a release. Checksums prove file
integrity only; they are not a substitute for platform signing.

An `UNSIGNED PREVIEW` is suitable only for controlled evaluation. It is not a
production release, even when checksums, SBOMs, installer smoke tests and
provenance attestations are present. Promote a desktop release only after the
protected signing environment is populated and its installer signatures and
notarization evidence have been verified.

## Updates and Dependencies

Modern release builds install complete, target-specific dependency locks with
`pip --require-hashes`. Where a reviewed source build is required, its build
backends come from a separately hashed subset of the final lock, and automatic
build isolation is disabled. Validate the input receipt and workflow wiring with
`python scripts/check_release_dependency_locks.py`. To regenerate the locks, use
the exact resolver version in `configs/release_dependency_locks.json`:

```sh
python scripts/lock_release_dependencies.py --uv /path/to/pinned/uv --system-certs
```

Use a full resolution after changing shared inputs. A partial `--target` refresh
requires the current inputs and every unselected lock to match the previous
resolution receipt.

Review regenerated dependency/hash changes and verify installation on each native
builder before publishing. The resolver receipt proves dependency inputs; the
production approval separately binds components actually present in every package.

Enterprise update manifests use Ed25519 public keys only. Generate and protect
the private key outside deployed clients; distribute only the base64-encoded
32-byte public key as `ed25519:<public-key>`.
The `row customizer update-verify` command validates a local manifest and assets.
Use the managed update procedures below for supported DEB, RPM, and Windows MSI
installations. Use your endpoint management system for other formats.

Configure the trusted public key independently of the received manifest.
`row customizer update-verify` and the standalone manifest checker reject an
empty or malformed configured key, an unsupported signature algorithm, or a
forged signature and return a nonzero exit status. The security extra must be
available for Ed25519 verification; an unavailable backend also rejects the
manifest. A payload checksum alone does not establish the publisher identity.

### Authenticated update staging and recovery

`row customizer update-stage --policy PATH --stage DIRECTORY` downloads and
authenticates an asset set for staging. Its companion
`update-stage-recover` has the same arguments and revalidates completed inputs
without downloading. `update-verify` retains its existing local verification,
metadata-only and zero-byte contracts; the new staging policy separately refuses
metadata-only entries, empty assets, aliases, unsupported filenames and versions
that are not newer than the running package's stable three-part version.

An operator must fill a protected copy of `configs/update-trust-policy.example.json`
with an independently approved HTTPS manifest URL, Ed25519 public key,
organization, channel, selected target, all approved targets and HTTPS origins.
The shipped example is disabled, with no publisher key or feed authority. Keep
the private publisher key outside clients. An origin list may include operator
approved GitHub release asset redirect origins, but no host is implicitly trusted.
The manifest cannot supply or override this policy. The optional security extra
must be installed; a missing Ed25519 backend refuses the operation.

The example uses `row.update-trust-policy.v2`. Set `minimum_version` to the
lowest approved stable version, using a value such as `1.2.3`. The signed
release must be at least that version and strictly newer than the running
application. The signed manifest must contain one or more assets for every
configured `approved_targets` entry. To migrate an existing v1 policy, set the
schema to v2, choose the minimum version, and set `approved_targets` to the
exact target set published by the feed. An existing v1 policy continues to
check the running version and treat approved targets as an allowlist.

The original signed manifest bytes and **every declared approved asset** are
staged. The selected target identifies future installer inputs; it never drops
other signed entries. All filenames must be portable plain basenames and each
`file` must equal its `name`. The unchanged canonical payload and Ed25519 helper
authenticate the manifest before any asset URL is followed. After all exact
sizes and SHA-256 values match, the unchanged complete manifest validator checks
the original manifest and full local asset set. Recovery repeats authentication
against the current policy, including any new version floor or target set, and
the running version. It validates the bound journal and
rehashes every file. Journal flags and payload checksums never authorize recovery.

Linux administrators can authenticate both DEBs, install the candidate, and
roll back on failure in one invocation with the
[managed Debian update controller](runbooks/UPGRADE_AND_ROLLBACK.md#managed-debian-package-updates).
On x86-64 RPM hosts, the [managed RPM updater](runbooks/UPGRADE_AND_ROLLBACK.md#managed-rpm-package-updates)
authenticates both RPMs, checks the exact installed predecessor, and retains an
offline rollback package.
The [managed Windows MSI updater](runbooks/UPGRADE_AND_ROLLBACK.md#stage-and-apply-in-one-command)
can stage both stock x64 MSIs and apply the upgrade in one elevated invocation.
It binds the install to the exact predecessor and checks the installed result
after Windows Installer completes its transaction. Administrators can also
verify the staged pair with [managed MSI preflight](runbooks/UPGRADE_AND_ROLLBACK.md#managed-windows-msi-preflight)
before applying it.

On POSIX, use an existing empty private staging directory outside `ROW_HOME`,
with current owner and mode 0700. The policy file must be regular, unlinked and
not writable by other users; root-owned policy is permitted on POSIX. Path
symlinks/reparse points, hard links, unknown files and interrupted partials are
refused. The real cross-process `exclusive_file_lock` covers the stage and all
revalidation. POSIX metadata checks do not protect against a compromised
same-user process or privileged host.

Windows x64 Python can use authenticated staging and recovery on a local NTFS
volume when the private-storage checks pass. Other Windows Python architectures
refuse before policy bytes, root creation, lock bytes or payload. The disabled
example still needs operator-configured trust settings.

The Windows source requires the current process token and refuses an impersonated
thread. It retains local NTFS ancestor and named-file handles without delete
sharing, with exact owner-only private DACLs, descriptor-to-name identity checks
and validation through lock, writer, recovery and full-manifest scopes. The final
verification handles also deny write sharing. The policy
file and its parent require the private boundary too; a public key in a permissive
policy file does not waive that requirement. Existing direct stage entries are
qualified before a receiving journal or lock byte. Only a missing explicit stage
leaf may be created exclusively; current state directories, existing owners and
DACLs are never rewritten by these commands.

An explicit `ROW_HOME` must match its original local selection without expansion
or aliases. Without it, the selected current RoamingAppData home must match the
current/default Roaming and Local known-folder observations and any `APPDATA`
selection. The stage stays outside the observed home. Conservative ancestor
owner/write checks can refuse ordinary system-drive ancestry, including an
unqualified TrustedInstaller owner or raw grants to other identities. These
checks apply to each invocation. The hosted qualification exercised the actual
default-path selection and denial for a separate unprivileged identity.

The Windows private NTFS qualification workflow uses a disposable hosted runner
and a public canary. It exercises exclusive stage creation, writes under an
owner-only ACL, retained-handle delete sharing, rename identity, and hard-link
refusal. It also uses a temporary standard local account to prove that Windows
allows read, write and delete opens of a control file and denies the same opens
of the private canary. Separate x86 and x64 jobs compare the ctypes structure
layouts against the installed Windows SDK. The NTFS drill uses the real
workspace-home selection and stage lock, interrupts the staging transaction
before its final journal write, then verifies recovery and tamper refusal. It
uses the real Ed25519 verifier with an ephemeral key, checks rejection under a
different key, and verifies the complete fixture asset set after recovery.
The public staging entry points fetch the signed fixture over verified
loopback HTTPS and recover it offline. Production updater qualification still
requires signed release artifacts, an installation and rollback.

HTTPS uses certificate and hostname verification, TLS 1.2 or later,
credential-free requests, disabled environment proxies, identity encoding and a
bounded explicit redirect policy. Manifest, per-asset, asset-set, chunk and
collection limits are enforced. A checked operation deadline and socket timeouts
bound work at checkpoints; synchronous DNS, file I/O, fsync, signature verification
and the existing complete validator are not independently preempted. Socket
reads can finish after the checked deadline, which then refuses success. This is
not an OS-enforced wall-clock or power-loss guarantee.

Writes publish an initial `receiving` journal, the original manifest and every
asset before a `staged` journal. Complete files with a receiving journal can be
reverified. A failed download closes its response; partial files are retained and
refused rather than erased or trusted. To retry incomplete staging, inspect and
retain its evidence, then use a fresh private directory. These commands return
`install_permitted: false` even when authentication and staging succeed.

Production installation still requires platform-specific verified package
signatures/installer adapters, a trusted version floor and target closure, a
complete offline encrypted pre-upgrade state snapshot, writer quiescence, crash
recovery and an actual prior-binary plus encrypted-state restore/decrypt drill.
Reinstalling an older binary alone cannot roll back a migrated vault. These
requirements need end-to-end evidence on the supported deployment targets.

RDP, VNC, X2Go, SPICE, serial, and other protocol sessions delegate to native
system clients. Treat `row doctor` as a post-install preflight, then deploy the
approved clients, versions, certificates, and host-key policy through your OS
package-management or endpoint-management platform. A green package install is
not evidence that every protocol client is installed or usable.

## Offline Workstation Recovery

`row export` exports profiles. To retain the complete workstation state, use
the encrypted offline workspace backup with the security extra installed. Close
all other ROW GUI, Web and CLI processes and stop managed server/X11 helpers
before acknowledging `--offline`; the backup does not suspend active writers.
It acquires all five known store locks and the locks of managed runtime records
that already exist, then rejects detected inventory changes. This does not
provide an online snapshot guarantee.

```sh
row workspace backup --out /secure-backups/workstation.rowbak --offline
row workspace restore --backup /secure-backups/workstation.rowbak --destination /private/workstation-restored --offline
```

Both commands use the current `ROW_HOME`; the restore destination must be a new
direct sibling of that home. Prompts keep the backup passphrase out of command
arguments. For automated recovery drills, `--passphrase-env ENVIRONMENT_NAME`
reads a separately provisioned secret variable. Retain that passphrase securely;
the encrypted archive cannot be recovered without it.

The versioned authenticated archive preserves raw profiles and group defaults,
vault ciphertext, layouts and splitter sizes, snippets, macros, browser settings,
unknown regular plugin state and empty directories. Known advisory lock files and recognized
ordinary write staging files are omitted. Verified predecessor recovery copies
are retained. Archives are bounded to 64 MiB of file data and 10,000 entries and
reject linked, reparse, special, hard-linked and nonportable paths. POSIX restore
permissions are owner-only, preserving the owner executable bit. Windows privacy
requires an operator-secured destination parent DACL so the new staging and
restored directories inherit private access; `chmod` does not verify that ACL.
The result explicitly reports `windows_acl_verified: false`.
External identity keys, served roots, machine policy and host runtimes remain
separate recovery dependencies.

Restore validates the entire authenticated manifest before staging a new home,
then verifies the restored bytes before installing that directory. The original
home is retained. Inspect the restored stores and decrypt a known vault item in
an isolated drill before selecting the restored `ROW_HOME` for normal use. Keep
the archive private and encrypted at rest; CI retains only sanitized recovery
results, never archive payloads or passphrases.

For a rollback to an older release, restore the snapshot taken before the
upgrade. Current vault writes migrate earlier vaults to format v3; v1.0.24 cannot
read that newer format. Reinstalling an older executable over a newly written
vault is insufficient. Native installer upgrade and rollback must additionally
be verified on the actual operated host; released-wheel compatibility evidence
does not prove native installer lifecycle or platform trust.

Managed shutdown binds a saved process to its native creation identity. Windows
uses the same verified process handle for termination and exit confirmation;
Linux uses a verified process descriptor. Stale or unverifiable legacy records
are refused. Start and stop serialize changes to each lifecycle record; a repeat
start refuses an active or ambiguous record before changing authorization files
or launching another child. A `started` record confirms child ownership;
listener readiness requires the separate service or X11 probe. Other POSIX hosts can stop retained, unreaped children in the
running GUI; separate-process shutdown requires a supported native mechanism
or the host's process manager. A failed shutdown retains the lifecycle record
and prevents an offline snapshot of that active or ambiguous helper.
Owned POSIX child management requires default `SIGCHLD` handling and reaping
through the retained `Popen` object. Cleanup uses a bounded shutdown deadline
and refuses uncertain ownership.

## Team Data

Private-state writes retain a secured predecessor while committing a replacement.
If permissions cannot be verified after replacement, the writer restores the
previous bytes and reports failure. If the OS prevents recovery, the error names
the verified `.<name>.rollback.*.tmp` copy to retain for operator recovery. Stop
writers before investigating, preserve that copy, and verify its permissions and
contents before restoring it. A recovery error never indicates a successful save.

The directory team-sync backend is a file-backed metadata exchange intended
for a single trusted shared filesystem. It does not provide identity,
authorization, audit retention, high availability, distributed stale-lock
recovery, or a credential store. Do not use it as an enterprise source of
truth; use a managed configuration service for concurrent teams.
On POSIX, pre-provision the root and its parents, with the root configured as a
non-world-accessible, user/group-rwx setgid directory owned by the intended
team group. The application creates no POSIX path components, will not select a
GID, and rejects records or locks that do not inherit that group.
