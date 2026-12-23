# Production Readiness Backlog

Actionable checklist to close the gaps in
[`docs/PRODUCTION_READINESS_SCORECARD.md`](PRODUCTION_READINESS_SCORECARD.md).
Work top to bottom; each item lists what to change, how it is accepted, and how
it is validated. Update the scorecard when an item lands.

Rules:

- Do not relax, skip, or fabricate an evidence gate. Only real, independently
  produced evidence counts.
- Do not add new dependencies without explicit approval (decision D2).
- Do not edit `configs/platform_verified_evidence.json`,
  `configs/mobaxterm_parity_evidence.json`, or
  `configs/release_compliance_policy.json` to manufacture a pass (decision D3).
- Keep 100% line and branch coverage; every source change ships with tests.
- Any edit under `src/remote_ops_workspace/` changes bytes pinned in
  `tests/catalogue-browser/product-source-inventory.json`. Refresh that file's
  `size` and `sha256` (of the LF-normalized bytes) or
  `tests/test_catalogue_source_manifest.py` fails. `source-inputs.json` only
  pins a subset of modules.

## Phase 1 - Docs and hygiene (about +3)

- [x] **H1** Add `.gitignore` entries for local churn: `.test-temp-*/`,
  `artifacts/production-readiness-*`, `artifacts/pytest-*/`,
  `artifacts/*.zip`, `artifacts/workspace-recovery-local.json`,
  `artifacts/pr*-*.md`, `artifacts/Android-*.zip`. Accept: `git status --short`
  shows no untracked artifacts after cleanup. Ask the user before deleting any
  existing local file. Validate: `git status --short`.
- [x] **H2** Add `CHANGELOG.md` (Keep a Changelog format) seeded from
  `docs/RELEASE_NOTES_v1.0.27.md`. Accept: linked from `README.md`. Validate:
  `python scripts/check_docs.py`.
- [x] **H3** Expand `docs/ARCHITECTURE.md` to cover the `moba_*`, `gui_*`
  subsystems and the verification/evidence scripts. Accept: each top-level
  module group is named with its responsibility. Validate:
  `python scripts/check_docs.py`.
- [x] **H4** This scorecard and backlog are registered from
  `docs/PRODUCTION_READINESS.md` and the `README.md` docs list. Validate:
  `python scripts/check_docs.py` and `python -m pytest tests/test_docs_consistency.py -q`.

## Phase 2 - Security fixes with tests (about +3)

- [x] **S1 (Medium)** Verify packaged server/X-server runtime hash at launch.
  `moba_servers.py:993-1023` and `x11.py:481-541` launch runtimes without
  re-checking the manifest `sha256` recorded at `moba_servers.py:582` /
  `x11.py:508`. Accept: launch refuses on hash mismatch. Validate:
  `python -m pytest tests/test_moba_servers.py tests/test_moba_xserver.py tests/test_x11_edges.py -q`.
  Implemented as `verify_packaged_runtime_integrity` (moba_servers) and
  `verify_packaged_x_server_runtime_integrity` (x11), called from
  `start_moba_server` / `start_moba_x_server` after the availability check.
  Packaged (bundled) runtimes are refused when the manifest is missing,
  malformed, unreadable, has no recorded `sha256`, records a different
  executable, or the bytes no longer match. Placeholder bundles carry a hash and
  still verify.
- [x] **S2 (Low-Med)** Harden untrusted XML import. `profile_importers.py:165`
  parses mRemoteNG XML via `xml.etree` with no size cap (`_read_text` at :686).
  Add a byte cap before parse and reject `DOCTYPE`/`ENTITY` declarations without
  a new dependency. Accept: oversized or entity-bearing XML is rejected with a
  clear error. Validate: `python -m pytest tests/test_profile_importers.py tests/test_profile_importers_edges.py -q`.
- [x] **S3 (Low-Med)** Require explicit opt-in for the managed X server TCP
  listener. A Windows start without `--allow-tcp` fails before launch.
  With opt-in, the launch plan warns that the listener can bind all
  interfaces and identifies the port to restrict in the host firewall.
  Managed starts require MIT-MAGIC-COOKIE-1 authorization. Linux and macOS
  continue to start with TCP disabled by default. Validate with
  `python -m pytest tests/test_x11_edges.py tests/test_embedded_server_security.py tests/test_moba_xserver.py -q`.
- [x] **S4 (Low)** Strengthen embedded FTP controls. `embedded_ftp.py:18-20`
  accepts any non-empty credentials; enforce a minimum length/entropy and
  consider dropping `M`/`T` permissions by default under `ROW_FTP_WRITE=1`.
  Validate: `python -m pytest tests/test_embedded_ftp.py tests/test_embedded_server_security.py -q`.
- [x] **S5 (Low)** Make plugin loading opt-in. `plugins.py:92-141` loads any
  entry-point plugin on every launch. Add an allowlist setting and document the
  trust boundary. Validate: `python -m pytest tests/test_plugins.py -q`.
  Implemented: third-party plugins now load only when explicitly enabled by
  `ROW_ENABLE_PLUGINS` (truthy value) or when a caller passes an explicit
  `entry_points_provider`; `ROW_PLUGIN_ALLOWLIST` optionally restricts loading to
  named entry points. When disabled the registry reports a `plugins-disabled`
  failure instead of loading code. Tests that exercise loading opt in explicitly.

## Phase 3 - Typing and observability (about +5)

- [x] **M1** Add a `[tool.mypy]` config to `pyproject.toml` and reduce
  `GUI_ERROR_BASELINE` (`scripts/check_non_gui_types.py`, previously 382) to 0.
  Validate: `python scripts/check_non_gui_types.py` and the mypy jobs in `ci.yml`.
  Verified with `mypy` 2.3.1 installed: the whole `src` tree reports zero errors
  on linux/win32/darwin, so the baseline is now `0` and the gate fails on any
  new error in a non-GUI module or in `gui.py`. Added an advisory `[tool.mypy]`
  section (no `strict`) with `python_version`, `files = ["src"]`, `warn_unused_configs`,
  `show_error_codes`, `pretty = false`, `incremental = false`. Fixed a real error
  the stricter default Python version exposed: `paths.py:54` now chains
  `.joinpath("configs").joinpath(name)` instead of a multi-argument call.
- [x] **M2** Introduce stdlib `logging` for runtime diagnostics (keep CLI user
  output on stdout), routed through `redaction.py`; add `--log-level`. Accept:
  no secrets logged; existing tests pass. Validate:
  `python -m pytest tests/test_logging_setup.py -q`.
  Implemented in `logging_setup.py`: `configure_logging` installs a single
  `StreamHandler` on the `remote_ops_workspace` logger with a
  `RedactingFormatter` that passes every record through `redaction.redact_text`,
  resolves the level from `--log-level` or `ROW_LOG_LEVEL` (default `WARNING`),
  sets `propagate = False`, and replaces prior handlers. `cli.main` configures
  logging at startup and returns exit code 2 for an invalid `ROW_LOG_LEVEL`.
  `web_server.validate_web_bind` emits a redacted warning on an accepted public
  bind. `scripts/support_bundle.py` exports built-in doctor diagnostics with
  profile counts and a summary of known configuration labels.

## Phase 4 - Operability (about +4)

- [x] **O1** Add runbooks under `docs/runbooks/`: upgrade/rollback,
  vault/backup restore, incident/secret rotation, and release-promotion operator
  steps. Validate: `python scripts/check_docs.py`.
  Added `UPGRADE_AND_ROLLBACK.md`, `WORKSPACE_BACKUP_AND_RESTORE.md`,
  `SECRET_ROTATION_AND_INCIDENT.md` and `RELEASE_PROMOTION.md`.
- [x] **O2** Generate a container-image SBOM and attestation for
  `docker/Dockerfile.web` in CI. Accept: image is covered by SBOM + attestation
  as source/Python assets already are. Validate: `python -m pytest tests/test_container_base_images.py -q` and CI.
  The exact-main job verified provenance and the CycloneDX SBOM attestation
  against the smoke-tested image digest.
  [Attestation job](https://github.com/Yunushan/remote-ops-workspace/actions/runs/44132009249/job/134280129818)
- [x] **O3** Document installer trust. `installers/install.sh` and
  `installers/install.ps1` are source installers with no integrity checks. For
  binary downloads, document and automate SHA-256 plus
  `gh attestation verify`. Validate: `python scripts/check_docs.py`.
  The release promotion runbook includes an operator command that verifies a
  downloaded installer against the immutable release digest and attested
  provenance. A live end-to-end check depends on the first certified release.
  [Release promotion runbook](runbooks/RELEASE_PROMOTION.md)

## Phase 5 - Maintainability (about +3)

- [x] **M3** Split god modules incrementally, starting with `gui.py` (dialogs,
  actions, menus) and moving `gui_designs.py` style data to packaged QSS/JSON
  assets. Behaviour-preserving; coverage stays 100%. Validate:
  `python -m pytest --cov --cov-branch --cov-fail-under=100` and
  `python scripts/check_gui_interactions.py --require-pyqt6`.
  Workflow and transfer dialogs, the common QSS, Quick Connect parsing, and
  shared Qt top menus have moved into dedicated modules or packaged assets.
  [PR #159](https://github.com/Yunushan/remote-ops-workspace/pull/159) ·
  [PR #183](https://github.com/Yunushan/remote-ops-workspace/pull/183) ·
  [PR #187](https://github.com/Yunushan/remote-ops-workspace/pull/187)
  `gui_icons.py` contains the live toolbar, profile tree, and control icon
  painters. `gui_preset_properties.py` applies and clears Qt route properties
  as the active preset changes. The native render and interaction checks
  exercise these modules through the desktop entry point.
  `gui_layouts.py` owns saved layout editing, launch, splitter construction,
  and resize persistence. The window wires toolbar and menu actions to it.
  `gui_session_tabs.py` owns terminal splits, tab duplication and navigation,
  pane discovery, and recent-session recovery. The window supplies the
  connected-session panel type created for its Qt workspace.
  `gui_profile_actions.py` owns profile context actions, editing, import
  previews, connection launch and file and queue dispatch. The window
  supplies the dialogs and opens the requested terminal tabs.
  `gui_sidebar.py` owns sidebar layout, per-preset widths, and the Sessions,
  Favorites, and SFTP rail actions.
  `gui_profile_tree.py` owns profile grouping, preset labels and row metadata,
  filters, and selection restoration after refresh.
  `gui_workspace_tabs.py` owns workspace page selection, paint guards,
  deferred terminal startup, and tab context menus.
  `gui_terminal_lifecycle.py` owns pane creation, process callbacks,
  tab shutdown, and process status updates.
  `gui_operator_workflows.py` owns the status and action wiring for the
  operator workflow dialogs.
  `gui_menus.py` owns top-menu actions, menu visibility across presets,
  and registration of the preset keyboard shortcuts.
  `gui_toolbars.py` builds the action and layout toolbars, connects their
  buttons, and applies preset geometry and responsive sizing.
  `gui_home.py` owns welcome-page construction, home actions, search routing,
  and responsive sizing for the supported desktop presets.
  `gui_design_activation.py` applies presets and coordinates the paint guard,
  geometry updates, and terminal input policy during switches.
  `gui_window_chrome.py` builds the status bar and bottom-edge tab controls
  and applies the title-bar and top-stack geometry.
  `gui_interaction_states.py` applies preset focus, toolbar state, tree
  selection, and tab status to live widgets.
  `gui_quick_connect.py` builds the desktop Quick Connect controls, displays
  suggestions and connected idle state, and dispatches the selected target.
  The mRemoteNG, Remmina, SecureCRT, and Termius workspace surfaces and
  control handlers live in dedicated GUI modules. The main window still
  routes each preset to its implementation.
  `gui_connected_terminal.py` builds the connected SSH terminal panel,
  banner, and telemetry. `gui_moba_sessions.py` coordinates connected tab
  creation, the active SFTP dock, and its session metadata.
  `gui_sftp_editor.py` manages the remote editor and its SFTP transfers.
  The connected dock supplies the shared SSH state.
  `gui_remote_monitoring.py` manages the connected telemetry process, refresh
  timer, and stale requests. The dock keeps the controls and applies live data
  to matching connected terminal panels.
  `gui_reference_tabs.py` composes the live connected documents for the
  SecureCRT, Termius, Remmina, and mRemoteNG presets and records their tab,
  status, terminal, and session-action state for the render checks.
  `gui_product_workspace.py` builds the shared workspace panels, workflow
  cards, reference state, and terminal drawer controls for those presets.
  `assets/workspace-styles.json` supplies the colors, corner radii and
  padding for all six presets in the shared `workspace.qss` template.
  The five product presets each have a `gui_preset_*.py` module for
  layout geometry, control definitions, and workflow routes.
  `gui_designs.py` assembles the presets and renders the shared stylesheet.
  `cli_transfers.py` owns file transfer and SSH-browser command registration
  and output. `cli_reports.py` formats diagnostic and readiness reports.
  `cli_customizer.py` registers the enterprise bundle, deployment evidence,
  and authenticated update staging commands.
  `cli_managed_runtime.py` registers the embedded server and X11 commands,
  including the hidden HTTP and FTP runtime entry points used by packaged builds.
  `cli_workspace.py` registers encrypted workspace backup and restore, profile
  import and export, and both directory sync commands.
  `cli_text.py` registers local text preview, guarded writes, and diffs,
  along with SFTP edit planning, save review, and evidence commands.
  PR #194 landed on `main` at `b4f7307`. The coverage job measured all
  38,930 statements and 10,726 branches, and the native Windows job exercised
  the desktop controls and responsive layouts.
  [Merged refactor](https://github.com/Yunushan/remote-ops-workspace/pull/194) · [Coverage](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137702174949) · [Native interactions](https://github.com/Yunushan/remote-ops-workspace/actions/runs/45170610904/job/137702106015)

## Phase 6 - Internal certification gates (about +3)

- [ ] **G1** Merge the release commit to `main`, cut the exact version tag, and
  confirm the exact-SHA `ci` push run is successful.
  The [v1.0.37 preview tag](https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.37)
  resolves to `78b29d4c75283cd823a194285bb061058be0acfb`, with passing
  [push CI](https://github.com/Yunushan/remote-ops-workspace/actions/runs/50595487667)
  for that commit. Repeat for the first signed release.
  Validate: `python scripts/check_python315_ci_evidence.py --repository <owner/repo> --branch main --sha <release-sha>`.
- [ ] **G2** Enable branch protection (required checks, conversation
  resolution, linear history, no force-push/deletion) and an active tag ruleset
  with no bypass actors; enroll the governance auditor key.
  On 2026-12-15, all five required push checks and both weekly CodeQL
  checks passed for the preview commit. Version tags remain protected
  without bypass actors. The exact-tag v1.0.37 audit passed on 2026-12-21.
  The separate optional audit found no required approving review and no
  signed-commit enforcement. Independent auditor enrollment and a signed
  production tag snapshot remain required.
  [Tag ruleset](https://github.com/Yunushan/remote-ops-workspace/rules/24350907)
  Validate: `python scripts/check_repository_governance.py --repository <owner/repo> --branch main --sha <release-sha> --release-tag <tag>`.
- [ ] **G3** Run the strict aggregate gate; it must print
  `production readiness: 100/100 gates passed` before certification.
  Validate: `make production-readiness ...` (see
  [`docs/PRODUCTION_READINESS.md`](PRODUCTION_READINESS.md)).

## External prerequisites (cannot be closed by source changes)

- [ ] **E1 (Production signing, about +6)** Obtain Windows Authenticode and
  macOS Developer ID/notarization credentials and produce release-bound native
  proofs. Configure protected `release` environment secrets (never commit them).
  On 2026-12-21, GitHub listed zero secrets in the repository and in each
  of the release, compliance review and platform evidence environments.
  The repository requires immutable releases. Use a new tag for the first
  signed candidate. The unsigned v1.0.37 preview cannot be promoted in place.
- [ ] **E2 (Independent compliance approval, about +4)** Enroll a real Ed25519
  public key from an independent compliance authority in
  `configs/release_compliance_policy.json` and sign the exact approval JSON over
  the closed-world runtime/license/consumed-lock evidence bundle.

### No-cost signing availability, checked 2026-12-10

- **Windows direct downloads.** A sponsor must cover timestamped Authenticode
  for the release EXEs and MSIs. SignPath Foundation requires program approval.
  OSSign is another free option for qualifying open source projects and has
  suspended new applications. Recheck its intake before preparing a submission.
  [SignPath Foundation](https://signpath.org/) · [OSSign](https://ossign.org/)
- **Windows Store distribution.** Microsoft provides signing for Store MSIX
  submissions. The existing downloadable MSI and EXE installers require
  publisher signing even when submitted to the Store. Azure Artifact Signing
  bills on account creation, and individual public-trust enrollment is limited
  to the United States and Canada.
  [Microsoft signing options](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) · [Azure billing](https://azure.microsoft.com/en-us/pricing/details/artifact-signing/)
- **macOS direct downloads.** Apple issues Developer ID certificates through
  its developer programs. The fee waiver excludes individual and sole-proprietor
  applicants. Confirm existing awarded Developer ID access before preparing the
  Application and Installer certificates and Apple notarization inputs.
  [Developer ID](https://developer.apple.com/help/glossary/developer-id-certificate/) · [Fee waiver eligibility](https://developer.apple.com/help/account/membership/fee-waivers/)

## Platform parity (about +7, or re-scope via D1)

- [ ] **P1** Bring real hosts online: native i386 and armhf Linux with a
  separate Linux x64 collector labelled `i386` and `armhf`, and Windows XP SP3
  x86 plus XP x64 with a modern
  `self-hosted,xp-evidence` collector. GitHub reported zero registered
  repository runners on 2026-12-21. The pre-tag audit also requires idle
  Linux x64 runners for the smart-card and native terminal capture jobs.
  [Check all six runner requirements](runbooks/RELEASE_PROMOTION.md).
- [ ] **P2** Produce accepted release-bound records for the four protected
  targets (4/4) and the eight strict MobaXterm articles (8/8) per
  `configs/platform_parity_promotion.json` and
  [`docs/PLATFORM_PROMOTION_RUNBOOK.md`](PLATFORM_PROMOTION_RUNBOOK.md).
  Validate: `python scripts/check_platform_verified_evidence.py ... --require-goal-targets --require-review-bundles --release-tag <tag>` and `python scripts/check_mobaxterm_parity_evidence.py --require-complete`.

  The current MobApt selection still identifies v1.0.28. Prepare and review
  new tag-specific Debian server, MobApt and Xvfb inputs for the intended
  production release after its version commit is on protected `main`. The
  [MobApt](https://github.com/Yunushan/remote-ops-workspace/actions/runs/50798676180)
  and [Xvfb](https://github.com/Yunushan/remote-ops-workspace/actions/runs/50798865728)
  preparation rehearsals passed for v1.0.37. The smart-card, transport and
  Professional review environments were absent on 2026-12-21. Configure the required reviewers
  and approved update origins before the [pre-tag audit](runbooks/RELEASE_PROMOTION.md).

## Decisions

- [ ] **D1 (owner: user, open)** Decide whether legacy targets (Linux
  i386/armhf, Windows XP x86/x64) and strict MobaXterm 8/8 stay inside the
  production gate or are re-scoped to "community/legacy, unsupported in
  production". Recommendation: re-scope the legacy targets and keep MobaXterm
  depth as a roadmap item. Re-scoping must update
  `configs/platform_parity_promotion.json`, `docs/PLATFORM_SUPPORT.md`, the
  `production-readiness` target in `Makefile`, and their check scripts and tests
  together, so the gate stays honest.
- [x] **D2** No new dependency without explicit approval.
- [x] **D3** Never edit accepted evidence registries or the compliance policy to
  manufacture a pass.

## Validation summary

- Docs: `python scripts/check_docs.py`,
  `python -m pytest tests/test_docs_consistency.py tests/test_roadmap_truth.py tests/test_release_truth.py -q`.
- Code: `python scripts/verify.py --quick --lint`,
  `python -m pytest --cov --cov-branch --cov-fail-under=100`,
  `python scripts/check_non_gui_types.py`.
- Re-score after each landed item and update
  [`docs/PRODUCTION_READINESS_SCORECARD.md`](PRODUCTION_READINESS_SCORECARD.md).
