# Roadmap

This roadmap is checked by `scripts/check_roadmap_truth.py` so shipped work
does not remain listed as planned work.

## Completed in v0.1.x

- Hardened CLI profile workflows.
- Shipped Phase 1 release artifacts: Python wheel/sdist plus zip/tar.gz target bundles.
- Shipped Phase 2 Windows native installers (`.exe`, `.msi`) from CI.
- Shipped Phase 3 macOS native packages (`.dmg`, `.pkg`) from CI.
- Shipped Phase 4 Linux native packages (`.deb`, `.rpm`, AppImage) from CI.
- Added group-level profile defaults with inheritance into stored profiles.
- Added snippets command group.
- Added profile importers for Remmina, mRemoteNG, Termius-style JSON and MobaXterm session exports.
- Added SSH key helper and local key generation workflow.
- Added sync provider interface.
- Added loopback browser profile API backend with bearer authentication and policy enforcement.
- Added saved layout splitter-size persistence with validated restore for desktop sessions.
- Added GUI protocol presets and profile import previews before saving external profiles.
- Added versioned mounted-directory team sync proof-of-concept with conflict protection.
- Added install, verify, upgrade and uninstall smoke-test contract for native packages.
- Added real per-operation SFTP queue progress with fail-fast execution states.
- Added a bounded ANSI terminal-emulation backend to the embedded terminal widget.
- Added Kubernetes exec and hardened WinRM protocol adapters.

## v0.2.x

Release workflow support for Windows Authenticode and macOS Developer ID is
implemented in `.github/workflows/release.yml`, but this item is not marked
production-complete until the protected `release` environment contains the
required certificate, identity and notarization secrets and a signed release
has passed the remote asset audit.

## v0.3.x

- Apple notarization support is implemented in the macOS native workflow; the
  production prerequisite remains protected Developer ID/notary material.
- Extended Linux evidence workflows and native package mappings are present for
  32-bit Linux and ARMv7, but production readiness still requires matching
  online self-hosted builders and accepted release-bound evidence.
- The Web/PWA mobile contract is shipped and tested. APK publishing remains
  intentionally gated on a real native Android wrapper and is not claimed by
  the Web/PWA release channel.

## Current status

The repository-side implementation and verification gates for these roadmap
items pass. External release prerequisites are tracked separately in
[`PRODUCTION_READINESS.md`](PRODUCTION_READINESS.md); they must be satisfied
before a roadmap item is promoted to a 100% production claim.

## Next work for Codex

Use this section to choose the next change. Start from the latest verified
`origin/main` in an isolated checkout when the primary workspace has local
edits. Do one reproducible workflow at a time. Record the preset, app version,
OS, display scale, starting state, action, expected result, and actual result.
Keep this roadmap current as tasks are verified.

### 1. Fix the desktop workflows users hit first

- [ ] Retest the packaged Windows x64 build with a password-only SSH session.
  Refresh the monitoring footer, verify the reported values, and change presets
  with the connection open. An unavailable metric should stay distinguishable
  from a real zero. Inspect the failure reason when authentication or the
  remote probe fails. Check that an SSH-only enterprise policy allows the
  shell and continues to enforce the SFTP restriction.
- [ ] Reproduce terminal input and scrollback with a disposable SSH or PTY
  fixture. Scroll away from the live prompt and press Ctrl+C. Verify the
  interrupt reaches the active session and the viewport returns to the live
  prompt. Repeat inside an alternate-screen program, then verify the restored
  cursor, scrollback, and prompt after exit.
- [ ] Compare Native layout on a fresh launch, after opening a connection,
  after a Native → MobaXterm-style → Native round trip, and after restart.
  Verify that the toolbar, text fields, menus, and tab strip fit at 100%, 125%,
  150%, and 200% display scaling in a normal window and a narrow window.
- [ ] Measure responsiveness before tuning it. Record startup to first usable
  window, typing latency during a burst of terminal output, tab and preset
  switch latency, and idle CPU and memory with several sessions. Repeat with
  the same machine, settings, and fixture after each change. Use the
  measurements to trace GUI-thread work, redundant paint, background polling,
  and processes left alive after tabs close.

### 2. Bring each preset closer to its reference workflows

Use the versions below as comparison targets. Record the version actually
tested because an older screenshot, a newer release, or a different edition
can have different controls. Use the references to match control placement,
workflow order, keyboard behavior, and outcomes as closely as practical.
Use original Remote Ops Workspace icons, visual styling, copy, and assets.
Check an installed reference you can use at no cost when screenshots or
documentation leave an interaction unclear.

| Preset and comparison target | Workflows to compare |
| --- | --- |
| MobaXterm-style · MobaXterm 26.6 | Quick Connect, the saved-session tree, profile creation, toolbar tooltips and drop-downs, the SSH browser, folder follow, the monitoring footer, split panes, MultiExec target selection, and timed macro recording and playback. Confirm which tools are available in the edition tested, including Cron and Iperf. [MobaXterm features](https://mobaxterm.mobatek.net/features.html) |
| mRemoteNG-style · mRemoteNG 1.76.20 | Create and duplicate a connection in a folder, edit categorized Config properties, distinguish inherited and overridden values, filter the tree, open a connection in the selected panel, and inspect notifications after a failed connection. [mRemoteNG interface guide](https://mremoteng.readthedocs.io/en/latest/user_interface.html) |
| Remmina-style · Remmina 1.4.44 | Verify the profile list, protocol selection and search, plus the profile editor's Basic, Advanced, Behavior, SSH Tunnel, and Notes sections for supported protocols. Check that validation opens the section with the invalid field and that a cancelled edit preserves the saved profile. [Remmina features](https://www.remmina.org/remmina-features/) |
| Terminator workflows · Terminator 2.1.6 | Audit splits, pane title bars, focus movement, zoom and restore, saved layouts, and visible broadcast scope. Record whether each workflow belongs in the existing Native split workspace before proposing a separate preset. [Layouts](https://gnome-terminator.readthedocs.io/en/latest/layouts.html) · [Grouping](https://gnome-terminator.readthedocs.io/en/latest/grouping.html) |
| Termius-style · Termius 10.4.1 | Verify host search, cards and groups, host creation and details, key and snippet actions, port forwarding, and both panes of SFTP, including progress, cancellation, and errors. [Termius workflows](https://www.termius.com/) |
| SecureCRT-style · SecureCRT 9.7.4 | Verify the searchable Session Manager, active-session and tab status, the Command Manager, the button bar, and the session and audience selected when sending input. [SecureCRT features](https://vandyke.com/products/securecrt/features.html) |

For each workflow, walk through the same checklist in the reference and in
Remote Ops Workspace:

1. Find the entry point by mouse and keyboard. Inspect the toolbar and
   overflow menu, sidebar and dock layering, tab strip, context menu, and
   any modal or pop-up the workflow opens.
2. Check enabled, disabled, hovered, focused, pressed, and selected states.
   Tooltips should name the action and relevant shortcut. Check tab order,
   Escape and outside-click dismissal where applicable, and focus restoration
   after a menu or dialog closes.
3. Use the real create, edit, duplicate, save, and cancel routes for profiles.
   Check protocol-dependent fields, default values and inheritance, first
   invalid field, duplicate names, and reopen-after-save behavior with
   synthetic profile data. Check error, empty, loading, and connected states.
4. Verify the action's outcome on the active session or pane. Inspect narrow
   windows, light and dark themes, and display scaling for clipping, overlap,
   or inaccessible buttons. Keep keyboard actions and accessible names intact.

Reuse the shared profile storage, launch policy, and terminal backends.
Keep preset-specific changes in the preset and presentation modules where
possible. Use the relevant existing interaction tests and the real GUI
render checks before calling a workflow verified. Keep comparison captures
sanitized and use the packaged app to confirm installation-specific behavior.

```sh
python scripts/check_roadmap_truth.py
python scripts/check_gui_visual_metrics.py
python scripts/check_real_gui_render.py
python -m pytest -q tests/test_gui_operator_workflow_edges.py tests/test_gui_terminal_io_edges.py
```

Run `tests/test_windows_ssh_loopback.py` on native Windows for SSH and ConPTY
changes. Record the exact artifact and commit for any frozen-build result.
When a local check cannot run, record what blocked it and what the hosted
check actually covered.

### 3. Work toward 100/100 production readiness

- [ ] Preserve v1.0.30 as the immutable unsigned preview. For the next
  candidate, verify the AMD64 Debian package on Debian 13. Its v1.0.30 build
  used Ubuntu 26.04 and requires glibc 2.42. Investigate the preview runner
  baseline and rerun the package install, launcher, and loader checks on the
  intended host. Keep ARM64 verification separate.
- [ ] Use exact-commit CI on main and published artifact hashes as evidence.
  Record hosted retries and distinguish runner cancellations from failures
  inside a test. Complete the no-cost local and hosted checks available to a
  solo maintainer.
- [ ] Track native i386, armhf, Windows XP x86, and Windows XP x64 evidence in
  the protected platform registry. Keep container rehearsals and candidate
  build receipts as supporting evidence. Native acceptance requires eligible
  collectors and the release-bound runtime proof specified by the project.
  [Platform promotion runbook](PLATFORM_PROMOTION_RUNBOOK.md)
- [ ] Keep the eight MobaXterm articles open until the required native
  captures and acceptance exist. The unsigned preview can support local
  rehearsals. Production signing and any independent acceptance or
  governance signatures remain external gates under the current solo,
  no-spend constraint. Record what passed and what is still blocked before
  updating the score. [Parity ledger](MOBAXTERM_PARITY.md) · [Production readiness backlog](PRODUCTION_READINESS_BACKLOG.md)
