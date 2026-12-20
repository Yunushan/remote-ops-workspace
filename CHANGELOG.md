# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

This changelog starts at the released 1.x line. Earlier per-release detail lives in
the versioned release notes under [`docs/`](docs) (for example
[`docs/RELEASE_NOTES_v1.0.27.md`](docs/RELEASE_NOTES_v1.0.27.md)). Release
publication status is authoritative on the
[GitHub releases page](https://github.com/Yunushan/remote-ops-workspace/releases).
For the change classes used below, see [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [1.0.37]

### Added

- Measure terminal replay, tab changes and input-to-paint latency with
  synthetic local sessions. Optional traces record Qt events and CPU time
  without saving terminal contents.

### Changed

- Keep background terminals current with less copying. Reuse repeated
  log text and ANSI styles, and format visible rows first when opening
  a tab with a long history.
- Combine scrollback eviction and new output in a single Qt edit. Reuse
  toolbar icons and actions when switching tabs and restoring windows.
- Speed up desktop preset changes by reusing platform icons and looking
  up search controls together.
- Keep the active terminal responsive when background tabs receive output
  together. Limit how far hidden Windows pipe sessions read ahead and
  restore the normal limit when you return to a tab.

### Fixed

- Resume terminal painting after tab changes and window restoration,
  and keep restored windows within the available scaled desktop.
- Check installer recovery evidence before reporting a successful signed
  Windows MSI recovery test. This preview remains unsigned.

## [1.0.36]

### Added

- Check for updates from the desktop. Compare the installed version with
  GitHub releases, choose whether to include previews and open the release
  notes before downloading an installer.
- Connect to Remote Desktop in a Windows workspace tab. Disconnect,
  reconnect or explicitly choose the separate Windows client. Windows
  handles credentials and server authentication.

### Fixed

- Show the correct version in macOS Finder. Verify both app version fields
  on the mounted disk image and after package installation and reinstallation.
- Pass custom RDP ports and IPv6 addresses correctly, detect versioned
  FreeRDP clients and handle their interactive prompts and clipboard flags.
- Keep the last session closed when leaving a MobaXterm-style tab.

## [1.0.35]

### Changed

- Switch between the redesigned MobaXterm, mRemoteNG, SecureCRT, Remmina and
  Termius desktop layouts while keeping active sessions open.
- Replay terminal macros with or without recorded pauses and see input method
  composition at the cursor.
- Try sample connections in the standalone Web/PWA bundle.
- Update release dependencies to cryptography 51.0.1, bcrypt 5.1.0,
  pyOpenSSL 26.5.1 and PyInstaller hooks 2026.11.

### Fixed

- Keep connection trees, toolbars and terminal actions accessible on small
  screens and at higher display scaling.
- Reduce terminal stalls during bursts of output and release processes and
  pipes when a connection is cancelled during startup.
- Correct the SSH TCP connection count and network sample rates.

## [1.0.34]

### Fixed

- Reject unsigned previews before strict parity workflows download release artifacts.
- Accept absolute package directories in the Linux installer smoke tests.

### Changed

- Retain Debian launcher loader evidence in unsigned preview builds.

## [1.0.33]

### Changed

- Publish an unsigned preview from main after the v1.0.32 readiness evidence refresh.
- Refresh the versioned package metadata and artifact inventory for v1.0.33.

## [1.0.32]

### Fixed

- Open Remote Desktop connections directly in the Windows Remote Desktop client from
  the Native layout. Format IPv6 addresses correctly for RDP clients.
- Update the MobaXterm-style session editor with a protocol chooser, a compact
  connection form, and grouped session settings.

### Changed

- Update the bundled Qt runtime to 6.12.1.

## [1.0.31]

### Fixed

- Keep SSH Quick Connect available in SSH-only mode.
- Improve profile creation and editing in MobaXterm-style and mRemoteNG-style
  layouts, including protocol selection, field validation, and keyboard access.
- Build the unsigned Linux AMD64 packages on Ubuntu 24.04 so the Debian
  package installs on Debian 13.

## [1.0.30]

### Fixed

- Authenticate password-only SSH connections for background monitoring from
  SSH metrics. Switching between Native and MobaXterm-style views keeps
  monitoring attached to the active session.
- Ctrl+C returns to the live terminal prompt after scrolling. Full-screen
  programs preserve their terminal grid until the shell returns.
- Native toolbar buttons, text fields, and layout restore consistently
  after switching presets.

## [1.0.29]

### Added

- Open one terminal or a 2 × 2 terminal grid from the MobaXterm-style Split
  menu. The Native terminal grid supports nested splits, active-pane
  highlighting, and live terminal dimensions.
- Remmina-style profile creation and search controls, a tabbed profile editor,
  and validation that opens the relevant tab.
- Persistent connection search and grouped configuration fields in the
  mRemoteNG-style view, with help for the selected property.
- Keyboard-driven session search in the SecureCRT-style view and an SFTP
  shortcut tied to the current SSH host in the Termius-style view.

### Fixed

- SSH resource monitoring shows the available readings even when an individual
  Linux filesystem probe stalls.
- Terminal rendering stays responsive during bursts of colored output.
- The SSH file browser preserves names returned by different SFTP servers and
  follows the terminal folder while the browser is hidden.

## [1.0.28]

### Added

- `docs/PRODUCTION_READINESS_SCORECARD.md` and
  `docs/PRODUCTION_READINESS_BACKLOG.md` tracking the weighted readiness score and
  the itemized backlog to close each gap.
- A pre-tag audit for the exact release source, signing prerequisites and
  release namespace.
- Update trust policy v2 adds an operator-set minimum release version and
  requires signed manifests to include every configured target.

### Changed

- Consolidated desktop icon painters and preset property routing into dedicated
  modules.
- Windows native and XP build scripts accept a certificate-store thumbprint for
  signing.

### Fixed

- The Moba-style SFTP browser preserves Windows upload and download paths
  and reuses the connected terminal's SSH socket when available.
- Double-clicking a connection tab in the mRemoteNG-style view closes that
  connection after the usual confirmation for running sessions. The gesture
  can be disabled in **Tools → Options**.
- The Debian and RPM managed updaters preserve authenticated packages when a
  staging directory is accidentally supplied as the transaction directory.

## [1.0.27]

### Changed

- Managed process lifecycle hardened, workspace recovery improved, and release
  input handling tightened (PR #125).
- Inno Setup version detection derived from the compiler runtime; installer
  license inspection fixed for unsigned releases (PR #124, PR #123).
- Release source normalized and clean-checkout verification added; Debian, RPM,
  AppImage and Windows unsigned payload inspection added to the release audit.

### Security

- Three High CodeQL findings on `main` fixed (two polynomial regular-expression
  risks in `src/remote_ops_workspace/redaction.py` and clear-text logging of
  sensitive information in `scripts/check_security_polish.py`) (PR #114).

### Notes

- The `v1.0.27` download is an explicitly labeled **UNSIGNED PREVIEW**
  prerelease. Windows and macOS native installers are unsigned or unnotarized
  and are for testing only.
- Production promotion remains blocked by the checked-in compliance policy
  (`blocked-pending-independent-review`) and the absence of accepted
  protected-platform evidence. See
  [`docs/PRODUCTION_READINESS.md`](docs/PRODUCTION_READINESS.md).

[Unreleased]: https://github.com/Yunushan/remote-ops-workspace/compare/v1.0.37...HEAD
[1.0.37]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.37
[1.0.36]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.36
[1.0.35]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.35
[1.0.34]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.34
[1.0.33]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.33
[1.0.32]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.32
[1.0.31]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.31
[1.0.30]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.30
[1.0.29]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.29
[1.0.28]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.28
[1.0.27]: https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.27
