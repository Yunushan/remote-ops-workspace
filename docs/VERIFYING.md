# Verifying The Project

## Local CI

Use Git and CPython 3.12 to match the hosted policy job. Python 3.14 also
works if Windows application control blocks a 3.12 mypy dependency. From the checkout
root, create a development environment once. On Windows PowerShell run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt --constraint requirements-release.txt
.\.venv\Scripts\python.exe scripts/local_ci.py quick
```

On Linux or macOS run

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt --constraint requirements-release.txt
python scripts/local_ci.py quick
```

Use the environment's Python for all three commands. Each stops on failure
and prints its elapsed time. The Make targets use the active Python.

| When | Command | What runs |
| --- | --- | --- |
| Before a commit | `python scripts/local_ci.py quick` or `make ci-quick` | Ruff across source, tests and scripts, cleanup, documentation, security defaults, workflow contracts, catalogue hashes and command safety |
| Before a push | `python scripts/local_ci.py regression` or `make ci-regression` | Quick checks plus desktop dependencies, real offscreen GUI smoke, SSH monitoring, RDP, terminal and security tests, and tests selected from the changes |
| Before a PR | `python scripts/local_ci.py full` or `make ci-full` | Desktop, security and dev dependencies plus `python scripts/verify.py --production-quality`, including mypy, CLI smoke, real Qt renders and the full test suite |

The quick profile alone needs only `python -m pip install -r tests/fixtures/ci-fast.txt`
in an empty environment. The hosted preflight uses those same Ruff, pytest
and PyYAML versions. All profiles parse workflow YAML before running checks.
The full verification environment also pins mypy.

Regression compares the working tree to the merge base of HEAD and the local
`origin/main` ref. It includes new non-ignored files. Fetch main first if your
tracking ref is old, or select a local ref with `regression --base HEAD` to
check current edits. Nothing fetches automatically. Changed test files run
directly. Top-level Python modules and scripts add matching test files,
workflow edits add workflow tests, and Markdown edits keep the baseline.
Unknown inputs, large selections or an unavailable comparison run all tests.
Selection is a local heuristic. GitHub runs the full matrix on every PR to main
and every push to main after the fast gate passes.

### Optional Git hooks

The scripts do not install hooks or change Git settings. To test them without
committing or pushing, use a trusted checkout with a complete `.venv` and run

```bash
git -c core.hooksPath=scripts/hooks hook run pre-commit
git -c core.hooksPath=scripts/hooks hook run pre-push
```

The hooks check the current working tree, including
unstaged edits. They do not isolate a partially staged index or validate
other refs you might push. Keep the tree consistent with the commit under test.

To enable both for a trusted repository, first check
`git config --show-origin --get core.hooksPath` and check for existing hooks.
If none are in use, `git config --local core.hooksPath scripts/hooks` enables
quick before commit and regression before push across the repository's worktrees.
Undo that setting with `git config --local --unset core.hooksPath`. Hooks run
code from the checked-out branch, so use manual commands for untrusted changes.

### Hosted checks

GitHub Actions runs the quick profile before allocating the CI matrices.
The normal test matrix runs 20 jobs on pull requests and 32 on main.
Both run Python 3.10 through 3.15 on Linux and Windows x64 and 3.15 on
Linux and Windows ARM64. Both test 3.15 on macOS 15 and 26 on Intel and
Apple Silicon. PRs also run 3.10 on macOS 15 Intel and 3.12 on macOS 26
Apple Silicon. Main retains all 18 macOS combinations, including 3.10
and 3.11 on macOS 15 Intel and 3.12 through 3.15 on all four hosts.
The separate minimum Qt, optional dependency, packaging and Apple SDK
checks still run on both events.

The six Android emulator jobs depend on the shared Ubuntu mobile contract
tests. Each job still boots its own API level and checks the Web/PWA response.
Both Apple simulator jobs retain their host-specific checks.

The protected policy check fails explicitly if preflight fails. CodeQL and
the separate candidate and browser workflows remain independent. A newer PR
push cancels superseded candidate and browser runs. Manual candidate dispatches
and main browser evidence retain their previous behavior. Only the fast tools
and the two server runtime jobs cache pip downloads in CI. The latter still
verify both dependency locks with hashes. Releases, signing and publication
stay in their existing workflows. No workstation runner or local release token
is needed.

On Windows, tests and full verification prefer System32 so Git Bash's Unix
`find` cannot override the command used by the Windows batch tests.
The full profile uses the system Qt backend on Windows for font and
rendering checks. Run it in an interactive desktop session with
`QT_QPA_PLATFORM` unset. The focused regression tests use offscreen Qt.

## Windows coverage

CI also owns a dedicated branch-aware coverage gate. Reproduce it locally with
the same source scope, reports and minimum thresholds:

```bash
mkdir -p artifacts/coverage
python -m pytest -q \
  --cov=remote_ops_workspace \
  --cov-branch \
  --cov-report=term-missing \
  --cov-report=xml:artifacts/coverage/coverage.xml \
  --cov-report=json:artifacts/coverage/coverage.json \
  --cov-fail-under=100
python scripts/check_coverage_report.py \
  --report artifacts/coverage/coverage.json \
  --source-root src/remote_ops_workspace \
  --min-total 100 \
  --min-branches 100
```

The release-blocking coverage gate requires 100% aggregate line-and-branch
coverage and 100% pure branch-decision coverage. Any uncovered line or branch
fails the gate; this is a test-coverage requirement, not a claim that every
external platform or production signing prerequisite is complete. Repository
policy rejects reducing either threshold or making the job advisory. The
report validator checks the complete product module inventory and reconciles
the per-file counts with the totals before accepting the result.
CI retains XML and JSON reports for both successful and failed test runs so a
threshold result is auditable. The gate runs the full suite with the native Qt
Windows platform because instrumented PyQt6 application startup reproducibly
aborts on hosted Linux with both `offscreen` and Xvfb. This keeps the measured
source, tests, keyboard-focus behavior, branches and floors intact. Linux still
runs in the cross-platform matrix, while its separate live GUI job retains
validated `offscreen` screenshot and interaction artifacts.

The full verifier runs:

- `python -m compileall src tests scripts`;
- `python scripts/check_docs.py` for local Markdown links, required release docs and English/Turkish README snippet consistency;
- `python scripts/check_python_support.py` for the bounded CPython 3.10-3.15 metadata, installer, plugin-scaffold, documentation and release-blocking CI contract, including explicit release-candidate versus final-GA evidence and free-threaded exclusions;
- `python scripts/check_pyqt6_compatibility.py` for the installed PyQt6 binding, bundled Qt runtime, QtWidgets startup and forward-compatibility target contract;
- `python scripts/check_pyqt6_forward_workflow.py` for the scheduled/manual Riverbank prerelease workflow that exercises the PyQt6 target probe, all-preset GUI rendering, GUI interactions, and retained evidence uploads;
- `python scripts/check_production_deployment.py` for the production deployment boundary: localhost-only Web/PWA Compose exposure, container hardening, health monitoring, the source-bound destructive application-volume recovery gate and retained JSON validator, site-specific encrypted backup-and-restore limits, explicit unsigned-preview handling, and the non-enterprise team-sync limit;
- `python scripts/check_roadmap_truth.py` for roadmap truth checks, keeping shipped release phases, native smoke tests and implemented CLI workflows out of future-planned sections;
- `python scripts/check_ci_workflow.py` for CI workflow policy, including read-only checkout, lint-enabled verification, enforced 100% aggregate and 100% pure-branch coverage with retained XML/JSON evidence and a dedicated live PyQt6 render smoke job;
- `python scripts/check_non_gui_types.py` for the bounded production typing gate: every source module except the explicitly isolated `gui.py` debt must remain mypy-clean, while the GUI error count may decrease but cannot exceed its recorded baseline;
- `python scripts/check_release_truth.py` for repository identity, release workflow matrix, actual GitHub Actions `needs` dependency wiring, protected-platform checklist/hard-gate wiring, accepted-platform evidence import-before-build wiring, read-only accepted-platform evidence import permissions and documented artifact truth;
- `python scripts/check_release_toolchain.py` for pinned release constraints, workflow install commands and release toolchain metadata;
- `python scripts/check_release_matrix.py` for the machine-readable `configs/release_matrix.json` policy, default GitHub release jobs, script-supported native targets and platform-target release channels;
- `python scripts/check_platform_support_truth.py` for architecture and legacy support truth, including default-native, manual-script, Termux/Web and legacy Windows remote-target readiness claims;
- `python scripts/check_platform_parity_promotion.py` for Linux i386/armhf and Windows XP native-host promotion gates, keeping 100% readiness claims blocked until real builder, release, smoke-test, manifest and checksum evidence exists;
- `python scripts/check_platform_promotion_runbook.py` for the operator runbook in `docs/PLATFORM_PROMOTION_RUNBOOK.md`, keeping target ids, blockers, artifacts and validation commands aligned with `configs/platform_parity_promotion.json`;
- `python scripts/check_platform_promotion_artifacts.py --contract` for the executable strict artifact validation contract used after real Linux i386, Linux armhf or Windows XP native builder output exists; promotion artifact directories must be plain non-symlink paths without symlinked parent directories and must not point inside reserved repository/control directories, contained files must be plain non-symlink paths, ZIP/tar members must be safe relative non-link entries, and checksum/native-manifest references must be exact safe file names;
- `python scripts/check_platform_goal_local_evidence.py --root <staged-root> --release-tag v<project.version> --repository <owner>/<repo>` for a local four-target evidence preflight before registry promotion. It expects Linux and XP evidence under `<staged-root>/<target>/<release-tag>/artifacts`, with Linux `builder-identity-<target>.json` plus `native-smoke-<target>.log` in the same target/release directory and XP `xp-evidence.json` plus `xp-smoke-evidence/`; it runs the same artifact, Linux builder/smoke and XP evidence validators used by accepted-record generation. For Linux, `--linux-workflow-run-url`, `--linux-source-head-sha` and `--linux-source-run-attempt` remain available for a single explicit target, but all-target staged preflight must infer each target's run URL, source SHA and run attempt from `builder-identity-<target>.json`, which allows linux-i386 and linux-armhf evidence from separate self-hosted workflow runs while still requiring the smoke log to bind the same URL, source SHA and run attempt. For XP promotion, `--xp-source-workflow-run-url`, `--xp-source-head-sha` and `--xp-source-run-attempt` remain available for a single explicit target and must match `xp-evidence.json` when provided; when omitted, staged preflight infers those values from each target's XP `release_source`, allowing XP x86 and x64 evidence from separate self-hosted runs while still requiring every XP smoke proof to bind the same source run, SHA and attempt. All-target local preflight rejects explicit Linux/XP source override flags so one command-line value cannot stand in for multiple target records, and every local preflight rejects duplicate `--target` values so percentages cannot be inflated by repeated targets. Accepted XP records only count when those values match `release_asset_source`. Accepted Linux and XP records must use a strict artifact-only, symlink-free `--assets-dir`, without `--allow-extra-artifacts`, and the local root, default target/release staging directories plus explicit Linux/XP proof inputs must stay inside the declared `--root` and be plain non-symlink paths without symlinked parent directories. When `--repository` is supplied, every staged source workflow run URL must match that exact GitHub owner/name repository, and generated accepted-record local preflight commands must carry the repository derived from their release asset base URL. The all-target local preflight is strict-only; `--allow-extra-artifacts` is limited to one explicit `--target` for diagnostics and cannot represent protected-goal completion. XP preflight also requires the XP evidence JSON `artifact_validation.command --assets-dir` to match the staged artifact path being promoted;
- `python scripts/check_extended_platform_evidence.py` for the dispatch-only self-hosted Linux i386/armhf evidence workflow policy, including target/release-scoped queued concurrency, explicit clean checkout on self-hosted runners, early dispatch input validation and candidate accepted-evidence record generation in uploaded artifacts;
- `python scripts/check_extended_platform_dispatch_inputs.py --help` for the Linux i386/armhf evidence workflow dispatch validator that fails fast when the requested release tag, workflow ref name, release asset base URL or workflow run URL are malformed, when the workflow ref name is not the release tag, or when the release URL and run URL are bound to different GitHub repositories;
- `python scripts/check_platform_evidence_source_ref.py --repository <owner>/<repo> --release-tag v<project.version> --require-goal-targets` before dispatching Linux i386/armhf or XP evidence workflows; it resolves the tag to its commit, verifies the tagged project version, and rejects a release tag that does not contain both required workflow files or all four protected target options;
- `python scripts/check_platform_evidence_runner_readiness.py --repository <owner>/<repo> --require-goal-targets --require-idle` immediately before dispatching those workflows; it requires an administrator-authorized runner inventory read and reports only counts for matching i386, armhf and `xp-evidence` runner labels, requiring an idle runner for each target;
- `python scripts/make_extended_linux_evidence_bundle.py --help` for the Linux i386/armhf evidence bundle packer that revalidates candidate evidence against builder identity, builder/source run-attempt binding, exact single-occurrence native smoke-log proof lines including workflow run, source head SHA, sanitized host label, evidence run ID and observed-at UTC timestamp, release asset URLs and artifact SHA-256 values, then reruns the candidate `local_evidence_preflight_command` root against the exact artifact, builder and smoke files being bundled before writing a reviewable manifest, archive containing the hashed artifacts, and SHA-256 sidecar into a target/release-scoped plain non-symlink output directory without symlinked parent directories and with plain non-symlink outputs; target-bound Linux smoke also validates matching `GITHUB_SHA`, `GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT` and `GITHUB_REPOSITORY` when those GitHub Actions environment values are present;
- `python scripts/stage_extended_linux_evidence_upload.py --help` for the Linux i386/armhf source-artifact upload stager that copies only expected native artifacts, the finalized evidence record and review-bundle files into `platform-evidence-upload/<target>/<release_tag>`, requires the source and upload directories to include the target id and release tag as path segments, re-finalizes the staged review bundle against the accepted record before upload, preventing raw Linux builder output directories from being uploaded by wildcard, rejecting overlapping source/upload roots plus symlinked source/output parent directories, staging output roots, children and destinations, re-checking the post-copy staged output exact root file set plus pre-copy SHA-256 values, and requiring the workflow upload gate to use `if-no-files-found: error`, `include-hidden-files: false` and `retention-days: 90`;
- `python scripts/check_xp_native_evidence.py --contract` for the Windows XP x86/x64 native evidence JSON contract, including XP x86 SP3, Windows XP Professional x64 Edition SP2, plain non-symlink evidence JSON and evidence directory inputs without symlinked parent directories and outside reserved repository/control directories, an evidence JSON path that stays inside the evidence directory without symlinked path components, target-scoped sanitized `xp-x86-`/`xp-x64-` host labels and evidence run IDs, rejection of private host identity fields such as hostname/user/domain, contract-declared security update and CVE/advisory namespace marker lists, required tracked `scripts/xp_smoke_runner.cmd` per-smoke command provenance, runner-level target-scoped host label/evidence run ID prefix checks, strict `YYYY-MM-DDTHH:MM:SSZ` observation timestamp checks, lowercase 40-character source SHA checks, positive source run-attempt checks, source workflow URL shape validation with numeric GitHub Actions run id plus `GITHUB_SHA`/`GITHUB_RUN_ID`/`GITHUB_RUN_ATTEMPT`/`GITHUB_REPOSITORY` mismatch rejection when those environment values are present, canonical `--proof-file xp-smoke-proof/<smoke_id>.txt`, `--host-label`, `--evidence-run-id`, `--observed-at-utc`, `--os-name`, `--os-architecture`, `--os-service-pack` and required `--os-edition` bindings, plain non-symlink smoke evidence files, evidence-file `xp smoke target`/`xp smoke release`/`xp smoke id`/`xp smoke os name`/`xp smoke os architecture`/`xp smoke os service pack`/required `xp smoke os edition`/`xp smoke host probe command`/`xp smoke host probe output`/`xp smoke processor architecture env`/`xp smoke processor architecture w6432 env`/`xp smoke wmic os caption`/`xp smoke wmic os csdversion`/`xp smoke host label`/`xp smoke evidence run id`/`xp smoke observed at utc` proof-line binding and SHA-256 checks;
- `python scripts/check_xp_native_evidence_workflow.py` for the dispatch-only `.github/workflows/xp-native-evidence.yml` source-artifact workflow that uses target/release-scoped queued concurrency, explicit clean checkout on the self-hosted collector, prints the current workflow run URL, source head SHA and run attempt, waits for a non-empty and stable XP artifact/evidence file set staged onto a modern self-hosted `xp-evidence` collector, validates `scripts/xp_smoke_runner.cmd` proof captured on a real Windows XP host against that printed source metadata, then uploads `xp-native-evidence-<target>-<release_tag>` for release import;
- `python scripts/check_xp_native_evidence_dispatch_inputs.py --help` for the XP source workflow dispatch preflight that rejects mismatched release tags, workflow ref names that are not the release tag, cross-repository release URLs, placeholder paths, absolute paths, wildcard paths, workspace-root paths, reserved repository/control directories, hidden path segments and `..` traversal before staged XP evidence is read;
- `python scripts/make_xp_native_evidence_template.py --help` for the failing-by-default XP evidence bundle template generator used before real XP VM or host evidence is collected; the template output directory must be plain non-symlink without symlinked parent directories and must not point inside reserved repository/control directories, `xp-evidence.json`, `xp-smoke-evidence/` and generated smoke files must be plain non-symlink paths, and the XP evidence validator rejects leftover `TODO`, `placeholder`, `replace with real` and `template evidence` markers in the JSON or smoke files;
- Linux and XP accepted platform records must use staged workspace-relative non-hidden artifact validation `--assets-dir` values and exactly one `--strict`; artifact validation and local protected-goal preflight command records must contain only the known flags for that command and target; Linux and XP accepted command paths must include both the target id and release tag as path segments. Placeholders such as `<artifact-dir>`, `<target-artifact-dir>` or `<target-release-artifact-dir>`, wildcards, absolute paths including Windows drive paths written with forward slashes, workspace-root paths, hidden path segments and reserved repository/control directories are rejected outside documentation examples;
- `python scripts/make_xp_native_evidence_bundle.py --help` for the XP evidence bundle packer that validates XP evidence, the full candidate accepted-evidence record, its XP validation command, XP summary binding, release asset URLs and artifacts, then reruns the candidate `local_evidence_preflight_command` root against the exact XP artifacts, evidence JSON and smoke evidence directory being bundled before writing a reviewable manifest, archive containing the hashed artifacts, and SHA-256 sidecar into a target/release-scoped plain non-symlink output directory without symlinked parent directories and with plain non-symlink outputs;
- `python scripts/stage_xp_native_evidence_upload.py --help` for the XP source-artifact upload stager that copies only expected native artifacts, the finalized evidence record and review-bundle files into `platform-evidence-upload/<target>/<release_tag>`, requires the XP artifact, workflow evidence-output and upload directories to include the target id and release tag as path segments, re-finalizes the staged review bundle against the accepted record before upload, preventing raw operator-supplied artifact or evidence directories from being uploaded by wildcard, rejecting overlapping artifact/evidence/upload roots plus symlinked source/output parent directories, staging output roots, children and destinations, re-checking the post-copy staged output exact root file set plus pre-copy SHA-256 values, and requiring the workflow upload gate to use `if-no-files-found: error`, `include-hidden-files: false` and `retention-days: 90`; the workflow-generated XP evidence output root is target/release scoped as `xp-evidence-output/<target>/<release_tag>`;
- `python scripts/check_platform_verified_evidence.py` for accepted evidence registry records in `configs/platform_verified_evidence.json`, which are the only records that can promote Linux i386, Linux armhf or Windows XP native-host readiness and must include release asset URLs under the same release tag with exact safe URL filenames, release asset URL binding in the review-bundle manifest, review bundle release asset URLs under the same GitHub repository and release tag, finalized accepted-record release asset URL binding, a release-importable GitHub Actions artifact source containing the accepted native and review-bundle files with source head SHA and positive run-attempt binding, no conflicting accepted run attempts for one release source workflow run URL across protected-platform records, per-artifact SHA-256 digests, safe relative non-link native archive entries, exact safe checksum and native manifest file references, target architecture/format manifest binding, promotion config SHA-256 binding, exact top-level public record fields with no scratch/private extras, staged workspace-relative strict artifact validation paths, target/release-scoped Linux accepted command paths, Linux builder identity evidence plus its SHA-256, exact Linux builder identity, required tool path, host identity and security evidence fields with no scratch/private extras, sanitized target-scoped host identity, concrete `rpm`/`rpmbuild` tool paths and `sudo_non_interactive=true`, Linux builder/smoke runtime OS identity binding for non-empty `os_release`, `kernel_release` and `glibc_version` values, Linux security patch evidence with non-empty `security_update_channel` and `cve_review_reference` provenance that names a concrete update/advisory namespace such as security-updates, KB, USN, RHSA, DSA, CVE, GHSA or an HTTPS advisory, Linux native smoke summary binding for release/run/source head SHA, target architecture, userland bits, host identity, OpenSSL, TLS floor/preference, isolated legacy profile, profile-only legacy crypto scope, weak crypto disabled by default and modern defaults unchanged, exact single-occurrence Linux smoke proof-line binding, Linux native build/smoke command provenance, Linux native smoke evidence SHA-256, workflow dispatch input binding and release repository binding when applicable, Linux review-bundle smoke logs with command/release/architecture/host-label/evidence-run-id/observed-at/os-release/kernel/glibc/install/verify/upgrade/uninstall/final-pass proof lines, XP evidence bundle SHA-256, XP evidence validation command binding with staged workspace-relative non-hidden paths, XP evidence contract SHA-256, exact XP evidence summary, release-source, OS, toolchain, security, security patch, host identity and host toolchain fields with no scratch/private extras, XP host identity SHA-256, XP target-scoped sanitized `xp-x86-`/`xp-x64-` host identity and no private host fields, tracked `scripts/xp_smoke_runner.cmd` XP per-smoke command provenance, canonical XP smoke proof-file command binding, XP security smoke command provenance binding for security smoke IDs, exact single-occurrence XP smoke proof-line binding, canonical XP smoke host label, evidence run ID and observed-at UTC binding, canonical XP smoke OS identity and host-probe proof-line binding from `ver`, `%PROCESSOR_ARCHITECTURE%`, `%PROCESSOR_ARCHITEW6432%` and `wmic os get Caption,CSDVersion /value`, canonical XP smoke evidence-file summary binding, XP security patch evidence binding with non-empty `security_update_channel` and `cve_review_reference` provenance using the same concrete update/advisory namespace rule and XP security smoke proof-line binding when applicable, review bundle manifest/archive/SHA-256 sidecar digests, and safe relative non-symlink review-bundle ZIP entries. The registry check is finalized-only; candidate validation stays inside the generator, bundle and finalization commands before append;
- Linux smoke evidence rejects forbidden weak-security proof lines case-insensitively, so case variants such as `Native Installer Smoke Weak Crypto Global Default: TRUE` cannot satisfy the Linux native security gate;
- XP smoke evidence rejects forbidden weak-security proof lines case-insensitively, so case variants such as `Weak Crypto Global Default: TRUE` cannot satisfy the XP native-host security gate;
- `python scripts/check_protected_platform_goal.py --release-tag v<project.version>` for the four-target protected goal parity report. It reports the exact accepted/required count for linux-i386, linux-armhf, windows-xp-native-x86 and windows-xp-native-x64; malformed accepted records are reported as validation errors and are not counted in the displayed protected-goal percentage. Add `--show-requirements` for the per-target proof checklist, and `--require-records-complete` prints that checklist while failing until all four targets have accepted evidence for that release tag, one GitHub release repository, the target-specific release source workflow file, one release source head SHA and a positive release source run attempt in each record. When validating a publish-ready asset directory, use `--require-complete --assets-dir <release-assets-dir> --repository <owner>/<repo> --registry <signed-registry.json>` so the completed goal is bound to the downloaded release assets and the intended GitHub release repository instead of only registry state; `--require-complete` refuses to run without `--assets-dir` and `--repository`. Static readiness JSON keeps `release_asset_provenance_complete=false`, separates `record_complete` from `release_backed_complete`, and only the asset-backed protected goal gate can flip release-backed proof after finalized records, review bundles and native release bytes match. Mixed-tag, mixed-repository, mixed-source-head, stale-attempt or same-run-URL conflicting-attempt accepted records remain aggregate evidence only and cannot complete the protected goal parity block; the JSON and human reports expose selected release-scope source workflows, source run URLs, run attempts and any conflicting-attempt map separately from aggregate accepted evidence so operators can see which records are counted toward the displayed percentage;
- `python scripts/check_platform_verified_evidence.py --require-goal-targets --require-review-bundles --release-tag v<project.version>` for the strict XP-native/Linux-i386/Linux-armhf parity gate; this is expected to fail until all four protected accepted evidence records are present for that exact release tag and finalized with review-bundle digests, and `--require-goal-targets` refuses to run without `--release-tag`;
- `python scripts/verify.py --quick --no-cli-smoke --require-platform-goal-targets --release-tag v<project.version> --platform-review-bundle-dir <bundle-dir> --release-assets-dir <release-assets-dir> --release-repository <owner>/<repo> --platform-evidence-registry <signed-registry.json>` for the full strict platform-goal promotion path, including the standalone protected asset gate `python scripts/check_protected_platform_goal.py --release-tag v<project.version> --require-complete --assets-dir <release-assets-dir> --repository <owner>/<repo> --registry <signed-registry.json>`, tag-scoped accepted evidence checks and release-source import dry-run with `python scripts/import_platform_evidence_artifacts.py --release-tag v<project.version> --require-goal-targets --out-dir <release-assets-dir> --dry-run --verify-source-run --repository <owner>/<repo> --registry <signed-registry.json>` to prove accepted records are importable, bound to the current checkout head, backed by completed successful dispatch runs at the exact accepted run attempt with the expected workflow file path, and backed by a complete artifact inventory containing exactly one non-expired, non-empty expected source artifact whose `workflow_run.id`, `workflow_run.head_sha`, `workflow_run.repository_id` and `workflow_run.head_repository_id` bind it to the accepted source run from exact source-run metadata and whose artifact created_at stays inside the exact source run creation/start/update window from exact source-run timestamps, plus downloaded review-bundle artifact validation. The same strict verifier also binds release publish asset directory validation with `--assets-dir <release-assets-dir> --tag v<project.version> --repository <owner>/<repo> --require-platform-goal-targets --evidence-registry <signed-registry.json> --native-release-channel production-signed` and audits the already-published GitHub release and source-run metadata with `check_platform_release_evidence_remote.py`, including source artifact repository-id/run-created/run-window timestamp binding, source artifact ZIP contents matching `release_asset_source.contains_files`, published final accepted-record JSON byte binding, and release tag Git object/source head SHA binding. Strict platform-goal mode refuses to run without `--release-tag`, `--platform-review-bundle-dir`, `--release-assets-dir` and `--release-repository`;
- `python scripts/make_platform_verified_evidence_record.py --help` for the supported generator that turns validated artifact/evidence inputs into candidate accepted registry records with artifact digests and staged upload command binding; artifact, Linux builder/smoke and XP evidence command paths recorded into accepted evidence must be staged workspace-relative paths, Linux and XP paths must include target id and release tag where required, `--local-evidence-root <staged-root>` must match the root used by the local protected-goal evidence preflight when it is not `.`, protected-goal candidates must bind the release upload staging root with `--staged-upload-out-dir platform-evidence-upload/<target>/v<project.version>`, XP candidates must also bind `--xp-evidence-output-dir <xp-evidence-output-dir>`, accepted staged upload source/evidence/output roots must be separate non-overlapping roots, paths must not be host-local absolute paths including Windows drive paths written with forward slashes, input paths must not traverse symlinked directories, and candidate output plus registry append paths must be plain non-symlink files without symlinked parent directories;
- `python scripts/finalize_platform_verified_evidence_record.py --help` for attaching packaged review-bundle manifest, archive, SHA-256 sidecar digests and derived review bundle release asset URLs to a candidate accepted-evidence record before strict promotion or registry append; finalization also revalidates the unfinalized candidate through the strict accepted-evidence checker before adding review-bundle fields, rejects candidate/review-bundle input paths that are symlinks or traverse symlinked directories, review bundles whose manifest release asset URLs, XP validation command, XP toolchain summary or XP security summary drift from the candidate record, unsafe or symlink-mode ZIP entries, requires finalized-record output and registry append paths to be plain non-symlink files without symlinked parent directories, and registry append rejects unfinalized platform candidates;
- `python scripts/check_platform_review_bundle_artifacts.py --bundle-dir <bundle-dir> --require-goal-targets --release-tag v<project.version> --require-final-record-assets` after downloading review-bundle artifacts to re-read each bundle ZIP from a plain non-symlink directory without symlinked parent directories, reject unsafe bundle file references and unsafe or symlink-mode ZIP entries, extract its candidate record, rerun finalization and prove the finalized record plus public accepted-record JSON asset match the accepted registry entry for that exact release tag using canonical LF-terminated sorted JSON bytes; its protected-goal mode refuses to run without `--release-tag`;
- `python scripts/import_platform_evidence_artifacts.py --release-tag v<project.version> --require-goal-targets --out-dir <release-assets> --verify-source-run --repository <owner>/<repo>` in the tagged release workflow to download the accepted evidence records' release-importable GitHub Actions artifacts, require the exact expected root file set without extra files or nested raw builder directories, verify the exact accepted source run attempt metadata including workflow file path, dispatch event, success status, source head SHA, source repository/head repository full-name binding and finalized accepted-record JSON, verify the source run artifact inventory is complete, contains exactly one non-expired, non-empty expected artifact, binds that artifact's `workflow_run.id`, `workflow_run.head_sha`, `workflow_run.repository_id` and `workflow_run.head_repository_id` to the accepted source run from exact source-run metadata, and rejects artifact created_at values outside the exact source run creation/start/update window from exact source-run timestamps, reject symlinked import output/download/destination paths and symlinked parent directories plus unsafe expected file names, verify downloaded source artifact native artifact SHA-256 values plus review-bundle size/SHA-256 values against the finalized accepted record before staging, and copy the exact native artifacts, review-bundle files and finalized accepted-record JSON into the publish asset directory; tagged releases must not add `--dry-run` to this importer because dry-run is only for pre-release/source-run audit;
- `python scripts/check_platform_review_bundle_artifacts.py --bundle-dir <release-assets> --require-goal-targets --release-tag v<project.version> --require-final-record-assets` in the tagged release workflow after import and before upload, to re-read the imported review bundle manifests, archives and SHA-256 sidecars, require each finalized public record JSON asset and prove they re-finalize to the accepted registry entries; the imported protected-platform artifact upload must use `if-no-files-found: error`, `include-hidden-files: false` and `retention-days: 90`;
- `python scripts/check_platform_release_evidence_remote.py --repository <owner>/<repo> --release-tag v<project.version> --require-goal-targets --require-source-runs --require-source-artifact-bytes --require-final-record-bytes --require-release-asset-bytes --require-tag-source-head` after release upload to audit the actual GitHub release and exact source workflow metadata, requiring the protected evidence release assets, published asset GitHub IDs/API URLs, published asset digests/sizes plus actual native and review-bundle asset bytes matching accepted SHA-256 values, published final accepted-record JSON bytes matching the canonical public accepted registry record, the release tag Git object resolving to the same accepted source head SHA, a successful dispatch run at the accepted run id/attempt/workflow path/source SHA with `repository.full_name` and `head_repository.full_name` matching the accepted source run repository, and exactly one non-expired, non-empty expected source artifact whose `workflow_run.id`, `workflow_run.head_sha`, `workflow_run.repository_id` and `workflow_run.head_repository_id` bind it to the accepted source run from exact source-run metadata, whose artifact created_at stays inside the exact source run creation/start/update window from exact source-run timestamps, and whose downloaded ZIP file list plus per-file SHA-256 and size expectations match `release_asset_source.contains_files` and accepted evidence, while rejecting stale protected-platform native/evidence assets that remain on the release outside the audited accepted-evidence scope. Its `--require-goal-targets` mode refuses weaker published-release audits unless `--require-source-runs`, `--require-source-artifact-bytes`, `--require-final-record-bytes`, `--require-release-asset-bytes` and `--require-tag-source-head` are also present. Live source-artifact ZIP, final-record, release-asset byte, tag-ref and annotated-tag fetches only follow the exact GitHub release/tag/source artifact URLs implied by `--repository`, `--release-tag`, the exact accepted run and the protected target filenames; run live audits with `GH_TOKEN` or `GITHUB_TOKEN` that has `contents:read` and `actions:read` access so GitHub API rate limiting or artifact authorization cannot hide real evidence state;
- Offline `check_platform_release_evidence_remote.py --require-source-runs` fixture audits must provide `--source-run-json <run>=<path>` for the exact accepted run attempt plus `--source-artifacts-json <run>=<path>` for the complete source artifact inventory; `--workflow-runs-json` alone is not accepted as exact source-run proof in CLI strict mode. Strict source-run fixture mode rejects extra source-run or source-artifact fixture keys outside the accepted records' exact run URL/run-id scope for the audited release tag and targets, and each accepted run must use one fixture alias only: supplying both the full Actions run URL and the bare run id for the same run is rejected as ambiguous. Offline audits that add `--require-source-artifact-bytes` must also provide `--source-artifact-zip <run>=<path>` for each accepted source workflow artifact, audits that add `--require-final-record-bytes` must provide `--final-record-json <published-final-record-url>=<path>` for each finalized accepted-record release asset, audits that add `--require-release-asset-bytes` must provide `--release-asset <published-asset-url>=<path>` fixtures for the protected native and review-bundle assets, and strict byte fixture mode rejects extra final-record or release-asset fixture URLs outside the required accepted-record scope for the audited release tag and targets. Audits that add `--require-tag-source-head` must provide `--tag-ref-json <path>` plus `--tag-object-json <path>` for annotated tags when no live `--repository` is available;
- `python scripts/check_mobaxterm_parity_evidence.py` for accepted MobaXterm Home/Professional parity evidence records in `configs/mobaxterm_parity_evidence.json`; the default check validates schema and accepted records while keeping missing parity articles visible, and `--require-complete` is the hard gate for claiming every strict MobaXterm parity article has accepted release evidence;
- `python scripts/make_mobaxterm_parity_evidence_record.py --help` for the candidate-only generator that validates a MobaXterm article evidence bundle and hashes its evidence root and release artifacts; it emits `status=candidate`, has no registry-append path and cannot accept its own output;
- `python scripts/finalize_mobaxterm_parity_evidence_record.py --help` for the separate reviewed acceptance step, which requires exact GitHub repository/tag/source-SHA/run-attempt/reviewer provenance and re-hashes downloaded published release assets before it can emit or append an accepted schema-v2 record;
- `python scripts/check_mobile_support.py` for Android 12 through Android 16 (API 31-36), iOS/iPadOS 15 through 27.x and mobile CI contract truth;
- `python scripts/check_release_publish_assets.py` for publish-time release asset completeness, checksum sidecar and release-manifest contract wiring, including a guard that rejects symlinked release asset directories, symlinked parent directories and symlinked release assets, revalidates finalized platform accepted evidence, requires same-tag accepted evidence when `--require-platform-goal-targets` is used, refuses strict platform-goal mode without both `--assets-dir` and `--tag`, binds accepted protected-platform release asset URLs to `--repository <owner>/<repo>` when supplied, rejects `continue-on-error: true` in the release preflight, accepted platform evidence import and publish jobs, extends the expected release asset set with accepted protected-platform artifacts, review-bundle files and finalized accepted-record JSON files for that tag, requires checksum sidecars to use exact safe file-name references and collectively cover every expected non-sidecar file except finalized accepted-record JSON files that are verified by canonical content, compares downloaded gated artifact and review-bundle SHA-256 values against accepted records, and re-reads same-tag review-bundle archives from the release asset directory to prove they re-finalize to the accepted registry entries before rejecting Linux i386/armhf and Windows XP native assets unless the required finalized accepted evidence records exist, plus MobaXterm parity accepted-evidence registry validation and the optional `--require-mobaxterm-parity-complete` hard gate for true product-depth parity claims;
- `python scripts/check_optional_dependencies.py` for optional extra declarations, fail-closed missing dependency paths and real PyQt6/vault smoke checks when those extras are installed;
- `python scripts/check_native_release_hardening.py` for native checksum sidecars, native manifest integrity, appimagetool verification hooks and native workflow boundaries;
- `python scripts/check_native_installer_smoke.py` for the native installer smoke contract in `configs/native_installer_smoke.json`, including install, verify, upgrade and uninstall coverage for `.exe`, `.msi`, `.dmg`, `.pkg`, `.deb`, `.rpm` and AppImage release artifacts; every installed artifact must also run the `platforms --json` runtime-resource probe from its own packaged entrypoint and validate the bundled platform catalog, while Linux target-bound smoke retains source/run, target/architecture, target-scoped host label, evidence run ID and UTC observation proof lines;
- `python scripts/check_moba_xserver_release_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` for the packaged X server article, including managed runtime start, live X11 display probe and a visible GUI window forwarded over OpenSSH;
- `row mobapt bundle-runtime --out <artifact-dir> --tool <name> --tool-source <name=path> --package <name=version> --package-source <name=version=path> --json` assembles a ROW-owned MobApt runtime/cache bundle. Use `row mobapt cache-verify` to check local assembly. Capture offline execution before running `python scripts/check_mobapt_cache_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` for release parity;
- `row servers bundle-runtime <service> --out <artifact-dir> --runtime <runtime-key> --source <daemon-binary> --system <target-system> --json` assembles packaged embedded-server daemon roots. Use `python scripts/check_moba_server_release_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` to check the release-bound runtime and client captures for all eight services. The [embedded-server evidence format](MOBAXTERM_PARITY.md#embedded-server-release-evidence) lists the required attachments.
- Build a connected editor bundle with `row text evidence-bundle <profile> <remote-path> --release-target <target> --out-dir <artifact-dir> --local <local-copy> --remote-sha256 <sha256> --open-evidence <downloaded-bytes> --save-review-evidence <dialogs.json> --save-evidence <saved-bytes> --connected-evidence <capture.json> --real-connected-session --sftp-browser-open --editor-tab-visible --json`. Follow the [connected editor release evidence format](MOBAXTERM_PARITY.md#connected-editor-release-evidence), then run `python scripts/check_moba_text_remote_edit_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>`.
- `row macro evidence-bundle` assembles the local macro evidence envelope and attachments. Add the release identity and the [macro replay release evidence](MOBAXTERM_PARITY.md#macro-replay-release-evidence) fields, then run `python scripts/check_moba_macro_live_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` to verify recorded timing, review decisions, and remote SSH observations.
- `row smartcard evidence-bundle <profile> --certificate-id <cert-id> --certificate <id|label|provider|fingerprint_sha256|public_key> --out-dir <artifact-dir> --management-evidence <management-proof> --selection-evidence <selection-proof> --mobagent-evidence <mobagent-proof> --browser-evidence <browser-proof> --add-to-mobagent --gui-visible --add-remove-controls --openssh-public-key-visible --expert-setting-visible --certificate-selected --profile-saved --global-add-setting --agent-loaded-certificate --same-parameters-sftp --multiplex-mode --real-connected-session --sftp-browser-open --json`, then `python scripts/check_moba_smartcard_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` for MobaXterm 26.4 smart-card evidence, including management UI proof, OpenSSH public-key retrieval, SSH expert certificate selection, MobAgent handoff and SHA-bound smart-card SSH-browser multiplex proof;
- `row customizer evidence-bundle --brand-name <brand> --organization <org> --lock-setting <key=value> --update-url <https-url> --update-public-key <key> --out-dir <artifact-dir> --bundle-manifest-evidence <bundle-proof> --installer-evidence <installer-proof> --policy-evidence <policy-proof> --update-evidence <update-proof> --update-manifest <manifest.json> --bundle-manifest-sha256 <sha256> --sha256s-present --windows-exe-rebranded --windows-msi-rebranded --product-name-matches-brand --logo-applied --all-policy-surfaces-passed --https-update-url --signature-verified --organization-channel --json`, then `python scripts/check_moba_professional_deployment_evidence.py --evidence <artifact-dir>/moba-professional-deployment.json --assets-dir <artifact-dir>` for MobaXterm Professional-style deployment evidence, including branded EXE/MSI proof, all policy-lock enforcement surfaces, signed update-manifest verification and local SHA-bound update artifacts;
- `python scripts/check_moba_professional_update_manifest.py --manifest <stable-update.json> --public-key <key> --channel <channel> --organization <org> --assets-dir <artifact-dir>` for MobaXterm Professional-style signed update manifests, including HTTPS artifact URL checks, payload signature verification and local artifact SHA-256 binding;
- `python scripts/check_moba_professional_deployment_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` for MobaXterm Professional-style deployment evidence, including branded Windows EXE/MSI proof, runtime hard policy-lock enforcement across CLI/GUI/Web/profile-editor/quick-connect/launcher surfaces, signed HTTPS update-channel proof and bundle manifest/SHA-256 proof;
- `python scripts/check_moba_transport_terminal_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` for the strict MobaXterm shared-authenticated-transport and terminal-grid article; the validator requires six separate SHA-bound proof records with one exact release/session/transport/source-run identity and rejects loopback, fixture, simulated, transcript-fallback, incomplete alternate-screen, cursor/color/mode/mouse, SFTP or monitoring captures;
- `python scripts/check_security_polish.py` for production security polish around audit redaction, assignment-style secret arguments, URL-embedded passwords, support-bundle handling of sensitive option key names, and the cross-check that Windows XP native evidence security flags plus Linux i386/armhf security smoke proof lines stay synchronized with `configs/security_baseline.json` and the platform accepted-evidence checker;
- `python scripts/check_repository_cleanup.py` for Repository cleanup before tagging checks, including ignore coverage, merge-conflict markers, private/support artifacts and unignored transient release outputs;
- `python scripts/check_gui_design_previews.py` for tracked GUI preview PNGs, contact sheet, manifest and static gallery consistency;
- `python scripts/check_gui_visual_metrics.py` for stdlib PNG sampling of static preview layout regions, brightness bands, nonblank visual complexity, product-style color anchors, structural line anchors and named-region topology contracts across all selectable presets and tracked state previews such as `mobaxterm-home.png`;
- `python scripts/check_gui_parity.py` for repository-tracked product-style GUI/UX parity criteria, multi-file and non-package evidence per requirement, user-specific sample-token rejection across GUI evidence files, 100% per-preset requirement coverage and 100% required-dimension coverage across the MobaXterm-style, SecureCRT-style, Termius-style, Remmina-style and mRemoteNG-style presets;
- `python scripts/check_real_gui_render.py` for live PyQt6 main-window rendering when the desktop extra is installed, including an explicit `--timeout-seconds` hard guard, all-preset visible control checks, product tab/sidebar/tree/toolbar/status/interaction contracts, live layout geometry and widget topology contracts, representative product tab content, live product workspace-surface evidence, connected MobaXterm SFTP/monitoring dock evidence, nonblank screenshot-pixel metrics and a manifest that records expected versus captured preset ids, per-preset live contract summaries, measured layout/topology evidence for successful captures and top-level measured-evidence completeness/missing/incomplete/failed audit lists; with PyQt6 capture it fails on incomplete measured evidence, and without PyQt6 it verifies the GUI factory fail-closed path;
- `python scripts/check_real_gui_render_artifact.py --contract` for the live GUI screenshot artifact validation contract; after downloading a `gui-real-render` CI artifact, run `python scripts/check_real_gui_render_artifact.py --artifact-dir <artifact-dir>` to validate the manifest, six live PNG captures, per-capture PNG dimensions, SHA-256 hashes and complete measured product-style layout/topology evidence;
- `python scripts/check_readme_media.py` for generated README PNG/GIF media, asset hashes, dimensions and README references;
- `python scripts/check_first_run_ux.py` for installer first-run guidance, welcome-command coverage and non-confusing public example targets;
- `python scripts/check_feature_reality.py` for executable feature-manifest evidence, including CLI command paths, protocol launch-plan builders, implementation symbols and shipped PWA/Termux files;
- `python scripts/check_product_readiness.py` for coverage truth checks: adapter-ready and implementation-backed workflow inventory with JSON references, explicit separation from runtime production readiness, strict platform evidence registry validity, visible platform gaps and no blanket product or feature overrides;
- `python -m pytest -q`;
- a CLI smoke test in a temporary `ROW_HOME`, including init, profile listing, example SSH dry-run, doctor JSON, and feature coverage output.

### Embedded X server release evidence

Once `.github/workflows/x11-forwarding-evidence.yml` is on `main` and in the
published production tag, dispatch it against that tag:

```bash
gh workflow run x11-forwarding-evidence.yml --ref "$release_tag"
```

The job verifies the immutable Linux x86_64 Debian asset and its promotion
provenance before installing it. Download `x11-forwarding-evidence-<run-id>-<attempt>`
from the successful run. It contains `candidate.json` and the
`embedded-x-server/` evidence directory. Use the same published `.deb` for
independent finalization and retain the evidence directory for the strict audit.

To qualify a Debian candidate locally, build the fixture image with the
candidate's declared dependencies from Debian's signed repositories. The
collector installs the candidate itself in the offline container. Set
`X11_RELEASE_ASSETS` to the installer directory and `X11_DEB_NAME` to the native
`.deb` filename. Mount the checkout and installer directory read-only with a
separate writable evidence directory.

```bash
digest="$(sha256sum -- "$X11_RELEASE_ASSETS/$X11_DEB_NAME")"
docker build --platform linux/amd64 --pull --target x11 --tag row-x11-evidence:local \
  --file docker/Dockerfile.debian-parity-evidence \
  --build-arg "ROW_DEB=$X11_DEB_NAME" --build-arg "ROW_DEB_SHA256=${digest%% *}" \
  "$X11_RELEASE_ASSETS"
docker run --rm --pull never --network none \
  --cap-drop NET_ADMIN --cap-drop NET_RAW --cap-drop SYS_ADMIN \
  --security-opt no-new-privileges \
  --mount "type=bind,source=$PWD,target=/src,readonly" \
  --mount "type=bind,source=$X11_RELEASE_ASSETS,target=/release,readonly" \
  --mount "type=bind,source=$X11_OUTPUT,target=/proof" \
  row-x11-evidence:local python /src/scripts/capture_moba_xserver_forwarding.py \
  --out /proof/review --release-deb "/release/$X11_DEB_NAME"

python scripts/check_moba_xserver_release_evidence.py --local-capture \
  --evidence "$X11_OUTPUT/review/evidence.json" --assets-dir "$X11_OUTPUT/review"
```

The collector uses the installed `row` command to bundle, start, probe, and
stop Xvfb. It generates short-lived SSH keys in the container, pins the local
SSH daemon's host key, and captures a real forwarded clock window. The matched
control session uses the same SSH settings with `-x` and must report an empty
remote `DISPLAY`. The packaged CLI also verifies the captured evidence. Its
receipt binds the evidence file to the tested installer hash. Only the
validated evidence files are written to `review`.

For a local capture on another platform, use the following inputs.

Assemble the real X server with `row x11 bundle-runtime --out <runtime-root>
--runtime <key> --source <binary> --release-target <target> --system <system>`.
Set `ROW_XSERVER_RUNTIME_DIR` to the bundle and capture the output of
`row x11 start --display <display> --json`. Run `row x11 smoke --display <display>
--out <smoke.json>` using `xdpyinfo`. Use a real OpenSSH session with X11
forwarding, record the remote `DISPLAY`, capture `xwininfo -id <window-id>` and
save a visible 8-bit RGB or RGBA PNG of the forwarded window.

In the `row.moba-xserver.release-evidence.v1` record, bind the runtime manifest
as `runtime.manifest` and `runtime.manifest_sha256` and the start JSON as
`runtime.start` and `runtime.start_sha256`. Preserve the bundle layout under
the capture root. Bind a `row.moba-xserver.ssh-forwarding.v1` receipt as
`forwarded_gui_app.receipt` and `forwarded_gui_app.receipt_sha256`.
Include the local `display`, `remote_display`, executed `ssh_argv`, application
`command`, `window_id`, `window_title`, relative `window_info` path and its
`window_info_sha256`, plus `runtime_sha256`, `start_sha256`, `smoke_sha256` and
`screenshot_sha256`. Start the remote SSH command with
`printf "remote_display=%s\n" "$DISPLAY"; exec <application command>`.
Record the same SSH argument list with forwarding replaced by `-x` and only
the `printf` command as `control_argv`, plus its exact `control_stdout`.
Paths in the evidence are relative to the capture root. Independent review
must bind this capture to the published release and exact workflow attempt.

### MobApt release evidence

Once `.github/workflows/mobapt-offline-evidence.yml` is on `main` and in the
published production tag, dispatch it against that tag:

```bash
gh workflow run mobapt-offline-evidence.yml --ref "$release_tag"
```

The job downloads the exact Linux x86_64 Debian asset and verifies its
immutable-release digest, source SHA, and completed promotion provenance
before installing it. Download `mobapt-offline-evidence-<run-id>-<attempt>`
from the successful run. It contains `candidate.json` and the
`mobapt-unix-runtime/` evidence directory. The independent reviewer uses the
same published `.deb` for finalization and retains the evidence directory for
the strict release audit.

To reproduce the capture locally or assemble an input cache manually, use
the steps below.

For a Debian target, assemble the bundle with a real `bin/bash` for the target
architecture and `.deb` archives from an authenticated package source. Prepare
a disposable Debian image with Python, the matching architecture, and the
archives' dependencies. The cached packages themselves must be absent from
the image. Use a trusted image and archives because the capture runs Debian
maintainer scripts as container root. For release evidence, run this from a
GitHub Actions job checked out at the release tag. Set `MOBAPT_DEB_NAME` to the
native `.deb` filename and `MOBAPT_RELEASE_ASSETS` to the directory containing
the exact staged or published installer. Mount it read-only along with the
checkout and bundle. Build the fixture from that installer to resolve its
declared dependencies before capture. For example, with `tree` in the bundle,
run:

```bash
MOBAPT_IMAGE=row-mobapt-evidence:local
digest="$(sha256sum -- "$MOBAPT_RELEASE_ASSETS/$MOBAPT_DEB_NAME")"
docker build --platform linux/amd64 --pull --target mobapt --tag "$MOBAPT_IMAGE" \
  --file docker/Dockerfile.debian-parity-evidence \
  --build-arg "ROW_DEB=$MOBAPT_DEB_NAME" --build-arg "ROW_DEB_SHA256=${digest%% *}" \
  "$MOBAPT_RELEASE_ASSETS"

docker run --rm --pull never --network none \
  --cap-drop NET_ADMIN --cap-drop NET_RAW --cap-drop SYS_ADMIN \
  --security-opt no-new-privileges \
  --mount "type=bind,source=$PWD,target=/src,readonly" \
  --mount "type=bind,source=$MOBAPT_BUNDLE,target=/bundle,readonly" \
  --mount "type=bind,source=$MOBAPT_RELEASE_ASSETS,target=/release,readonly" \
  --mount "type=bind,source=$MOBAPT_OUTPUT,target=/proof" \
  --env GITHUB_ACTIONS --env GITHUB_REF --env GITHUB_REPOSITORY \
  --env GITHUB_SHA --env GITHUB_RUN_ID --env GITHUB_RUN_ATTEMPT \
  "$MOBAPT_IMAGE" python /src/scripts/capture_mobapt_offline_evidence.py \
  --bundle /bundle --out /proof/review --release-deb "/release/$MOBAPT_DEB_NAME" --probe-package tree \
  --probe-executable /usr/bin/tree --probe-arg=--version

python scripts/check_mobapt_cache_evidence.py --local-execution \
  --evidence "$MOBAPT_OUTPUT/review/evidence.json" --assets-dir "$MOBAPT_OUTPUT/review"
```

The collector records the actual `dpkg` installation and invokes the installed
executable through bundled Bash on a pseudo-terminal. It installs the test
release's `.deb` in the same offline container and runs that package's
`row mobapt cache-verify` against `evidence.json`. The `review` directory holds
the execution receipts, runtime manifest, index, exact offline cache bytes,
and the packaged CLI result bound to the evidence and installer hashes.
Give the parity candidate generator the tested `.deb` as `--artifact` and its
exact GitHub release asset URL as `--release-asset-url`. Independent review and
the published asset audit confirm the release bytes and Actions attempt.

For a local qualification, use `--local-execution` on the checker. The collector
can omit `--release-deb` when checking the cache and terminal only. The strict
checker always requires the native CLI result and exact Actions source identity.

For dependency-constrained environments, run:

```bash
python scripts/verify.py --quick
```

Quick mode skips `pytest` and runs stdlib-backed compile checks, docs consistency, roadmap truth checks, CI workflow policy checks, release-truth/toolchain/matrix/platform-support/platform-promotion/platform-promotion-runbook/platform-promotion-artifact/extended-platform-evidence/extended-platform-dispatch-input/XP-evidence/platform-verified-evidence/protected-platform-goal/platform-evidence-record/finalized-platform-evidence-record/platform-evidence-importer/MobaXterm-parity-evidence/mobile-support/publish-asset checks, optional dependency smoke checks, native hardening checks, native installer smoke contract checks, production security checks, repository cleanup checks, GUI preview checks, GUI visual metrics, GUI parity criteria checks, real GUI render smoke checks, README media checks, first-run UX checks, feature reality checks, coverage-truth checks and the CLI smoke test. It is useful for sandboxed review environments, but it is not a substitute for the full verifier before a release or pull request.

For the fail-closed local quality portion of the 100/100 release gate, run:

```bash
python scripts/verify.py --production-quality
```

This profile always enables Ruff, the non-GUI mypy gate, the full pytest suite,
CLI smoke, and real PyQt6 rendering. It rejects `--quick` and
`--no-cli-smoke`; the internal step builder also overrides those skip switches
so another caller cannot accidentally weaken the production profile.

When the application uses a newer PyQt6 runtime, use the same minimum
PyQt6 typing dependencies that CI uses. Create a separate virtual environment
with the project's security dependencies and install the hash-pinned minimum
Qt wheels into it. Point `ROW_MYPY_PYTHON` at that environment's interpreter.
Mypy searches its installed packages for type information while pytest and
the render checks use the application interpreter.

```bash
python -m venv .tmp/row-typing
.tmp/row-typing/bin/python -m pip install '.[security]'
.tmp/row-typing/bin/python -m pip install --require-hashes --only-binary=:all: -r tests/fixtures/pyqt6-minimum-requirements.txt
ROW_MYPY_PYTHON=.tmp/row-typing/bin/python python scripts/verify.py --production-quality
```

Use `.tmp\row-typing\Scripts\python.exe` for `ROW_MYPY_PYTHON` on Windows.

The aggregate `make production-readiness` target additionally requires an exact
tag/SHA checkout and a clean working tree both before and after the audit. After
validating the downloaded asset set locally, it runs
`scripts/check_release_license_compliance.py`. That gate requires an
independently signed, unexpired approval bound to the repository, tag, SHA,
tracked policy hash, exact native manifest bytes, and the artifact hashes those
manifests contain. It reads the referenced fully hashed platform locks, raw
`pip inspect` captures, and extracted license files from the evidence bundle;
all realized distributions must be classified, all bundled component license
files must appear in every artifact extraction scan, and the tagged build jobs
must consume their platform locks with `--require-hashes`. GUI evidence must
also prove the selected commercial or open-source PyQt/Qt channel. A signed
self-assertion naming an unused or missing lock does not pass.

The same target runs `scripts/check_release_maturity.py`. The v1.0.28 candidate declares
`Development Status :: 5 - Production/Stable`, while any future Alpha/Beta
classifier remains an explicit production blocker. It then runs
`scripts/check_release_provenance.py` to match every local file to the live
GitHub Release size and SHA-256 digest. GitHub CLI then cryptographically
verifies every asset in the complete certified release inventory against the exact repository,
`.github/workflows/release.yml`, release SHA, `refs/tags/<tag>` source ref, SLSA provenance predicate, and a
GitHub-hosted runner. The certificate-bound run-attempt sets must intersect for
all assets, the remote release must be immutable, and that exact tag-push run
attempt must be completed successfully.
This remote proof requires an authenticated `gh` installation; a local manifest
or an unrelated green release run is not a substitute.

For local GUI parity proof on a machine with the desktop extra installed, run:

```bash
python scripts/check_pyqt6_compatibility.py --require-pyqt6 --target-version 6.12.0
python scripts/verify.py --require-real-gui
python scripts/check_real_gui_render.py --require-pyqt6 --timeout-seconds 240 --out-dir artifacts/gui-real
python scripts/check_real_gui_render_artifact.py --artifact-dir artifacts/gui-real
python scripts/check_windows_tab_switch_paint.py --require-native-windows --out-dir artifacts/gui-tab-switch-windows
```

That mode keeps the normal verifier scope but passes `--require-pyqt6` into the
real GUI render smoke, so missing PyQt6 or missing live screenshots fail instead
of using the dependency-missing fail-closed branch.

If the live render prints `timed out after ... seconds`, treat the local run as
failed evidence: no GUI screenshot artifact should be promoted from that run.
Use the CI `gui-render` artifact or rerun on a PyQt6-capable desktop where the
bounded command completes and `check_real_gui_render_artifact.py` validates the
captured PNG dimensions, hashes and measured layout/topology evidence.
The native tab-switch command additionally launches two real Python ANSI
producers through the production terminal process path (native ConPTY on
Windows), keeps both alternate-screen grids redrawing through `readyRead`, and
exercises mouse selection, Ctrl+Tab and active-close transitions. Its v4
manifest rejects any event-turn frame that is blank, miniature, on the wrong
tab, no longer in alternate-screen mode, not backed by a running producer, or
missing a rendered process-output batch.

The dedicated Python 3.15 CI rows additionally produce exact interpreter and
clean-install distribution evidence. The same validators can be run locally
after installing `.[desktop,security,package,dev]` and building the artifacts:

```bash
python scripts/write_python_runtime_evidence.py --expected-version 3.15 --require-standard-gil --out artifacts/python315-runtime/runtime.json
python scripts/check_python_frozen_executable.py --expected-python 3.15 --out-dir artifacts/python315-frozen --timeout-seconds 720
python -m build --sdist --wheel --outdir artifacts/python315-dist
python scripts/check_python_distribution_install.py --dist-dir artifacts/python315-dist --out artifacts/python315-runtime/distribution-install.json
```

The frozen CLI check compares the reported version with `pyproject.toml` and
the reported platform catalog with `configs/platform_targets.json`. The frozen
app loads configuration and Web/PWA assets from its bundle. Launch failures
such as Windows Application Control denials appear in the failed
`python315-frozen` receipt with the executable digest and command diagnostic.

The two native Windows Python 3.15 rows also install `paramiko==5.0.0`, set
`ROW_REQUIRE_WINDOWS_SSH_LOOPBACK=1`, and run
`tests/test_windows_ssh_loopback.py`. They retain the three machine-readable
direct-SSH, ProxyJump and GUI terminal-pane records plus JUnit output in a
per-host `python315-windows-ssh-*` artifact. A missing OpenSSH/ConPTY prerequisite
or missing evidence file fails rather than skips that job.

Before Python 3.15 GA these commands prove release-candidate compatibility only.
Final-GA certification must also pass the runtime writer with `--require-final`.
The stable `Python 3.15 readiness` job requires the normal and six-host CI
matrices, Apple 27 readiness, the minimum PyQt6 runtime matrix and the
dedicated Windows coverage job. Each compatibility and optional-dependency
runner executes the full suite with three pytest workers. Tests in one file
stay together and a worker crash fails the job. The coverage job runs the
full suite serially with both thresholds at 100%. Native GUI, SSH, installer
and release checks retain their own execution and evidence requirements.

To reproduce the parallel run in an environment with the project's test
dependencies installed, run the following commands.

```sh
python -m pip install --require-hashes --only-binary=:all: --no-deps -r tests/fixtures/ci-pytest-workers.txt
python -m pytest -q -o faulthandler_timeout=120 -n 3 --dist=loadfile --max-worker-restart=0 --durations=10
```

Windows ARM64 CI and packaging build OpenSSL from the pinned vcpkg checkout.
The [triplet overlay](../configs/vcpkg-triplets/arm64-windows-static-md.cmake)
keeps ARM64, static libraries and the dynamic C runtime. It builds only the
release libraries that the Python extension links. The three CI jobs still
compile cryptography from source and check the loaded OpenSSL version.
If a CI download fails with curl TLS connection error 35, it gets one retry
with the same pinned toolchain. Certificate and checksum verification stay
enabled. A second failure stops the job.

The stable `Native Windows readiness` job aggregates the native
Windows ConPTY/OpenSSH and GUI evidence job. Live branch protection must require
both exact contexts. Release preflight separately runs
`python scripts/check_python315_ci_evidence.py --repository <owner/repo> --branch main --sha <release-source-sha>`
with read-only GitHub Actions access. The exact push attempt must contain both
successful aggregate jobs, all six Python 3.15 runtime jobs, the native
Windows render and interaction job, and the Windows branch coverage job.
The gate checks the runner labels and recorded step results for the frozen
CLI, runtime evidence, tests, GUI, distribution installs, and Windows SSH,
ConPTY and tab-switch paint checks. It also verifies execution of the full
coverage suite and validation of its 100% aggregate and 100% branch thresholds.
After reading the job pages, the live check confirms that the verified attempt
is still the latest push attempt for that commit and still reports success.
Retry the check if a rerun begins while it is verifying the jobs.
The aggregate production gate additionally runs
`python scripts/check_repository_governance.py --repository <owner/repo> --branch main --sha <release-source-sha>`;
that command verifies both the configured branch-protection contexts and the
latest exact-SHA check run for every required context, rejecting missing,
incomplete, pending, skipped, stale-SHA, or unsuccessful results.
Each protected check needs a successful push to the selected branch at the
release commit. When a weekly CodeQL scan also exists there, both languages
must pass on the latest scheduled run as well. The verifier checks the app,
suite, workflow and repository separately for each event. A retry of one
event cannot replace the results of the other. The two events also use
separate concurrency groups so the weekly scan cannot cancel a push.

Regenerate README media after GUI preview changes:

```bash
python scripts/render_gui_design_previews.py
python scripts/render_readme_media.py
python scripts/check_readme_media.py
```

Before creating a release tag, run the stricter cleanup preflight:

```bash
python scripts/check_repository_cleanup.py --require-clean
```

`--require-clean` adds a `git status --porcelain` check so the tag is created
from a committed tree with no local, generated or untracked changes.

Optional linting is available when the dev extra is installed:

```bash
python -m ruff check src tests scripts
python scripts/verify.py --lint
```

`python scripts/verify.py --lint` adds the same Ruff gate to the normal
verification sequence. Keep the direct command useful for fast local lint-only
checks.
