# Support-Agent Desktop Build Process

## Target

The desktop release is a native Qt application that reuses the existing Support-Agent solver, signed endpoint channel, consent policy and auto-ticketing backend.

The GUI is presentation only. It does not receive a raw shell or bypass the action policy.

## Development loop

```text
edit Python / Qt UI
      |
      v
run automated tests with Qt offscreen
      |
      v
run support-agent-user from source
      |
      v
manual desktop UX test
      |
      v
build Windows portable package
      |
      v
verify ZIP checksum
      |
      v
endpoint test on another Windows PC
```

## Run from source

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,build]"
$env:QT_QPA_PLATFORM="offscreen"
pytest
Remove-Item Env:QT_QPA_PLATFORM
support-agent-user
```

`support-agent-user` and `support-agent-desktop` both launch the native application.

The previous browser portal remains available for debugging:

```powershell
support-agent-web
```

## Build Windows package

From the repository root:

```powershell
.\scripts\build_windows.ps1
```

The script performs:

1. Python 3.12+ validation.
2. Dependency installation.
3. `pip check`.
4. Full pytest run with Qt in offscreen mode.
5. Clean PyInstaller build.
6. Verification that `Support-Agent.exe` exists.
7. Portable ZIP creation.
8. SHA-256 checksum generation.

Expected output:

```text
dist/
├── Support-Agent/
│   ├── Support-Agent.exe
│   └── runtime files...
├── Support-Agent-windows-x64.zip
└── Support-Agent-windows-x64.sha256
```

For a packaging-only iteration after tests already passed:

```powershell
.\scripts\build_windows.ps1 -SkipTests
```

## Automated artifact build

`.github/workflows/windows-desktop.yml` is designed to build the same portable ZIP on `windows-latest` when manually dispatched or when a `v*` tag is pushed.

The workflow uploads:

```text
Support-Agent-windows-x64.zip
Support-Agent-windows-x64.sha256
```

The repository currently has an existing GitHub Actions startup failure that occurs before jobs are created. The workflow is ready for use once that repository-level Actions condition is corrected.

## GUI acceptance checklist

Before a desktop build is considered ready for user testing:

- app opens without a terminal window;
- empty requests are rejected clearly;
- Solve my issue does not freeze the UI;
- evidence is separated from diagnosis;
- consent buttons appear only for an approved repair;
- repair verification is visible;
- escalation shows ticket ID and stop reason;
- error logs remain bounded/redacted;
- endpoint secret is never rendered;
- standalone mode still works;
- connected mode uses the signed endpoint channel;
- verified guide SVGs render correctly;
- no unsupported repair is presented as solved.

## Packaging strategy

During active development, use PyInstaller `onedir` rather than `onefile`.

Why:

- faster Qt startup;
- easier inspection of missing plugins/assets;
- fewer antivirus false positives during testing;
- simpler crash debugging;
- cleaner update path for individual runtime files.

After the desktop UX and endpoint behavior are stable, the next packaging stage should wrap the tested folder in a signed Windows installer rather than converting immediately to a one-file executable.
