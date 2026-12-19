<div align="center">

# Remote Ops Workspace

### Operator-first remote terminal and connection workspace for SSH, RDP, VNC, SFTP, Mosh, Telnet, X11, SPICE, X2Go, ICA, HTTP/HTTPS, serial consoles, raw sockets, split panes, vaults, snippets, sync, CLI, GUI and Web/PWA.

![build](https://img.shields.io/badge/build-source--available-brightgreen)
[![unsigned previews](https://img.shields.io/badge/downloads-unsigned%20previews-orange)](https://github.com/Yunushan/remote-ops-workspace/releases)
![candidate](https://img.shields.io/badge/candidate-v1.0.37-yellow)
![license](https://img.shields.io/badge/license-0BSD-blue)
![runtime](https://img.shields.io/badge/runtime-Python%203.10--3.15-orange)
![interfaces](https://img.shields.io/badge/interfaces-CLI%20%7C%20GUI%20%7C%20Web-purple)
![targets](https://img.shields.io/badge/targets-Windows%20%7C%20Linux%20%7C%20macOS%20%7C%20BSD%20%7C%20Solaris%20%7C%20Android%20%7C%20iOS%20%7C%20Web-green)
![protocols](https://img.shields.io/badge/protocols-SSH%20%7C%20RDP%20%7C%20VNC%20%7C%20SFTP%20%7C%20Mosh%20%7C%20Telnet%20%7C%20SPICE%20%7C%20X2Go-yellow)

[Visual Overview](#visual-overview) • [Quick Start](#quick-start) • [CLI](#cli) • [GUI](#gui) • [Web/PWA](#webpwa) • [Feature Coverage](#feature-coverage) • [Platforms](#platform-support) • [Architecture](#architecture) • [Security](#security) • [License](#license)

English • [Türkçe](README.tr.md)

<br>

<img src="artifacts/readme/remote-ops-hero.png" alt="Remote Ops Workspace enterprise GUI overview showing protocol chips, feature counts and a dense operator console preview" width="100%">

</div>

---

## What this project is

**Remote Ops Workspace** is a 0BSD-licensed, cross-platform remote access workspace designed as an open foundation for the feature families people expect from MobaXterm, Remmina, mRemoteNG, Terminator and Termius.

It is intentionally built as an **adapter-first foundation**: the repo includes a working CLI, profile store, launcher command builders, optional encrypted vault support, GUI shell, Web/PWA shell, feature coverage manifest, tests, installers, CI and release scaffolding. Deep protocol rendering is delegated to native system tools such as OpenSSH, FreeRDP, TigerVNC, x2goclient, virt-viewer, PuTTY, Windows MSTSC, XQuartz/VcXsrv/Xorg, or future embedded protocol plugins.

> Not affiliated with Mobatek/MobaXterm, Remmina, mRemoteNG, GNOME Terminator, or Termius. Product names are used only to describe compatibility goals and feature coverage targets.

---

## Visual Overview

These Windows screenshots show the same nine sample connections in two layouts.
Use the list on the top toolbar to switch views while keeping your sessions open.
The v1.0.37 preview includes all five layouts and reduces the work needed
to keep background terminals up to date.

| MobaXterm-style | mRemoteNG-style |
| --- | --- |
| ![Session ribbon, sidebar and home screen](docs/desktop-presets/saved-sessions.png) | ![Connections tree and Config pane](docs/desktop-presets/mremoteng.png) |

[View all five layouts and their session editors](docs/desktop-presets/README.md),
including SecureCRT-style, Remmina-style and Termius-style.

### Remote Desktop and updates

On Windows, open a saved RDP profile or enter `rdp host.example.com:3389`
in Quick Connect. The desktop opens in a workspace tab in all six views.
Windows handles sign-in. Use **Disconnect** to end the session or **Open
externally** on a disconnected tab to launch the separate client.
[RDP settings and troubleshooting](docs/PROTOCOLS.md#windows-remote-desktop-tabs)

Choose **Help → Check for Updates…** in MobaXterm, SecureCRT or mRemoteNG
view. In Remmina and Termius, open **☰ Workspace actions**. Native view
has the same command in the bottom status bar. The check lists published
versions and lets you review the official release before installing.
[Upgrade and rollback instructions](docs/runbooks/UPGRADE_AND_ROLLBACK.md#check-for-desktop-updates)

<details>
<summary>Workflow diagrams and instructions for reproducing the previews</summary>

The animations and contact sheet below illustrate workflows using the
[static test layouts](docs/GUI_DESIGN.md). For screenshots from the running
desktop, see the [gallery](docs/desktop-presets/README.md).

<p align="center">
  <img src="artifacts/readme/gui-preset-tour.gif" alt="Animated tour of Remote Ops Workspace GUI presets including Native, MobaXterm-style, SecureCRT-style, Termius-style, Remmina-style and mRemoteNG-style" width="100%">
</p>

<p align="center">
  <img src="artifacts/readme/feature-workflow-tour.gif" alt="Animated feature workflow tour showing quick connect, split terminal panes, SFTP queue previews, vault audit safety and coverage metrics" width="100%">
</p>

<p align="center">
  <img src="artifacts/gui-design-previews/all-gui-designs-contact-sheet.png" alt="All GUI design presets contact sheet" width="100%">
</p>

With the desktop and development dependencies installed, run these checks
to regenerate the diagrams and capture the PyQt6 windows.

```bash
python scripts/render_gui_design_previews.py
python scripts/render_readme_media.py
python scripts/check_readme_media.py
python scripts/check_real_gui_render.py
```

</details>

---

## Quick Start

Project metadata accepts standard CPython 3.10 through 3.15 for source-host
installs. The stable `Python 3.15 readiness` context covers hosted Linux,
Windows and macOS on modern x64/ARM64 architectures. The separate
`Native Windows readiness` context covers the native Windows ConPTY/OpenSSH,
GUI render, interaction and tab-paint evidence job. The live `main` branch rule
must require both contexts for merge blocking. Release preflight also requires
both successful jobs from the same push-CI run for the exact tagged source SHA.
The Python 3.15 Windows x64 and ARM64 rows also rerun the real native
OpenSSH/ConPTY loopback proofs with skipping disabled and retain their JSON/JUnit
evidence.
Only completed workflow runs and their retained evidence artifacts prove a
revision.
Protected 32-bit and other platform-specific rows keep their narrower
evidence-backed boundaries. The 3.15 matrix follows the current upstream
release candidate until Python 3.15 reaches GA, and that compatibility evidence
does not turn the preview interpreter into a production recommendation. See
[`docs/PYTHON_SUPPORT.md`](docs/PYTHON_SUPPORT.md) for the exact boundary and
evidence requirements.

```bash
git clone https://github.com/Yunushan/remote-ops-workspace.git
cd remote-ops-workspace

python -m venv .venv
# Linux/macOS/BSD/Solaris
. .venv/bin/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1

pip install -e ".[desktop,security]"
row init
row welcome
row profile add --name lab-ssh --protocol ssh --host ssh.example.invalid --username admin
row connect lab-ssh --dry-run
row doctor
```

Start the desktop UI:

```bash
row gui
```

The Linux DEB, RPM, AppImage, and native tarball ship the standalone CLI.
For the Linux desktop, download the release's Python wheel and install it
with the desktop and security extras in a virtual environment. For example,
after downloading the v1.0.37 wheel:

```bash
python3 -m venv .row-desktop
. .row-desktop/bin/activate
python -m pip install './remote_ops_workspace-1.0.37-py3-none-any.whl[desktop,security]'
row gui
```

Start the browser/PWA UI:

```bash
row serve-web --host 127.0.0.1 --port 8765
```

---

## CLI

```bash
row init
row welcome
row profile add --name core-rdp --protocol rdp --host rdp.example.invalid --username administrator
row profile add --name switch-console --protocol serial --path /dev/ttyUSB0 --option baud=115200
row profile add --name jump-ssh --protocol ssh --host ssh.example.invalid --username admin --option proxy_jump=bastion --option keepalive_interval=30
row profile add --name lab-vnc --protocol vnc --host vnc.example.invalid --option fullscreen=true --option shared=true
row profile list
row profile show core-rdp
row connect core-rdp --dry-run
row connect core-rdp
row features
row platforms
row vault init
row vault status
row vault set prod/router-password --secret-env ROW_ROUTER_PASSWORD
row vault list
row vault delete old/router-password --force
row plugins list
row plugins validate
row plugins scaffold --out ./row-demo-plugin --name row-demo-plugin --module row_demo_plugin --protocol demo --client demo-client
row customizer build --out ./dist/corp-row --brand-name "Corp Ops" --profiles configs/profiles.example.json --lock-setting protocol=ssh
row customizer deployment-plan --brand-name "Corp Ops" --lock-setting protocol=ssh --update-url https://updates.example.com/row/stable.json --update-public-key ed25519:QSOApv2JQKG8cVcGoYv++5EDw9fXbYNnXShgESontvI= --json
row customizer evidence-bundle --brand-name "Corp Ops" --organization "Corp Ops" --lock-setting protocol=ssh --update-url https://updates.example.com/row/stable.json --update-public-key ed25519:QSOApv2JQKG8cVcGoYv++5EDw9fXbYNnXShgESontvI= --out-dir artifacts/deployment --bundle-manifest-evidence artifacts/bundle-manifest.txt --installer-evidence artifacts/installer-branding.txt --policy-evidence artifacts/policy-locks.txt --update-evidence artifacts/update-channel.txt --update-manifest artifacts/stable-update.json --bundle-manifest-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --sha256s-present --windows-exe-rebranded --windows-msi-rebranded --product-name-matches-brand --logo-applied --all-policy-surfaces-passed --https-update-url --signature-verified --organization-channel --json
row customizer update-verify --manifest artifacts/stable-update.json --public-key ed25519:QSOApv2JQKG8cVcGoYv++5EDw9fXbYNnXShgESontvI= --channel stable --organization "Corp Ops" --assets-dir artifacts --json
row customizer evidence-verify --evidence artifacts/deployment/moba-professional-deployment.json --assets-dir artifacts/deployment --json
row mobapt status --json
row mobapt runtime-status --json
row mobapt bundle-runtime --out dist/mobapt --tool bash --tool-source bash=vendor/mobapt/bin/bash --package htop=3.3 --package-source htop=3.3=vendor/mobapt/packages/htop-3.3.rowpkg --json
row mobapt install htop --json
row mobapt cache-verify --evidence artifacts/mobapt-cache-evidence.json --assets-dir artifacts --json
row servers status --json
row servers runtime-status --json
row servers bundle-runtime ssh --out dist/servers --runtime sshd --source vendor/servers/linux/ssh/sshd --system linux --json
row servers config-plan ftp --root . --json
row servers evidence-verify --evidence artifacts/servers-release-evidence.json --assets-dir artifacts --json
row servers start http --root . --dry-run --json
row servers start cron --crontab ./my-crontab --dry-run --json
row servers start iperf --dry-run --json
row features --coverage
row files ls lab-ssh /var/log --dry-run
row files get lab-ssh /etc/hosts --local ./hosts.copy --dry-run
row files queue lab-ssh --op "get /etc/hosts ./hosts.copy" --op "put ./build.tar.gz /tmp/build.tar.gz" --dry-run
row files preview-local ./README.md --json
row ssh-browser status --json
row ssh-browser overwrite upload ./build.tar.gz /tmp/build.tar.gz --destination-exists --json
row smartcard inventory-plan --provider microsoft-capi --json
row smartcard select-review lab-ssh --certificate-id cert-1 --certificate "cert-1|Operator Card|microsoft-capi" --add-to-mobagent --json
row smartcard ssh-browser-plan lab-ssh --certificate-id cert-1 --add-to-mobagent --json
row smartcard evidence-bundle lab-ssh --certificate-id cert-1 --certificate "cert-1|Operator Card|microsoft-capi|aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa|ssh-rsa AAAA operator-card" --out-dir artifacts/smartcard --management-evidence artifacts/smartcard-management.txt --selection-evidence artifacts/smartcard-selection.txt --mobagent-evidence artifacts/smartcard-mobagent.txt --browser-evidence artifacts/smartcard-browser.txt --add-to-mobagent --gui-visible --add-remove-controls --openssh-public-key-visible --expert-setting-visible --certificate-selected --profile-saved --global-add-setting --agent-loaded-certificate --same-parameters-sftp --multiplex-mode --real-connected-session --sftp-browser-open --json
row smartcard evidence-verify --evidence artifacts/moba-smartcard.json --assets-dir artifacts --json
row text preview README.md --json
row text diff README.md README.tr.md --json
row text open-remote lab-ssh /etc/app.conf --local app.conf.edit --remote-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --json
row text save-review lab-ssh /etc/app.conf --local app.conf.edit --original-remote-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --current-remote-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --json
row text evidence-bundle lab-ssh /etc/app.conf --out-dir artifacts/text-edit --local app.conf.edit --remote-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --open-evidence artifacts/text-open.txt --save-review-evidence artifacts/text-save-review.txt --save-evidence artifacts/text-save.txt --connected-evidence artifacts/text-connected.txt --real-connected-session --sftp-browser-open --editor-tab-visible --json
row text evidence-verify --evidence artifacts/moba-text-remote-edit.json --assets-dir artifacts --json
row snippet add --name uptime --command "uptime" --tag ops
row macro record --name triage --text "hostname" --replace --json
row macro replay triage --profile lab-ssh --dry-run --json
row macro capture-plan triage --json
row macro live-plan triage --profile lab-ssh --connected-profile lab-ssh --pane-id lab-ssh=lab-pane --json
row macro evidence-bundle triage --profile lab-ssh --out-dir artifacts/macro-live --capture-evidence artifacts/macro-capture.txt --review-evidence artifacts/macro-review.txt --replay-evidence lab-ssh=artifacts/macro-replay-lab-ssh.txt --connected-profile lab-ssh --pane-id lab-ssh=lab-pane --gui-record-button --gui-stop-button --gui-cancel-button --per-event-timing-captured --confirmation-prompt --cancel-prompt-verified --conflict-checked --real-connected-session --live-terminal-pane --per-keystroke-timing-replay --json
row macro evidence-verify --evidence artifacts/moba-macro-live.json --assets-dir artifacts --json
row layout save triage --pane profile:lab-ssh --pane command:top --orientation horizontal
row layout run triage --dry-run
row broadcast --group prod --command "hostname" --timeout 10 --json
row keygen --out ~/.ssh/id_ed25519_row --comment row
row nettool ping example.com --dry-run
row x11 status --display :0 --json
row x11 package-status --json
row x11 bundle-runtime --out dist/xserver --runtime xvfb --source vendor/xserver/linux/bin/Xvfb --system linux --json
row x11 smoke --display :0 --out artifacts/x11-smoke.json --json
row x11 evidence-verify --evidence artifacts/moba-xserver-release.json --assets-dir artifacts --json
row x11 stop --json
row sync push --to ~/RemoteOpsSync
row export --out backups/remote-ops-export.json
row import --in backups/remote-ops-export.json
row import --in confCons.xml --format mremoteng
row import --in ~/.local/share/remmina --format remmina
```

Profiles are normalized and validated before storage, import results, GUI edits and launch planning. The launcher never concatenates shell strings. Protocol launches are built as safe argument arrays and can be inspected with `--dry-run` before execution. Per-protocol profile options cover OpenSSH keepalives/proxies/host-key policy, Mosh ports/prediction, RDP display/security/device flags, VNC/SPICE/X2Go viewer flags and serial line settings; see [`docs/PROTOCOLS.md`](docs/PROTOCOLS.md).

Profile imports support the native ROW bundle plus Remmina `.remmina`, mRemoteNG `confCons.xml`, Termius-style JSON host lists and MobaXterm session bookmark exports. See [`docs/IMPORTERS.md`](docs/IMPORTERS.md). File transfer queues, previews and `--force` requirements for destructive SFTP actions are documented in [`docs/FILE_TRANSFER.md`](docs/FILE_TRANSFER.md). Protocol plugin scaffolding and validation are documented in [`docs/PLUGIN_DEVELOPMENT.md`](docs/PLUGIN_DEVELOPMENT.md).

---

## GUI

See the [desktop gallery](docs/desktop-presets/README.md) for live Windows
screenshots of all five product-style views and the session editor.

The PyQt6 desktop shell provides:

- session tree and quick-connect panel;
- profile create/edit/remove dialogs backed by the same profile store as the CLI;
- external protocol launch buttons;
- interactive SFTP file browser panes and transfer queue preview dialog for SSH/SFTP profiles;
- tabbed workspace for process-backed sessions with close confirmation and cleanup;
- process-backed terminal panes with stdout/stderr capture, masked secret entry and managed start/stop state, plus native Windows ConPTY transport for direct interactive OpenSSH SSH/SFTP prompts on Windows 10 version 1809 or newer;
- horizontal and vertical split-pane shells inspired by tiling terminals;
- selectable GUI view presets: Native, MobaXterm-style, SecureCRT-style, Termius-style, Remmina-style and mRemoteNG-style, with reproducible static previews and live PyQt6 render smoke checks documented in [`docs/GUI_DESIGN.md`](docs/GUI_DESIGN.md);
- saved layout selector plus create/edit/remove dialogs that open layout panes directly in the workspace;
- doctor/status panel;
- protocol launch plugin discovery through Python entry points plus `row plugins list` and `row plugins validate`;
- future extension seams for deeper PTY/qtermwidget/web terminal emulation.

Install optional GUI extras:

```bash
pip install -e ".[desktop,security]"
row gui
```

Windows native portable packages for x64 and ARM64 include a double-clickable
GUI launcher:

```text
Remote Ops Workspace GUI.exe
```

The same portable zips also keep `bin\row-gui.exe` and `bin\row.exe` for
scripted workflows. The 32-bit Windows x86 native package is CLI-first because
PyQt6 does not publish 32-bit Windows wheels.

---

## Web/PWA

`apps/web` contains a static browser workspace that can run as a PWA. It is useful for Android/iOS browser workflows, documentation demos and future API integration.

```bash
row serve-web --host 127.0.0.1 --port 8765
```

Then open the displayed URL from a browser or install it as a PWA. Binding to
`0.0.0.0`, `::` or another non-loopback interface requires
`--allow-public-bind`; use it only on trusted networks or inside the hardened
Docker entrypoint. The compose file publishes the container on
`127.0.0.1:8765` by default.

---

## Feature Coverage

Coverage target: **100% public feature-family mapping**, **100% adapter-ready coverage** and **100% implementation-backed workflow coverage** for the requested tools. These percentages measure repository implementation inventory. Runtime production readiness requires exact release, host execution, security and recovery evidence.

Coverage is generated from [`configs/feature_manifest.json`](configs/feature_manifest.json). Feature-family mapping answers whether each public feature family is represented by built-in code, external adapters, optional implementations, CLI/GUI workflows, platform scripts, or plugin extension points. Adapter-ready coverage and implementation-backed workflow coverage use implementation status and references to repository code. The legacy `production_parity_coverage` JSON key remains for compatibility. Its evidence identifies `implementation_backed`, while `release_backed` and `runtime_verified` remain false: manifest entries do not prove execution of a shipped release. This is not a proprietary native clone claim. The verifier checks real command paths, implementation symbols, shipped files and visible platform gaps; the separate production gate checks release execution and trust.

For the stricter MobaXterm Home/Professional parity backlog, see [`docs/MOBAXTERM_PARITY.md`](docs/MOBAXTERM_PARITY.md). That ledger tracks remaining product-depth articles beyond the generated feature-family score, with accepted release evidence recorded in [`configs/mobaxterm_parity_evidence.json`](configs/mobaxterm_parity_evidence.json) and checked by `python scripts/check_mobaxterm_parity_evidence.py`.

| Product target | Feature-family mapping | Adapter-ready coverage | Implementation-backed workflow coverage | Workflow gap to 100% | Feature families tracked |
|---|---:|---:|---:|---:|---:|
| MobaXterm | 100.0% | 100.0% | 100.0% | 0.0% | 50 |
| Remmina | 100.0% | 100.0% | 100.0% | 0.0% | 11 |
| mRemoteNG | 100.0% | 100.0% | 100.0% | 0.0% | 15 |
| Terminator | 100.0% | 100.0% | 100.0% | 0.0% | 8 |
| Termius | 100.0% | 100.0% | 100.0% | 0.0% | 22 |
| Devolutions Remote Desktop Manager | 100.0% | 100.0% | 100.0% | 0.0% | 26 |
| Royal TS / Royal TSX | 100.0% | 100.0% | 100.0% | 0.0% | 26 |
| Electerm | 100.0% | 100.0% | 100.0% | 0.0% | 19 |
| Tabby | 100.0% | 100.0% | 100.0% | 0.0% | 21 |
| SecureCRT | 100.0% | 100.0% | 100.0% | 0.0% | 19 |
| Xshell | 100.0% | 100.0% | 100.0% | 0.0% | 19 |
| Bitvise SSH Client | 100.0% | 100.0% | 100.0% | 0.0% | 9 |
| PuTTY | 100.0% | 100.0% | 100.0% | 0.0% | 11 |
| KiTTY | 100.0% | 100.0% | 100.0% | 0.0% | 12 |
| SuperPuTTY | 100.0% | 100.0% | 100.0% | 0.0% | 14 |
| Solar-PuTTY | 100.0% | 100.0% | 100.0% | 0.0% | 12 |
| MTPuTTY | 100.0% | 100.0% | 100.0% | 0.0% | 14 |
| Windows Terminal + OpenSSH | 100.0% | 100.0% | 100.0% | 0.0% | 17 |
| WinSCP | 100.0% | 100.0% | 100.0% | 0.0% | 10 |
| Apache Guacamole | 100.0% | 100.0% | 100.0% | 0.0% | 10 |
| XPipe | 100.0% | 100.0% | 100.0% | 0.0% | 16 |
| Muon SSH | 100.0% | 100.0% | 100.0% | 0.0% | 11 |
| ConEmu (with Cygwin / MSYS2 / SSH) | 100.0% | 100.0% | 100.0% | 0.0% | 12 |
| Cmder | 100.0% | 100.0% | 100.0% | 0.0% | 11 |
| Warp (macOS/Linux, Windows coming) | 100.0% | 100.0% | 100.0% | 0.0% | 12 |
| Hyper | 100.0% | 100.0% | 100.0% | 0.0% | 8 |
| X410 + any terminal (e.g., Windows Terminal, Alacritty) | 100.0% | 100.0% | 100.0% | 0.0% | 7 |
| Xming (or VcXsrv) + PuTTY / mRemoteNG | 100.0% | 100.0% | 100.0% | 0.0% | 10 |
| **Overall** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **70** |

Adapter-ready coverage and implementation-backed workflow coverage use manifest status weights without blanket per-product overrides. The legacy `platform_verified_readiness` key reports **100.0% overall build-contract coverage** for declared default-native, Termux/Web and Web/PWA channels. It explicitly reports `runtime_verified: false` and `production_readiness_percent: null`; the catalog score does not certify host support or production readiness. Manual Linux i386/armhf and legacy Windows rows remain visible. Protected platform goal parity is **0.0%** for the current accepted-evidence registry (status=missing-accepted-evidence); that separate goal requires actual evidence for Linux i386/armhf and Windows XP x86/x64 native-host readiness.
Linux i386/armhf and Windows XP native-host promotion to 100% is gated by
[`configs/platform_parity_promotion.json`](configs/platform_parity_promotion.json)
and `python scripts/check_platform_parity_promotion.py`; real builder output is
validated with `python scripts/check_platform_promotion_artifacts.py`. Manual
self-hosted Linux evidence is collected by
`.github/workflows/extended-platform-evidence.yml`, and accepted records live in
[`configs/platform_verified_evidence.json`](configs/platform_verified_evidence.json)
after `python scripts/check_platform_verified_evidence.py` passes. Generate a
candidate accepted record with
`python scripts/make_platform_verified_evidence_record.py`, then finalize it
with `python scripts/finalize_platform_verified_evidence_record.py` so the
record binds the staged upload command, review-bundle manifest, archive and
SHA-256 sidecar. Candidate generation must pass
`--staged-upload-out-dir <release-upload-staging-dir>`, and XP candidates must
also pass `--xp-evidence-output-dir <xp-evidence-output-dir>`. Linux
release-source upload staging must use
`python scripts/stage_extended_linux_evidence_upload.py`, and XP release-source
upload staging must use `python scripts/stage_xp_native_evidence_upload.py`;
both stagers re-check finalized accepted-record assets before upload and require
the public final record to use canonical LF-terminated, sorted JSON bytes. Linux
accepted records include builder identity JSON plus its matching SHA-256,
sanitized target-scoped host identity, workflow dispatch input binding and a
`linux_smoke_summary` carrying the native smoke release/run, runtime
architecture, OpenSSL and legacy-crypto-scope proof values.
Linux native smoke proof lines are exact single-occurrence bindings; substring
matches, duplicated pass/security lines or case variants of forbidden
weak-security proof lines are not promotion evidence.
Windows XP accepted records include sanitized host identity SHA-256 and require
each smoke command/file to bind the same host label and evidence run ID; the
XP smoke proof is captured on real XP x86/x64 hosts with
`scripts/xp_smoke_runner.cmd`, then packaged by a modern self-hosted
`xp-evidence` collector rather than treating the collector as the XP host.
XP smoke proof lines are exact single-occurrence bindings; duplicated source,
artifact, host, OS or security proof lines are rejected, and weak-security
contradictions are rejected case-insensitively.
`python scripts/check_platform_verified_evidence.py`
validates the registry in finalized-only mode and rejects
`--allow-unfinalized-candidates`; candidate validation stays inside the
generator, review-bundle and finalization commands before registry append.
The goal-specific gate is
`python scripts/check_platform_verified_evidence.py --require-goal-targets --require-review-bundles --release-tag v<project.version> --registry <signed-registry.json>`;
it must fail until linux-i386, linux-armhf, windows-xp-native-x86 and
windows-xp-native-x64 all have finalized accepted records for the same release tag,
same GitHub release repository, target-specific release source workflow file,
same release source head SHA and a positive release source run attempt in each record. Mixed-tag,
mixed-repository or mixed-source-head accepted records remain visible as aggregate evidence,
but the protected goal parity block stays incomplete until one release source has all four targets. The release/verifier promotion
gate is `python scripts/verify.py --quick --no-cli-smoke --require-platform-goal-targets --release-tag v<project.version> --platform-review-bundle-dir <bundle-dir> --release-assets-dir <release-assets-dir> --release-repository <owner>/<repo> --platform-evidence-registry <signed-registry.json>`,
which also runs `python scripts/check_protected_platform_goal.py --release-tag v<project.version> --require-complete --assets-dir <release-assets-dir> --repository <owner>/<repo> --registry <signed-registry.json>`
and `python scripts/check_release_publish_assets.py --assets-dir <release-assets-dir> --tag v<project.version> --repository <owner>/<repo> --require-platform-goal-targets --evidence-registry <signed-registry.json> --native-release-channel production-signed`
and must fail until the same four records are finalized and accepted from that same release source.
The static readiness report keeps `release_asset_provenance_complete=false`;
only the asset-backed protected goal gate can flip that proof state after
checking finalized records, review bundles and native release bytes.
This strict verifier also audits the published release and source runs. For
pre-publication staging, use the separate signed-registry goal, import and bundle
checks in the [promotion runbook](docs/PLATFORM_PROMOTION_RUNBOOK.md). Today Linux i386 and
armhf remain script-supported at 70.0% until matching release builders, default
release matrix entries, smoke evidence, checksum sidecars and native manifests
with target architecture/format binding exist. Windows XP native-host readiness remains 25.0% until a separate
XP-capable legacy toolchain, x86/x64 XP host smoke evidence captured with
`scripts/xp_smoke_runner.cmd`, native artifact evidence, modern `xp-evidence`
collector packaging, and a passing `python scripts/check_xp_native_evidence.py --evidence <evidence.json> --assets-dir <artifact-dir>` bundle exist; XP remote-target coverage stays 100.0% through isolated legacy-profile opt-ins.
After a release is published, audit the actual GitHub release and evidence
workflow runs with
`python scripts/check_platform_release_evidence_remote.py --repository <owner>/<repo> --release-tag v<project.version> --require-goal-targets --require-source-runs --require-source-artifact-bytes --require-final-record-bytes --require-release-asset-bytes --require-tag-source-head`;
it must still fail if finalized accepted records, protected evidence release
assets, published asset digests, sizes and bytes, published final accepted-record JSON bytes,
release tag Git object/source head SHA, exact successful source workflow run
metadata, non-expired source workflow artifacts bound to those runs, or source artifact ZIP
contents matching `release_asset_source.contains_files` are
missing, or if stale protected-platform native/evidence assets remain on the
release outside the audited accepted-evidence scope. The release workflow runs that audit after
`softprops/action-gh-release` uploads the assets, using read-only Actions
metadata access plus the repository token.
For local live audits, set `GH_TOKEN` or `GITHUB_TOKEN` with `contents:read`
and `actions:read` access so GitHub API rate limits or artifact authorization
cannot hide the real evidence state.

Run:

```bash
row features --coverage
row features --coverage --json
```

The JSON report includes `workflow_parity_contract` and `workflow_parity_evidence`. Each row lists mapped feature IDs, implementation status, implementation kind, manifest extension point and repository references behind the inventory percentage. Release execution and production readiness require the separate evidence gate in `docs/PRODUCTION_READINESS.md`.

| Feature family | MobaXterm | Remmina | mRemoteNG | Terminator | Termius | Project coverage |
|---|---:|---:|---:|---:|---:|---|
| SSH terminal sessions | ✅ | ✅ | ✅ | local shell | ✅ | Built-in OpenSSH adapter + profile store |
| RDP | ✅ | ✅ | ✅ | — | — | MSTSC/FreeRDP adapter |
| VNC | ✅ | ✅ | ✅ | — | — | TigerVNC/RealVNC adapter |
| SFTP/SCP/FTP file transfer | ✅ | profile/file features | — | — | ✅ | OpenSSH SFTP/SCP adapter + `row files` batch operations, transfer queues, previews, GUI SFTP pane |
| SSH-browser 26.4 behavior | ✅ | — | — | — | — | `row ssh-browser` persists side-by-side startup location, column widths and upload/download overwrite confirmation reviews; the connected PyQt Moba SFTP dock consumes the saved visibility, location and table-width state |
| Smart-card SSH / MobAgent | 26.4 CryptoAPI | — | — | — | OpenSSH | `row smartcard inventory-plan/select-review/mobagent-plan/ssh-browser-plan/evidence-bundle/evidence-verify` plus the PyQt Smart cards dialog cover certificate inventory, OpenSSH public-key retrieval, add/remove controls, SSH expert selection, MobAgent handoff, connected-session certificate/provider state and SHA-bound smart-card SSH-browser multiplex evidence |
| Text editor / diff | MobaTextEditor, MobaDiff | — | — | — | — | `row text preview/write/diff/remote-plan/open-remote/save-review/evidence-bundle/evidence-verify` with guarded saves, hash evidence, backups, SFTP get/put staging, direct connected editor-tab plans, PyQt SFTP-dock text editor widget, double-click open routing, save/diff capture, conflict reviews and SHA-bound remote-edit release evidence |
| Telnet/rlogin/rsh/raw sockets | ✅ | limited/plugins | ✅ | — | Telnet | External command adapters |
| Mosh | ✅ | plugins | — | — | ✅ | Mosh adapter |
| X11 forwarding / X server workflow | ✅ | X/SSH workflows | — | — | SSH forwarding | SSH `-X/-Y` + managed VcXsrv/XQuartz/Xorg/Xvfb runtime discovery, `row x11 bundle-runtime` packaged runtime assembly, packaged runtime preference, extension inventory, display collision checks, PID lifecycle state, X11 smoke evidence capture and forwarded-GUI release evidence verification |
| SPICE/X2Go/XDMCP | XDMCP | ✅ | — | — | — | virt-viewer/x2goclient/XDMCP adapters |
| ICA/Citrix | — | plugins | ✅ | — | — | `wfica` adapter |
| Session manager / groups / tags | ✅ | ✅ | ✅ | profiles | ✅ | JSON profile store, groups, tags, GUI profile editor |
| Tabs and split panes | ✅ | ✅ | ✅ | ✅ | multi-session | GUI shell + executable saved layouts and editor |
| Terminal syntax highlighting | ✅ | — | — | — | — | GUI terminal highlighter for prompts, notes, errors, warnings, IP addresses, paths and custom keyword rules |
| MobApt / Unix tools | ✅ | — | — | local shell | — | `row mobapt status` inventories Unix tools/package managers, `row mobapt runtime-status` scans ROW-owned Unix runtime/cache roots, `row mobapt bundle-runtime` assembles SHA-bound runtime/cache bundles, `row mobapt search/install/update` builds explicit host package-manager plans and `row mobapt cache-verify` validates offline package and terminal-use evidence |
| Embedded servers | ✅ | — | — | — | — | `row servers status/start/stop` covers loopback-safe HTTP serving plus SSH/SFTP, FTP, TFTP, Telnet, VNC and NFS daemon adapter lifecycle state. The Servers window also controls a per-user Cron scheduler and loopback Iperf 2 with optional stop timers. `row servers runtime-status/bundle-runtime/config-plan/evidence-verify` adds packaged daemon assembly/discovery, auth/hardening configuration plans, PyQt Servers dialog routing and client-proof release evidence validation |
| Broadcast input / command fanout | MultiExec | — | — | ✅ | snippets | Broadcast/fanout CLI with Moba-style MultiExec preview and per-target result reporting |
| Macros / snippets | ✅ | — | — | shortcuts | ✅ | Snippet model plus `row macro record/list/show/remove/replay/capture-plan/live-plan/evidence-bundle/evidence-verify` typed-event recording, SSH replay plans, PyQt terminal Record/Stop/Cancel/Replay controls, operator input capture, connected-pane timing plans, cancel prompts and SHA-bound live replay release evidence |
| Encrypted vault | passwords | password store | credential store | — | ✅ | Optional cryptography-based local vault |
| Cloud/team sync | shared sessions | — | shared config options | — | ✅ | Export/import + mounted/shared-directory provider |
| Keygen / SSH keys / agent | SSH keys | SSH keys | PuTTY keys | — | ✅ | OpenSSH keygen CLI |
| Hardware/FIDO keys | SSH support | SSH support | depends | — | ✅ | OpenSSH security-key keygen adapter |
| Portable mode | ✅ | packages | config portability | — | mobile/desktop | `ROW_HOME` portable data directory |
| Professional customization/deployment | Pro Customizer | — | — | — | teams | `row customizer build/deployment-plan/evidence-bundle/update-verify/evidence-verify` enterprise bundle, installer branding plan, administrator-owned OS machine-policy hard locks across profile storage, GUI editor, quick connect, launcher and Web/PWA (`ROW_HOME/policy.json` is a portable fallback only), signed update-manifest verification, SHA-bound deployment evidence, manifest and SHA256SUMS |
| Web/mobile access | — | Kasm/container options | — | — | ✅ | Static Web/PWA shell + Android/iOS/PWA docs |
| Plugin architecture | plugins | plugins | extensions | plugins | integrations | Python entry-point protocol launch plugins + `row plugins list`, `row plugins validate` and `row plugins scaffold` |

See [`docs/FULL_FEATURE_COVERAGE.md`](docs/FULL_FEATURE_COVERAGE.md) and [`configs/feature_manifest.json`](configs/feature_manifest.json) for the full coverage manifest.

---

## Platform Support

| Platform | Target mode | Notes |
|---|---|---|
| Windows 10/11 | CLI, GUI, Web/PWA | Native x86, x64 and ARM64 release targets; OpenSSH, MSTSC, PuTTY, VcXsrv, TigerVNC adapters |
| Windows 8.1 | CLI/Web best effort, remote target | Source install depends on a compatible Python stack; remote management through RDP/VNC/SSH/Telnet/serial/raw sockets |
| Windows 8/7 | Legacy source-only, remote target | Keep as managed endpoints; modern native runtime support requires a separate legacy dependency stack |
| Windows Vista/XP | Remote target only | Windows XP remote-target coverage is 100.0% for x86 and x64 endpoints through isolated legacy profiles; no modern native Python/PyQt installer |
| Windows Server 2012–2025 | CLI, GUI optional, Web/PWA | Works well as an operator jump host; x86/x64/ARM64 depends on runner and Python availability |
| Linux | CLI, GUI, Web/PWA | Default GitHub release builds x86_64/amd64 and aarch64/arm64 native packages; i386/i686 and armhf mappings are script-supported on matching builders |
| Unix | CLI, Web/PWA, GUI where Qt is available | POSIX shell and OpenSSH first |
| FreeBSD/OpenBSD/NetBSD/DragonFlyBSD | CLI, Web/PWA, GUI where PyQt6 is packaged | External protocol tools vary by ports/pkg availability |
| Solaris/illumos | CLI, Web/PWA, GUI if Python/Qt stack exists | Focus on OpenSSH, browser, serial/raw sockets |
| macOS Intel/Apple Silicon | CLI, GUI, Web/PWA | Qt 6.12 DMG and PKG installers require macOS 14.4 or later. OpenSSH, XQuartz, Microsoft Remote Desktop/FreeRDP, VNC viewers |
| Android | Web/PWA, Termux CLI | ARMv7 and ARM64 through Termux/Web; Android 12 through Android 16 (API 31-36) Web/PWA emulator CI; APK remains future work |
| iOS/iPadOS | Web/PWA | iOS/iPadOS 15 through 27.x Web/PWA contract with current and exact iOS 27 Xcode simulator smoke; native `.ipa` remains future work |
| Web | PWA shell | Static PWA shell; API/backend can be layered on |

---

## Architecture

```text
remote-ops-workspace/
├── src/remote_ops_workspace/     # Python core, CLI, GUI shell, vault, launchers
├── apps/web/                     # Static Web/PWA workspace
├── configs/                      # Example profiles, settings, feature and platform target manifests
├── docs/                         # Feature coverage, platform, security, runbooks
├── installers/                   # install.sh, install.ps1, install.bat
├── scripts/                      # platform doctor, release helper, support bundle
├── tests/                        # Unit tests for core behavior
└── .github/workflows/            # CI and release automation
```

Core design principles:

1. **No proprietary client code**: launch and integrate open/system protocol tools unless a future plugin adds an embedded engine.
2. **Safe-by-default launching**: command arrays instead of shell strings.
3. **Portable profiles**: JSON profile store, environment-driven data path, backup/export/import.
4. **Security boundary clarity**: local encrypted vault support, no secrets committed, redaction utilities.
5. **Plugin honesty**: protocol launch plugins are wired through entry points and can be validated with `row plugins validate`; broader backend seams stay documented as future work until they have a caller path.

---

## Security

- Do not commit real profiles, passwords, private keys, vault files, or customer hostnames.
- Use `ROW_HOME` only on a trusted single-user local filesystem for private
  operator data. POSIX private modes fail closed; Windows operators must
  independently provision and verify the root's current-user-only DACL.
- Store examples only under `configs/*.example.*`.
- Use `row connect NAME --dry-run` before launching newly imported profiles.
- Vault encryption requires the optional `security` extra: `pip install -e ".[security]"`.
- The `security` extra requires maintained `bcrypt>=5.0.0` for encrypted
  OpenSSH private-key serialization and `cryptography>=50.0.0`; there is no
  vulnerable legacy cryptography extra. Intel macOS release builders compile
  the maintained cryptography version from source. Windows x86 release
  artifacts omit bcrypt, cryptography, and truststore and prove that the
  affected security backends fail closed because this repository has no
  reviewed build chain for those packages on that architecture.
- Use `row vault set NAME --secret-env ENV` or `row vault set NAME --stdin` for automation so secret values are not placed in argv or shell history.
- `row vault get` requires `--out`; decrypted secrets are never printed to the terminal.
- `row keygen --passphrase-env` keeps software-key passphrases out of `ssh-keygen` argv by generating encrypted keys in-process.
- Shared profile validation checks protocol names, required targets, hosts, ports and URLs; command builders also validate snippets, broadcast payloads and X11 display names before starting external tools.
- Destructive SFTP actions, remote-overwrite-prone uploads and local-overwrite downloads are blocked before execution unless an operator passes `--force`; broad delete targets and remote globs are rejected for deletes/renames.
- `row serve-web` binds to loopback by default, adds static-app security headers, disables directory listing and requires `--allow-public-bind` for non-loopback interfaces. The web Docker image runs as a non-root user and compose binds to localhost with dropped Linux capabilities.
- Prefer SSH `proxy_jump`; `proxy_command` requires explicit `allow_unsafe_proxy_command=true`.
- Telnet, rlogin, rsh and FTP are cleartext legacy protocols and remain blocked
  unless the individual isolated target profile sets `allow_insecure_cleartext=true`;
  group default options cannot inherit this or another insecure protocol exception.
- SSHv1 legacy profiles require `--protocol ssh1`/`sshv1`,
  `--option allow_insecure_sshv1=true`, `--option legacy_target=windows-xp-32`
  or `windows-xp-64`, and `--option allow_legacy_crypto=true`; protocol v1
  remains insecure and should only be used for isolated legacy systems.
- Weak SSH algorithms and RDP `security=rdp` are blocked for modern profiles;
  Windows XP x86/x64 remote endpoints use isolated per-profile legacy opt-ins.
- Treat protocol plugins as trusted local Python code; use `row plugins validate` to catch load failures and invalid sample launch plans before using plugin-backed profiles.
- See [`SECURITY.md`](SECURITY.md) and [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md).

---

## Development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[desktop,security,dev]"
python scripts/verify.py
```

Pull-request and push CI runs `python scripts/verify.py --lint` across the
Python/OS matrix. A dedicated Linux job provisions `fontconfig` and
`fonts-dejavu-core`, installs the desktop extra, and runs
`python scripts/check_real_gui_render.py --require-pyqt6 --timeout-seconds 240`
against a live offscreen PyQt6 window. The renderer fails closed when Qt exposes
no font families, cannot resolve the probe glyphs, substitutes one tofu glyph,
or paints too little text ink. That job also runs `python
scripts/check_gui_interactions.py --require-pyqt6` for real button, menu, dialog,
search, terminal and saved-layout behavior.

A separate `windows-2025-vs2026` job uses `QT_QPA_PLATFORM=windows` to run both
the complete six-preset renderer/artifact validator and the interaction gate. It
uploads `gui-real-render-windows` and `gui-interactions-windows` independently
from the Linux `gui-real-render` and `gui-interactions-linux-offscreen`
artifacts. `python scripts/check_ci_workflow.py` keeps those gates from drifting.
That implementation job feeds the stable `Native Windows readiness` aggregate;
repository governance and exact-SHA release preflight require that aggregate.

Run the same live interaction gate locally with `make gui-interactions`. It
covers terminal input, context menus, selection/copy/paste, monitoring
controls and the six product-style layouts. The uploaded interaction manifest
also contains 20-sample p50, p95 and maximum latency evidence for the Qt event
loop, terminal-tab transitions, a 128-profile tree filter and incremental
terminal rendering. CI rejects a p95 above 100 ms for an idle event-loop turn,
250 ms for tab switching or profile filtering, and 400 ms for terminal append;
separate maximum budgets catch isolated freezes, and terminal append must keep
the live viewport anchored at the bottom.

The interaction gate declares **1024x768** as the minimum readiness-gated GUI
window boundary. Every preset must render at that exact size with its visible
toolbar actions inside the toolbar and with no Qt overflow-extension button;
central evidence panels, status cells and profile columns must also remain
inside their parent bounds without intersecting. Compact visible values retain
their exact label/value metadata and full literal tooltip. Larger supported
sizes are exercised too. Windows narrower than 1024 pixels are not part of the
release-readiness claim.

Use `python scripts/verify.py --require-real-gui` on a desktop-extra install
when local verification must fail unless the real PyQt6 GUI screenshot gate
runs instead of the dependency-missing fail-closed path.

After downloading the CI `gui-real-render` or `gui-real-render-windows`
artifact, run
`python scripts/check_real_gui_render_artifact.py --artifact-dir <artifact-dir>`
to validate the live PNG captures, manifest, PNG dimensions, sizes, SHA-256
hashes, measured product-style layout/topology evidence, platform-specific
capture mode, and per-capture `font_render_evidence`.

Use `python scripts/verify.py --quick` only for dependency-constrained review
environments where `pytest` is unavailable. See
[`docs/VERIFYING.md`](docs/VERIFYING.md).

Repository cleanup before tagging:

```bash
python scripts/check_repository_cleanup.py
python scripts/check_repository_cleanup.py --require-clean
```

Create local release bundles for the advertised targets:

```bash
python scripts/make_release.py
```

Version `1.0.37` is the release candidate. Published previews and their
release notes are listed on [GitHub Releases](https://github.com/Yunushan/remote-ops-workspace/releases).
To build and seal signed candidate assets, dispatch `.github/workflows/release.yml`
from the exact release tag on a trusted default-branch commit.
The separately dispatched `.github/workflows/release-promotion.yml` verifies
independently signed evidence and publishes only after all promotion gates pass.

The complete 100/100 production-readiness checklist, including signing secrets,
real evidence-host prerequisites, and the final promotion sequence, is in
[`docs/PRODUCTION_READINESS.md`](docs/PRODUCTION_READINESS.md). The current
weighted readiness score and the itemized backlog to close each gap are in
[`docs/PRODUCTION_READINESS_SCORECARD.md`](docs/PRODUCTION_READINESS_SCORECARD.md)
and
[`docs/PRODUCTION_READINESS_BACKLOG.md`](docs/PRODUCTION_READINESS_BACKLOG.md).
Release history is summarized in [`CHANGELOG.md`](CHANGELOG.md).

Signed installers are the production channel. Both protected Windows and macOS
signing stacks are required before `release.yml` can stage a candidate. The
separate `.github/workflows/versioned-unsigned-release.yml` workflow can build
the same standard download families from an exact `vX.Y.Z` tag and publish an
explicitly labeled **UNSIGNED PREVIEW** prerelease after the source and native
smoke and redistribution checks pass. This preview does not claim signed
installers, accepted protected-platform evidence, or production certification.

For branch-only review, `.github/workflows/unsigned-preview.yml` is an isolated
preview lane. It runs only from `preview` or `preview/*`, creates a uniquely named
`unsigned-preview-*` prerelease, and uploads source/Python assets marked
`UNSIGNED_PREVIEW.txt`. It cannot run from `main`, cannot respond to `v*` tags, and
does not change the protected production release or merge policy. Preview assets
are for smoke testing only and must never be treated as trusted production media.

Expected asset names for the v1.0.37 candidate are listed below.

| Target | Asset |
|---|---|
| Python wheel | `remote_ops_workspace-1.0.37-py3-none-any.whl` |
| Python sdist | `remote_ops_workspace-1.0.37.tar.gz` |
| Source/Python SBOM | `remote-ops-workspace-v1.0.37-sbom.cdx.json` |
| Source | `remote-ops-workspace-v1.0.37-source.zip` |
| Windows | `remote-ops-workspace-v1.0.37-windows.zip` |
| Linux | `remote-ops-workspace-v1.0.37-linux.tar.gz` |
| macOS | `remote-ops-workspace-v1.0.37-macos.tar.gz` |
| BSD | `remote-ops-workspace-v1.0.37-bsd.tar.gz` |
| Solaris/illumos | `remote-ops-workspace-v1.0.37-solaris.tar.gz` |
| Android/Termux | `remote-ops-workspace-v1.0.37-android-termux.tar.gz` |
| iOS/iPadOS Web/PWA | `remote-ops-workspace-v1.0.37-web-pwa.zip` |
| Web/PWA | `remote-ops-workspace-v1.0.37-web-pwa.zip` |
| Windows native | `remote-ops-workspace-v1.0.37-windows-<x86\|x64\|arm64>-setup.exe` |
| Windows native | `remote-ops-workspace-v1.0.37-windows-<x86\|x64\|arm64>.msi` |
| Windows native | `remote-ops-workspace-v1.0.37-windows-<x86\|x64\|arm64>-native.zip` |
| macOS native | `remote-ops-workspace-v1.0.37-macos-<x64\|arm64>.dmg` |
| macOS native | `remote-ops-workspace-v1.0.37-macos-<x64\|arm64>.pkg` |
| macOS native | `remote-ops-workspace-v1.0.37-macos-<x64\|arm64>-native-manifest.json` |
| Linux native | `remote-ops-workspace-v1.0.37-linux-<amd64\|arm64>.deb` |
| Linux native | `remote-ops-workspace-v1.0.37-linux-<x86_64\|aarch64>.rpm` |
| Linux native | `remote-ops-workspace-v1.0.37-linux-<x86_64\|aarch64>.AppImage` |
| Linux native | `remote-ops-workspace-v1.0.37-linux-<x86_64\|aarch64>-native.tar.gz` |
| Linux native | `remote-ops-workspace-v1.0.37-linux-<x86_64\|aarch64>-native-manifest.json` |
| Manifests | `remote-ops-workspace-v1.0.37-*-manifest.json` |
| Checksums | `remote-ops-workspace-v1.0.37-SHA256SUMS.txt` |

Native protocol rendering still depends on the external clients installed on the target system.
Windows x64 and ARM64 native portable zips include a top-level
`Remote Ops Workspace GUI.exe` double-click launcher, plus `bin\row-gui.exe`;
`bin\row.exe` remains the CLI entry point.
In those frozen Windows packages, `row gui` delegates to the sibling
`bin\row-gui.exe` launcher.
Windows XP/Vista/7/8 are supported as legacy remote targets, not as first-class
modern native operator hosts. Windows XP x86/x64 remote endpoints use isolated
per-profile legacy opt-ins so weak SSH/RDP compatibility does not lower modern
Windows 10/11, Linux or macOS defaults. The default GitHub workflow builds Windows
`x86`/`x64`/`arm64`, macOS `x64`/`arm64`, and Linux `x86_64`/`aarch64`
native jobs. The native build scripts also map Linux `i386`/`i686` and
`armhf` outputs for matching builders, but those are not uploaded by the
default release. Android remains Termux/Web with no APK published, and
iOS/iPadOS is Web/PWA only; no native `.ipa` or App Store package is published.
Mobile CI covers Android 12 through Android 16 (API 31-36) Web/PWA emulator
HTTP response smoke and iOS/iPadOS 15 through 27.x Web/PWA compatibility, with
current-runtime simulator smoke plus exact iOS 27 SDK and simulator validation
through the `apple-27-validation` job.
The machine-readable release decision lives in
[`configs/release_matrix.json`](configs/release_matrix.json), while
[`configs/platform_targets.json`](configs/platform_targets.json) remains the
broader platform support catalog exposed by `row platforms --json`.
That catalog also carries a `protected_readiness_goal` metadata block that
marks the static catalog boundary as `not native-host/readiness proof`, points
JSON consumers to `configs/platform_verified_evidence.json`, and records the
accepted-evidence plus asset-provenance gates for Linux i386/armhf and Windows
XP native-host readiness.
Release manifests include `size_bytes` and `sha256` for each artifact. Candidate
build jobs use read-only checkout credentials.
The release workflow starts with a `release-preflight` job that resolves the
requested tag once, exports its exact commit SHA, checks that it is on the
trusted default-branch history, and runs
`python scripts/verify.py --quick --no-cli-smoke --release-tag <tag>`, an
exact-SHA CI evidence check,
`python scripts/check_protected_platform_goal.py --release-tag <tag> --show-requirements`
and `python scripts/check_repository_cleanup.py --require-clean`. Source
and native candidate jobs depend on that preflight and check out the frozen
commit SHA. The protected-platform command
in preflight is a readiness report, not a 4/4 accepted-evidence gate.
Windows XP proof for those accepted records is captured on real XP hosts with
`scripts/xp_smoke_runner.cmd`; the modern self-hosted `xp-evidence` collector
packages and validates staged evidence, but is not counted as the XP host.
Linux accepted records in the same path must include `linux_smoke_summary`
runtime, OpenSSL and profile-only legacy crypto proof values alongside the
captured smoke log hash.
The complete 100/100 production-readiness checklist and external prerequisite
matrix is [`docs/PRODUCTION_READINESS.md`](docs/PRODUCTION_READINESS.md).
Once the candidate is sealed and independently approved, dispatch
`release-promotion.yml` from the same immutable tag. Use the exact build run,
candidate inventory artifact ID and digest, and the signed evidence commit SHA.
The exact-tag `release-promotion.yml` workflow imports protected-platform
assets using the registry from the signed compliance bundle. It runs
`python scripts/check_protected_platform_goal.py --release-tag <tag> --require-records-complete --show-requirements --registry <signed-registry.json>`
and
`python scripts/check_platform_verified_evidence.py --require-goal-targets --require-review-bundles --release-tag <tag> --registry <signed-registry.json>`,
then runs
`python scripts/import_platform_evidence_artifacts.py --release-tag <tag> --require-goal-targets --out-dir release-assets --verify-source-run --repository <owner>/<repo> --registry <signed-registry.json> --release-head-sha <release-sha>`
to copy only same-tag, same-repository, workflow-file, source-head and
run-attempt-bound accepted evidence artifacts into the release asset directory
after checking exact source artifact `workflow_run.id`,
`workflow_run.head_sha`, `workflow_run.repository_id` and
`workflow_run.head_repository_id` binding when exact repository IDs are
available, artifact created_at inside the exact source run creation/start/update window
when GitHub exposes timestamps, plus downloaded source artifact native artifact SHA-256 values and
review-bundle size/SHA-256 values against the finalized accepted record,
then runs
`python scripts/check_platform_review_bundle_artifacts.py --bundle-dir release-assets --require-goal-targets --release-tag <tag> --require-final-record-assets --registry <signed-registry.json>`
against the imported review bundles and finalized public record JSON files
before upload; final public records must use canonical LF-terminated sorted JSON
bytes so post-upload release asset digests are stable. The source evidence
workflows reject empty uploads, exclude hidden files and retain the scoped
evidence for 90 days. The exact-tag promotion job verifies the imported
protected evidence before including it in the same draft-first,
attested production inventory. Linux i386, Linux armhf,
windows-xp-native-x86 and windows-xp-native-x64 require finalized accepted
evidence records for the same release tag, GitHub release repository,
target-specific release source workflow file, release source head SHA and
per-record release source run attempt before any 100%
platform-readiness or native-host parity claim.
The static readiness report intentionally leaves
`release_asset_provenance_complete=false`; the asset-backed protected goal gate
is the proof that finalized accepted records, review bundles and native release
bytes match before upload.
The single exact-tag publish job runs
`python scripts/check_release_publish_assets.py --assets-dir release-assets --tag <tag> --repository <owner>/<repo> --require-platform-goal-targets --evidence-registry <signed-registry.json> --native-release-channel production-signed`
to verify the downloaded asset set, finalized protected-platform records,
review bundles, native artifacts, checksum sidecars and release manifest
against `configs/release_matrix.json`, the release-specific signed registry
and the accepted review-bundle hashes. Use
`configs/platform_verified_evidence.json` as the registry template. Core publish validates
`configs/mobaxterm_parity_evidence.json` structurally but does not require its
8/8 backlog to be complete; `--require-mobaxterm-parity-complete` is a separate
hard gate for any release or readiness report that explicitly claims complete
strict MobaXterm Home/Professional product-depth parity.
After publication, the aggregate release audit runs
`python scripts/check_platform_release_evidence_remote.py --repository <owner>/<repo> --release-tag <tag> --require-goal-targets --require-source-runs --require-source-artifact-bytes --require-final-record-bytes --require-release-asset-bytes --require-tag-source-head`
against the actual GitHub release, requiring published asset digests, sizes and bytes,
published final accepted-record JSON bytes, release tag Git object/source head SHA,
exact source workflow run metadata,
and source artifact `workflow_run.id`,
`workflow_run.head_sha`, `workflow_run.repository_id` and
`workflow_run.head_repository_id` binding when GitHub exposes repository IDs,
plus artifact created_at inside the exact source run creation/start/update window when
GitHub exposes timestamps, and source artifact ZIP contents matching
`release_asset_source.contains_files`.
Local live runs should set `GH_TOKEN` or `GITHUB_TOKEN` with `contents:read`
and `actions:read` access before auditing the published release.
Python release tooling is constrained by `requirements-release.txt` and recorded
in each release manifest through `configs/release_toolchain.json`. Native
Windows, macOS and Linux jobs also emit per-platform `native-SHA256SUMS.txt`
sidecars for their native artifacts and manifests. Linux AppImage builds use
appimagetool 1.9.1 from a versioned release URL and refuse to execute it unless
its architecture-specific reviewed SHA-256 matches. They also pin the embedded
type-2 runtime to release `20251108`, verify its architecture-specific SHA-256,
and pass it explicitly with `--runtime-file`.
Native installer smoke coverage is declared in
[`configs/native_installer_smoke.json`](configs/native_installer_smoke.json)
and checked by `python scripts/check_native_installer_smoke.py`. The release
workflow runs `scripts/smoke_windows_native.ps1`,
`scripts/smoke_macos_native.sh` and `scripts/smoke_linux_native.sh` after native
builds and before upload, covering install, verify, same-version reinstall and uninstall paths
for `.exe`, `.msi`, `.dmg`, `.pkg`, `.deb`, `.rpm` and AppImage artifacts.

Release phases:

| Phase | Release assets | Status |
|---|---|---|
| 1 | Python wheel/sdist plus zip/tar.gz target bundles | Active |
| 2 | Windows `.exe`, `.msi`, and portable `.zip` | Active |
| 3 | macOS `.dmg` and `.pkg` | Active |
| 4 | Linux `.deb`, `.rpm`, AppImage, and native tarball | Active |

See [`docs/RELEASE_STRATEGY.md`](docs/RELEASE_STRATEGY.md).

---

## License

0BSD. See [`LICENSE`](LICENSE).
