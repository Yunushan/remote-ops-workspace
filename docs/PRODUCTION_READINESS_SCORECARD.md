# Production Readiness Scorecard

This scorecard maintains the numeric assessment of how close the project was
to a production release at its last formally scored source checkpoint. The
current release evidence is recorded separately below. It complements the
pass/fail gate in [`docs/PRODUCTION_READINESS.md`](PRODUCTION_READINESS.md)
with a weighted score so progress can be tracked over time. The itemized work
to close each gap lives in
[`docs/PRODUCTION_READINESS_BACKLOG.md`](PRODUCTION_READINESS_BACKLOG.md).

Two independent numbers are reported:

- **A. Engineering production-readiness score (0-100)** — a weighted quality
  measure of the source, security, CI, and release engineering at the assessed
  source checkpoint.
- **B. Strict certification gate (`make production-readiness`)** — the project's
  own evidence gate, which is pass/fail per gate and is only ever `100/100` when
  every external prerequisite is proven. It is **not** a percentage.

The two must not be conflated: a high engineering score never closes a
certification gate, and no gate may be relaxed, fabricated, or inferred from a
green build.

## Current checkpoint (2026-12-10)

| Field | Current evidence |
| --- | --- |
| Main and release source | [`a8403a8269ef9d34378cd18b4e25df3bda0a94dd`](https://github.com/Yunushan/remote-ops-workspace/commit/a8403a8269ef9d34378cd18b4e25df3bda0a94dd) |
| Release | [v1.0.34 unsigned preview](https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.34), published 2026-12-10 |
| Main CI | [Push run, attempt 2](https://github.com/Yunushan/remote-ops-workspace/actions/runs/48534049997/attempts/2) passed on the release commit. The exact-SHA readiness validator passed. |
| Release workflow | [Run 48543678916](https://github.com/Yunushan/remote-ops-workspace/actions/runs/48543678916) passed all 10 jobs. All 48 downloaded files matched the GitHub asset digests. The eight published checksum files accounted for the other 40 assets. All 48 SLSA attestations verified against the exact release tag, source SHA, and publishing workflow attempt. |
| Windows x64 native ZIP | Downloaded SHA-256 `eb37665570117d09f48c1fb81f9953fa0d2df6ad9bf7e18198856a7a98630293` and GitHub build attestation both verified against the release tag and commit. |
| Windows x64, x86, and ARM64 MSIs | All three downloaded MSIs matched their GitHub SHA-256 digests and published checksum files. Exact-tag SLSA provenance verified for each installer. Windows Installer metadata matched version 1.0.34 and the advertised architectures. Authenticode reports all three as unsigned. |
| macOS Intel and Apple silicon installers | Downloaded both DMGs and both PKGs. All four byte-level SHA-256 digests matched GitHub and the published checksum files. GitHub-hosted SLSA provenance verified against the exact tag, source commit, and versioned preview workflow. Developer ID signing and notarization remain pending. |
| Debian amd64 and arm64 packages | The packaged launchers matched the installed executable bytes. Both loader reports bound the published DEB digest and release run, and covered version, platform inventory, and vault initialization. |
| Repository governance | The authenticated exact-tag audit passed the branch protection, required check-suite, and tag immutability checks. The independent signed governance proof is pending. |
| Protected platforms | **0/4** accepted: `linux-i386`, `linux-armhf`, `windows-xp-native-x86`, `windows-xp-native-x64` |
| Strict MobaXterm articles | **0/8** accepted: `embedded-server-suite`, `embedded-x-server`, `macro-recorder`, `moba-text-editor-diff`, `mobapt-unix-runtime`, `professional-deployment`, `shared-authenticated-transport-terminal-grid`, `ssh-browser-26-4-smartcard` |
| Production certification | **Pending.** Production signing, independent redistribution and governance approvals, protected-host records, and strict parity evidence remain open. |

Read-only Windows Installer inspection of the published v1.0.34 MSIs
matched the embedded CLI launcher on x86, x64, and ARM64 to the bytes in
the corresponding native ZIP. The two desktop MSIs also contained the
same GUI bytes as both portable entry points. All five PE architectures
matched the advertised targets. The compiled MSI tables passed upgrade
ordering, downgrade refusal, rollback, and exact-predecessor checks.
The audit did not run an installation or a cross-version upgrade.
[Windows release artifacts](https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.34)

A separate offline Windows Sandbox rehearsal installed the published
x64 v1.0.33 MSI and upgraded to v1.0.34 with the expected predecessor
specified. Both inputs matched their GitHub asset hashes and tag-bound
build attestations. The upgrade removed the old registration and
installed the exact v1.0.34 CLI and GUI bytes. The installer refused
an upgrade with rollback disabled and refused a downgrade. Repair
preserved the v1.0.34 registration and launcher hashes, and uninstall
removed both. In a separate guest, Application Control blocked the
v1.0.33 CLI after installation, so the rehearsal did not verify
workspace data or GUI startup. It does not qualify signed MSI recovery.
[v1.0.33 preview](https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.33)

A second offline Windows Sandbox run used the repository's installer
callback to cancel the v1.0.33 to v1.0.34 x64 upgrade after removal had
started and the old launcher was absent. Windows Installer returned
1602. The original product and package registration, launcher path,
and CLI and GUI hashes were restored, and the v1.0.34 product was
absent. Retrying the same v1.0.34 MSI succeeded and replaced the old
registration with the expected launchers. Both release MSIs were
unsigned previews. The result covers installer transaction rollback
and retry. The signed recovery gate, workspace backup and restore, and
application startup remain open.

A separate native Windows rehearsal ran the published v1.0.33 and
v1.0.34 Python wheels in isolated CLI processes. The exact released
wheels created encrypted backups before and after changing the
workspace. v1.0.34 restored both snapshots after the original was
corrupted, and v1.0.33 decrypted the vault in the restored predecessor
snapshot. Profiles, group defaults, layouts, snippets, macros, browser
preferences, and opaque plugin files matched their snapshots. The
recovery commands refused a wrong passphrase, tampered ciphertext,
and an in-place restore. The test used the wheel entry points. Recovery
through signed installed MSI launchers remains open.

The Debian loader audit rejected build-runner paths. The traces showed host
glibc and bootstrap zlib, plus bundled Python and zlib. Vault initialization
also loaded the packaged OpenSSL libraries and cryptography extension.
[Linux loader artifacts](https://github.com/Yunushan/remote-ops-workspace/actions/runs/48543678916#artifacts)

The [tagged XP candidate workflow](https://github.com/Yunushan/remote-ops-workspace/actions/runs/48534108911)
built both unsigned candidates. Their checksums, PE architecture, and source
receipts passed local verification. The x86 candidate passed version,
loopback TCP, and profile-policy checks on Windows 11. Local Windows
Application Control blocked the x64 candidate. Both XP guest runs remain
pending.

Local rehearsals installed the published v1.0.34 wheel after verifying its
SHA-256 and exact-tag GitHub build attestation. The fixtures verified timed
macro replay and cancellation, saved macro replay after reopening, SFTP
editing with both overwrite refusals, three channels on one authenticated
SSH connection, terminal resize and Vim alternate-screen restoration. The
Professional policy fixture verified the SSH lock in the CLI, GUI, launcher,
profile editor, Quick Connect, and Web/PWA. Signed installer and update
publication are still pending.
[Published wheel](https://github.com/Yunushan/remote-ops-workspace/releases/download/v1.0.34/remote_ops_workspace-1.0.34-py3-none-any.whl)

The downloaded Debian amd64 and arm64 packages do not include the optional
Xvfb runtime, offline MobApt cache, or separate embedded server bundle.
These rehearsals did not generate accepted registry records.

A separate local AMD64 candidate used the tagged v1.0.34 source, the
native output-directory fix, and cached Debian runtime inputs. Its DEB
SHA-256 was `49011bf16241bc6d3c984ac1e0b18dddb90a434995e1f7954c5addcc39207f6a`.
The installed cache ran `tree` offline, the packaged Xvfb forwarded a
graphical window over SSH, and eight isolated clients passed against the
embedded server runtimes, including NFS in a disposable Linux guest.
The DEB, RPM, AppImage, tarball, and manifest all passed their checksum
checks in an absolute destination outside the build checkout.

A local Windows Qt renderer benchmark used three runs per scenario with
roughly 0.5 MiB of queued shell output. Grouping text by style and limiting
each render turn and the synchronous exit drain to 16 KiB reduced the
longest observed event-loop gap from 68 to 40 ms for plain output, 93 to
55 ms for ANSI output, and 142 to 43 ms for an ANSI exit backlog.
The colored burst still drained in about 1.2 seconds. These are local
renderer measurements on the readiness branch.

The first v1.0.34 publication run stopped before package builds because
GitHub cancelled the macOS 15 Python 3.15 job before it received a runner.
The failed-job retry passed, and a fresh publication run used the same
immutable tag.

The local readiness branch through `4640d91` passed quick verification,
including six native Windows GUI renders, Ruff, and the Linux, Windows,
and macOS non-GUI typing checks. The source release build used hash-pinned
bootstrap tools and passed the source-artifact inventory check. A clean
Windows install of the built wheel passed CLI version, hosted Web/PWA,
and live no-store policy checks. The standalone Web/PWA ZIP passed Chrome
profile creation and offline reload after the local packaging fix.

A local Windows Python 3.14.7 suite run executed 9,139 tests with 171
skips and reported no test failures. The first coverage report found five
uncovered terminal input-method branches. A focused rerun covered those
branches without product source changes. The combined coverage report
passed the repository verifier at 100% aggregate and branch coverage.
The seven Qt ownership and scroll-lifetime cases also passed directly on
Windows. The later complete suite on local commit `64633db` passed
9,140 tests with 173 skips and reached 100% aggregate and branch coverage
in one run. Hosted receipt checks still require the GitHub coverage runner.

A separate native Windows ConPTY test sent Ctrl+C while a disposable
child emitted ANSI alternate-screen redraws. All six trials on tagged
`a8403a8` and all six on local `ac8eccd` restored the primary screen
and round-tripped the next input line. The worst event-loop gap in the
bursts fell from 50.6 ms to 29.4 ms. Interrupt-to-primary-frame times
overlapped across the two builds. This test used a local child and the
native shell transport path. Remote SSH and the published installer were
outside this test's scope.

The published v1.0.34 wheel also passed an offline hardware-accelerated
KVM rehearsal. Debian booted its i686 PAE kernel with an i386, 32-bit
userspace, glibc 2.36, and Python 3.14.10. The guest matched the published
wheel digest, installed it, and passed version, platform inventory, and
first-run initialization.

A second offline KVM rehearsal built the i386 DEB, RPM, AppImage and portable
archive from the exact tagged source. The build used verified locked inputs,
including locally cached native wheels bound to the pinned source hashes.
Strict artifact validation passed, and DEB, RPM and AppImage passed install,
verify, upgrade and uninstall. The extracted portable launcher reported the
expected i686 architecture and v1.0.34 version. Exported package checksums
matched. In a separate KVM drill, each of DEB, RPM, and AppImage retained
a fixture SSH profile and a readable encrypted vault entry through the
v1.0.31 to v1.0.34 upgrade and v1.0.31 rollback. The six installer
inputs matched their recorded digests. Protected acceptance still requires
the signed release and its collector-bound evidence.

An offline single-vCPU ARMv7 QEMU guest built the v1.0.34 armhf native
packages from tagged commit `a8403a8` after a multi-vCPU guest run
failed in a PyInstaller subprocess. The exact dependency lock and strict
artifact checks passed. DEB, RPM and AppImage passed install, verify,
reinstall and uninstall. The portable launcher reported armhf and v1.0.34,
embedded the expected CPython 3.14.10 library, and initialized an encrypted
vault. The exported artifacts matched their checksums. A separate offline
ARMv7 drill verified that DEB, RPM and AppImage each preserved an SSH profile
and a readable encrypted vault entry through v1.0.31, v1.0.34, and rollback
to v1.0.31. All six installer input digests matched. Protected armhf
acceptance still requires a native ARM builder and collector evidence for
a signed release.

Local Windows x64 builds from `dac70ff` embedded CPython 3.14.10.
The frozen CLI passed version, profile creation, and encrypted vault
initialization. Windows Application Control blocked the unsigned frozen
GUI with error 4551. With Qt and PyQt 6.12.1, the source GUI passed eight
native OpenSSH and ConPTY loopback tests, including password authentication
and monitoring.

A later local Native toolbar fix removed a stylesheet width override
that hid search after preset switches. At 100%, 125%, 150%, and 200%
effective Windows Qt scale, all tested controls stayed reachable after a
Native to MobaXterm-style to Native round trip with a local shell open.
Control heights matched a fresh launch and a separate process restart.
All six presets passed native rendering checks. This evidence covers
the source GUI and local shell. Frozen GUI and installer checks remain
open.

The **82/100** score below is the last formally scored engineering assessment,
from 2026-11-25 on the v1.0.28 candidate commit. A new weighted score requires
an area-by-area assessment of current evidence.

## Last numeric assessment record

| Field | Value |
| --- | --- |
| Assessed on | 2026-11-25 |
| Version | 1.0.28 candidate |
| Assessed `main` commit | [`b4f730793ff58b6f4eccff147e35cd833ff1aa39`](https://github.com/Yunushan/remote-ops-workspace/commit/b4f730793ff58b6f4eccff147e35cd833ff1aa39) |
| Overall engineering score | **82 / 100** |
| Strict certification gate | **Pending a signed, release-bound audit** |
| Release status | v1.0.28 is untagged. The previous version has an [unsigned preview](https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.27). |

PR #194 completed the GUI and CLI refactor tracked as M3. The three-point
increase on November 23 reflected the merged code, complete branch coverage
and native GUI interaction tests. The release CI verifier accepted attempt 2
of the push workflow on the assessed commit.
[Merged changes](https://github.com/Yunushan/remote-ops-workspace/pull/194) · [Accepted main CI attempt](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/attempts/2)

The November 25 retry closed the remaining code-quality point on the same
commit. Windows x64 and Linux x64 passed with Riverbank's PyQt6 preview
`6.12.2.dev2611241405`. Intel macOS had passed with preview
`6.12.2.dev2611151023`. All three jobs used Qt `6.12.0` and passed rendering
and interaction checks for all GUI presets.
[Forward compatibility attempt 2](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45178873700/attempts/2)

## A. Engineering production-readiness score

| Area | Weight | Score | Basis |
| --- | --- | --- | --- |
| Code quality and tests | 15 | 15 | Main CI, CodeQL and the Ubuntu browser qualification passed. The coverage job passed 8,946 tests with 100% statement and branch coverage. The scheduled forward-compatibility workflow passed with PyQt6 bindings newer than the release pin on Windows x64, Linux x64 and Intel macOS. [Coverage](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137702174949) · [CodeQL](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170611005) · [Browser](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610989) · [Forward compatibility](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45178873700/attempts/2) |
| Runtime security | 20 | 20 | The earlier runtime integrity, input validation, FTP, and plugin fixes remain in place. X11 servers now require explicit TCP opt-in, including the Windows TCP-only backends that require it to serve X clients. [PR #183](https://github.com/Yunushan/remote-ops-workspace/pull/183) |
| Supply chain and CI | 15 | 15 | Main CI verified build provenance and a CycloneDX SBOM for the smoke-tested Web/PWA image `sha256:2c192195e126257d618ea3c92220c61f4e335822343b41a3336cb772d17002df`. Live end-to-end verification of a published installer requires the first certified release. [Provenance](https://github.com/Yunushan/remote-ops-workspace/attestations/71079485) · [SBOM](https://github.com/Yunushan/remote-ops-workspace/attestations/71079494) · [Verification](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137681726182) |
| Release and distribution | 15 | 5 | Seven native v1.0.28 candidates passed on the assessed commit across Windows x64, x86 and ARM64, Linux x64 and ARM64, and macOS Intel and Apple silicon. Production signing and independent redistribution approval for the exact artifacts remain open. [Merged-commit native matrix](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45180801759) · [Compliance policy](../configs/release_compliance_policy.json) |
| Platform and parity evidence | 10 | 3 | The protected platform registry has 0/4 accepted targets. The strict MobaXterm registry has 0/8 accepted articles. [Platform registry](../configs/platform_verified_evidence.json) · [Parity registry](../configs/mobaxterm_parity_evidence.json) |
| Operability and observability | 10 | 9 | The Windows NTFS job verified authenticated staging and interrupted recovery. Debian upgrade and recovery passed on x64 and ARM64, as did RPM upgrade and rollback on x64. Cross-version Windows installer recovery still requires two genuinely signed MSI packages. [NTFS qualification](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170611006/job/137678852885) · [Linux x64](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45180801759/job/137713870303) · [Linux ARM64](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45180801759/job/137713870235) · [Signed MSI qualification](../.github/workflows/windows-msi-upgrade-qualification.yml) |
| Maintainability | 10 | 10 | Qt actions, session lifecycle, preset layouts and CLI commands now live in dedicated modules. Six desktop presets use a packaged stylesheet and settings. From the previous assessment, `gui.py` fell from 13,033 to 1,143 lines and `cli.py` from 3,472 to 1,725. Full coverage and native Windows rendering and interaction tests passed through the desktop entry point. [Merged refactor](https://github.com/Yunushan/remote-ops-workspace/pull/194) · [Native GUI interactions](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137702106015) · [Coverage](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137702174949) |
| Docs and governance | 5 | 5 | Retains the previously verified engineering controls. Public GitHub metadata confirms that `main` is protected and the `v*` ruleset is active with update and deletion restrictions. Release certification still requires the authenticated exact-tag audit and an independent auditor signature. [Tag ruleset](https://github.com/Yunushan/remote-ops-workspace/rules/24350907) |
| **Total** | **100** | **82** | |

The assessed commit supports source use and unsigned-preview distribution.
A certified release requires the evidence below.

### Score bands

| Band | Meaning |
| --- | --- |
| 0-49 | Prototype. Do not distribute. |
| 50-69 | Preview-quality source. Usable by developers with caveats. |
| 70-84 | Production-capable source and release engineering, pending external certification. |
| 85-94 | Production-ready engineering with minor residual items. |
| 95-100 | Fully certified: signed, independently approved, evidence-complete release. |

## B. Strict certification gate at the last numeric assessment (`make production-readiness`)

| Gate | State | Blocker type |
| --- | --- | --- |
| Production maturity | Production/Stable metadata passes for v1.0.28. Certification still requires an exact tag and SHA. | internal |
| Quality and product workflows | Exact-main CI passed for the assessed commit. Repeat the release audit at the tagged SHA. | internal |
| Default release artifacts | v1.0.28 has native candidate builds. | depends on signing and promotion |
| Certified-inventory provenance | Requires the immutable release and its successful production-promotion attempt. | depends on promotion |
| Third-party redistribution and realized runtime | blocked | external: independent approver + Ed25519 key |
| Production signing | blocked | external: Windows and macOS certificates |
| Protected platform parity 4/4 | 0/4 | external: real i386, armhf, XP x86, XP x64 hosts |
| Strict MobaXterm depth 8/8 | 0/8 | internal evidence work + independent review |
| Repository governance | Protected branch and active tag ruleset confirmed. The authenticated release-bound audit and trusted auditor key remain open. | repository access and independent auditor |

The authoritative gate definition and command are in
[`docs/PRODUCTION_READINESS.md`](PRODUCTION_READINESS.md) and the
`production-readiness` target in [`Makefile`](../Makefile).

## Completion path

The ordered, ID-tagged backlog is in
[`docs/PRODUCTION_READINESS_BACKLOG.md`](PRODUCTION_READINESS_BACKLOG.md). The
current path:

1. Docs and hygiene backlog items (H1-H4) -> done
2. Security fixes S1-S5 with tests -> done
3. Typing config and structured logging (M1, M2) -> done
4. Runbooks, installer verification and container SBOM (O1-O3) -> done
5. GUI and CLI decomposition (M3) is complete. Qualify cross-version Windows installation and rollback when signed MSI artifacts are available.
6. Prepare Windows and macOS signing (E1), independent compliance approval (E2), and independent tag-governance attestation (G2).
7. Qualify the four protected hosts and obtain independent review for the eight MobaXterm articles (P1-P2).
8. Certify and audit the exact tagged release (G1, G3).

Certification requires the signing, review, host, and release evidence in
steps 6-8. See the backlog for the owner's production scope decision (D1).

## Progress log

| Date | Change | Score | Gate |
| --- | --- | --- | --- |
| 2026-10-17 | Baseline assessment; created scorecard and backlog | 64 | 0/9 |
| 2026-10-17 | Phase 1 docs/hygiene (H1-H4): `.gitignore` churn patterns, `CHANGELOG.md`, expanded `docs/ARCHITECTURE.md` | 64 (unchanged; documentation and hygiene only) | 0/9 |
| 2026-10-17 | Phase 2 security: S2 (XML import size cap + DOCTYPE/ENTITY rejection) and S4 (minimum FTP password length), both with tests; full suite re-run at 100% line/branch coverage | 64 (unchanged; two low/medium hardening items, not a scored area shift) | 0/9 |
| 2026-10-17 | Phase 2 security: S1 (packaged server/X-server runtime hash verified at launch), S5 (opt-in plugin loading with `ROW_ENABLE_PLUGINS`/`ROW_PLUGIN_ALLOWLIST`), S3 documented (Windows TCP listener is a disclosed backend limitation); Phase 4 O1/O3 runbooks added. Full suite 6818 passed, 98 skipped, 100% line/branch coverage | 67 | 0/9 |
| 2026-10-17 | M1: installed `mypy` 2.3.1, confirmed the whole `src` tree is mypy-clean on linux/win32/darwin, lowered `GUI_ERROR_BASELINE` 382 -> 0, added an advisory `[tool.mypy]` config, and fixed the real `paths.py:54` error the stricter default python version exposed | 69 | 0/9 |
| 2026-10-17 | M2: added `logging_setup.py` (stdlib logging with a redacting formatter), wired `--log-level`/`ROW_LOG_LEVEL` into `cli.main`, and a redacted public-bind warning in `web_server`; new module pinned in the catalogue inventory. Full suite 6821 passed, 98 skipped, 100% line/branch coverage | **70** | 0/9 |
| 2026-11-14 | Published image provenance and SBOM, installer verification, native recovery, GUI extraction, and live governance advanced the assessment on `cedf1e0`. | **75** | Pending release-bound audit |
| 2026-11-17 | Windows X11 TCP opt-in, NTFS private-staging qualification, and shared Qt menu and Quick Connect extraction verified on `a1d14f1`. | **78** | Pending release-bound audit |
| 2026-11-22 | The merged Qt dependency updates passed all 74 hosted checks on `4b1f02a`, including GUI interaction, coverage and image attestation. | **78** | Pending release-bound audit |
| 2026-11-23 | Merged the GUI and CLI decomposition on `b4f7307`. Native GUI interaction and full statement and branch coverage passed on main. | **81** | Pending release-bound audit |
| 2026-11-25 | Hosted forward-compatibility checks passed with newer PyQt6 bindings on Windows x64, Linux x64 and Intel macOS on `b4f7307`. | **82** | Pending release-bound audit |
| 2026-12-09 | Rechecked v1.0.32 main CI, all 10 preview workflow jobs, local quick verification, and the published Windows x64 artifact. The registries still accept 0/4 protected platforms and 0/8 strict MobaXterm articles. | Last numeric score: **82** (not recalculated) | Certification incomplete |
| 2026-12-10 | Verified the v1.0.34 publish run, all 48 asset digests, the Windows x64 ZIP attestation, both Debian loader reports, the unsigned XP candidate receipts, and exact-tag repository governance. | Last numeric score: **82** (not recalculated) | Certification incomplete |

## How to re-score

After each backlog step, or when asked for a fresh assessment:

```bash
python scripts/verify.py --quick --lint
python scripts/check_non_gui_types.py
python scripts/check_docs.py
python scripts/check_release_maturity.py --release-tag <tag>
python scripts/check_platform_verified_evidence.py --registry configs/platform_verified_evidence.json --require-goal-targets --require-review-bundles --release-tag <tag>
python scripts/check_mobaxterm_parity_evidence.py --require-complete
```

Then:

1. Recompute each area score against the rubric above using the new evidence.
2. Update the assessment record (date, HEAD, scores) and the gate table.
3. Move completed items in the backlog to `[x]` with the PR or commit reference.
4. Never edit `configs/platform_verified_evidence.json`,
   `configs/mobaxterm_parity_evidence.json`, or
   `configs/release_compliance_policy.json` to move a score. Only real,
   independently produced evidence counts.
