"""Verified rolling-release updates for packaged MultiV builds."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import time
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from build_info import APP_BUILD_NUMBER, APP_COMMIT, APP_VERSION

GITHUB_REPOSITORY = "BR3XALITYalt/MultiV"
ROLLING_TAG = "rolling"
RELEASE_API_URL = (
    f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/tags/{ROLLING_TAG}"
)
MAX_DOWNLOAD_BYTES = 1_500 * 1024 * 1024


@dataclass(frozen=True)
class UpdateInfo:
    """A release asset whose metadata and SHA-256 have been checked."""

    version: str
    build_number: int
    commit: str
    filename: str
    download_url: str
    sha256: str
    release_url: str


def is_packaged() -> bool:
    """Return True when running from a PyInstaller application bundle."""
    return bool(getattr(sys, "frozen", False))


def platform_key() -> str | None:
    """Return the release asset key for this operating system and CPU."""
    machine = platform.machine().casefold()
    if machine not in {"x86_64", "amd64"}:
        return None
    if sys.platform == "win32":
        return "windows-x86_64"
    if sys.platform.startswith("linux"):
        return "linux-x86_64"
    return None


def _request_bytes(url: str, *, timeout: float = 12.0) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": "MultiV-Updater",
            "Accept": "application/vnd.github+json",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read(MAX_DOWNLOAD_BYTES + 1)


def _request_json(url: str) -> dict[str, Any]:
    data = _request_bytes(url)
    if not data or len(data) > MAX_DOWNLOAD_BYTES:
        raise RuntimeError("The update server returned an empty or oversized response.")
    try:
        result = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The update server returned invalid JSON.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("The update server returned an invalid response.")
    return result


def _expected_filename(key: str) -> str:
    return {
        "windows-x86_64": "MultiV-windows-x86_64.exe",
        "linux-x86_64": "MultiV-linux-x86_64.AppImage",
    }[key]


def _expected_versioned_filename(
    key: str, build_number: int, run_attempt: int = 1
) -> str:
    """Return the immutable asset name for one rolling build attempt."""
    extension = ".exe" if key == "windows-x86_64" else ".AppImage"
    return f"MultiV-{key}-{int(build_number)}-a{int(run_attempt)}{extension}"


def parse_update_manifest(
    manifest: dict[str, Any],
    *,
    key: str,
    current_build: int = APP_BUILD_NUMBER,
    release_url: str = "",
) -> UpdateInfo | None:
    """Validate a rolling manifest and return a newer asset for this platform."""
    if manifest.get("channel") != "rolling":
        raise RuntimeError("The update manifest is not a rolling release.")
    try:
        build_number = int(manifest["build_number"])
        run_attempt = int(manifest.get("run_attempt", 1))
        version = str(manifest["version"]).strip()
        commit = str(manifest["commit"]).strip()
        asset = manifest["assets"][key]
        filename = str(asset["filename"])
        download_url = str(asset["url"])
        digest = str(asset["sha256"]).casefold()
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("The update manifest is missing required fields.") from exc

    if build_number < 1 or run_attempt < 1 or not version or not commit:
        raise RuntimeError("The update manifest contains invalid build metadata.")
    if build_number <= int(current_build):
        return None
    if filename != _expected_filename(key):
        raise RuntimeError("The update manifest names an unexpected application package.")
    expected_url = (
        f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
        f"{ROLLING_TAG}/{filename}"
    )
    if download_url != expected_url:
        raise RuntimeError("The update manifest contains an unexpected download URL.")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError("The update manifest contains an invalid SHA-256 checksum.")

    # Keep the stable fields for older installed clients. New clients prefer
    # build-numbered assets, whose URLs are never reused for different content.
    immutable_fields = ("immutable_filename", "immutable_url", "immutable_sha256")
    if any(field in asset for field in immutable_fields):
        if not all(field in asset for field in immutable_fields):
            raise RuntimeError("The update manifest has incomplete immutable package metadata.")
        immutable_filename = str(asset["immutable_filename"])
        immutable_url = str(asset["immutable_url"])
        immutable_digest = str(asset["immutable_sha256"]).casefold()
        expected_immutable_filename = _expected_versioned_filename(
            key, build_number, run_attempt
        )
        expected_immutable_url = (
            f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
            f"{ROLLING_TAG}/{expected_immutable_filename}"
        )
        if immutable_filename != expected_immutable_filename:
            raise RuntimeError("The update manifest names an unexpected immutable package.")
        if immutable_url != expected_immutable_url:
            raise RuntimeError("The update manifest contains an unexpected immutable download URL.")
        if not re.fullmatch(r"[0-9a-f]{64}", immutable_digest):
            raise RuntimeError("The update manifest contains an invalid immutable SHA-256 checksum.")
        filename = immutable_filename
        download_url = immutable_url
        digest = immutable_digest

    return UpdateInfo(
        version=version,
        build_number=build_number,
        commit=commit,
        filename=filename,
        download_url=download_url,
        sha256=digest,
        release_url=release_url,
    )


def check_for_update() -> UpdateInfo | None:
    """Check the rolling release for a newer package matching this platform."""
    if not is_packaged():
        return None
    key = platform_key()
    if key is None:
        return None

    release = _request_json(RELEASE_API_URL)
    if release.get("draft") or not release.get("prerelease"):
        raise RuntimeError("The rolling update release is not published as a prerelease.")

    assets = release.get("assets")
    if not isinstance(assets, list):
        raise RuntimeError("The rolling release has no application assets.")
    stable_manifest_asset = None
    immutable_manifests: list[tuple[int, int, dict[str, Any]]] = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if name == "multiv-update.json":
            stable_manifest_asset = asset
            continue
        match = re.fullmatch(r"multiv-update-([0-9]+)-a([0-9]+)\\.json", name)
        if match:
            immutable_manifests.append(
                (int(match.group(1)), int(match.group(2)), asset)
            )

    if immutable_manifests:
        manifest_build, manifest_attempt, manifest_asset = max(
            immutable_manifests, key=lambda item: (item[0], item[1])
        )
        immutable_manifest_name = str(manifest_asset.get("name") or "")
        expected_manifest_url = (
            f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
            f"{ROLLING_TAG}/{immutable_manifest_name}"
        )
        immutable_manifest = True
    else:
        manifest_asset = stable_manifest_asset
        if manifest_asset is None:
            raise RuntimeError("The rolling release does not contain its update manifest.")
        manifest_build = manifest_attempt = 0
        immutable_manifest_name = "multiv-update.json"
        expected_manifest_url = (
            f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
            f"{ROLLING_TAG}/multiv-update.json"
        )
        immutable_manifest = False

    manifest_url = str(manifest_asset.get("browser_download_url") or "")
    if manifest_url != expected_manifest_url:
        raise RuntimeError("The rolling release contains an unexpected manifest URL.")

    manifest = _request_json(manifest_url)
    if immutable_manifest:
        try:
            actual_identity = (
                int(manifest["build_number"]),
                int(manifest.get("run_attempt", 1)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("The rolling release contains invalid immutable manifest metadata.") from exc
        if actual_identity != (manifest_build, manifest_attempt):
            raise RuntimeError("The immutable update manifest does not match its release asset name.")

    return parse_update_manifest(
        manifest,
        key=key,
        release_url=str(release.get("html_url") or ""),
    )


def _download_verified_update(info: UpdateInfo, destination: Path) -> Path:
    request = Request(
        info.download_url,
        headers={"User-Agent": "MultiV-Updater"},
    )
    digest = hashlib.sha256()
    total = 0
    try:
        with urlopen(request, timeout=60) as response, destination.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("The update package exceeds the download size limit.")
                digest.update(chunk)
                output.write(chunk)
        if total == 0:
            raise RuntimeError("The update package was empty.")
        if digest.hexdigest() != info.sha256:
            raise RuntimeError("The update package SHA-256 checksum did not match.")
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def _windows_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _schedule_windows_update(installer: Path) -> None:
    """Launch a detached helper that installs the package after MultiV exits."""
    executable = Path(sys.executable).resolve()
    install_dir = executable.parent
    default_install_dir = Path(
        os.environ.get("ProgramFiles", r"C:\Program Files")
    ) / "MultiV"
    script_path = Path(tempfile.gettempdir()) / f"multiv-update-{uuid.uuid4().hex}.ps1"
    log_path = Path(tempfile.gettempdir()) / "MultiV-update.log"

    script = f"""$ErrorActionPreference = 'Stop'
$ParentProcessId = {os.getpid()}
$Installer = {_windows_quote(str(installer))}
$InstallDir = {_windows_quote(str(install_dir))}
$DefaultInstallDir = {_windows_quote(str(default_install_dir))}
$OriginalExecutable = {_windows_quote(str(executable))}
$LogPath = {_windows_quote(str(log_path))}
$MachineUninstallKey = 'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{{7C8D40C3-9EAA-49E0-8CB1-7819402B4761}}_is1'
$UserUninstallKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{{7C8D40C3-9EAA-49E0-8CB1-7819402B4761}}_is1'

function Write-UpdateLog([string]$Message) {{
    $Timestamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -LiteralPath $LogPath -Value "[$Timestamp] $Message"
}}

try {{
    Write-UpdateLog "Updater helper started. Waiting for MultiV process $ParentProcessId."
    $Parent = $null
    try {{
        $Parent = [System.Diagnostics.Process]::GetProcessById($ParentProcessId)
    }} catch [System.ArgumentException] {{
        $Parent = $null
    }}

    if ($null -ne $Parent) {{
        if (-not $Parent.WaitForExit(120000)) {{
            throw "MultiV did not exit within 120 seconds. The installer was not started."
        }}
        $Parent.Dispose()
    }}
    Write-UpdateLog "MultiV has exited."

    # PyInstaller helper processes can outlive the GUI and keep DLLs in
    # the installation's _internal directory locked. Wait briefly, then
    # terminate only processes whose executable is inside this installation.
    $InstallRoot = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\\') + '\\'
    function Get-MultiVChildProcesses {{
        $Processes = @()
        try {{
            $Processes = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {{
                $_.ProcessId -ne $PID -and
                $_.ExecutablePath -and
                $_.ExecutablePath.StartsWith($InstallRoot, [System.StringComparison]::OrdinalIgnoreCase)
            }})
        }} catch {{
            throw "Could not verify that MultiV helper processes have exited: $($_.Exception.Message)"
        }}
        return $Processes
    }}

    $Deadline = [DateTime]::UtcNow.AddSeconds(15)
    $Remaining = @(Get-MultiVChildProcesses)
    while ($Remaining.Count -gt 0 -and [DateTime]::UtcNow -lt $Deadline) {{
        Start-Sleep -Milliseconds 250
        $Remaining = @(Get-MultiVChildProcesses)
    }}
    if ($Remaining.Count -gt 0) {{
        foreach ($ProcessInfo in $Remaining) {{
            try {{
                Write-UpdateLog "Closing leftover process $($ProcessInfo.Name) (PID $($ProcessInfo.ProcessId))."
                Stop-Process -Id $ProcessInfo.ProcessId -Force -ErrorAction Stop
            }} catch {{
                Write-UpdateLog "Could not close PID $($ProcessInfo.ProcessId): $($_.Exception.Message)"
            }}
        }}
        Start-Sleep -Milliseconds 750
        $Remaining = @(Get-MultiVChildProcesses)
    }}
    if ($Remaining.Count -gt 0) {{
        $Pids = ($Remaining | ForEach-Object {{ "$($_.Name) PID $($_.ProcessId)" }}) -join ', '
        throw "MultiV helper processes are still using installation files: $Pids"
    }}
    Write-UpdateLog "No remaining MultiV processes are holding installation files."

    # Keep existing installer locations. Portable copies move to Program Files.
    if (
        -not (Test-Path -LiteralPath $MachineUninstallKey) -and
        -not (Test-Path -LiteralPath $UserUninstallKey)
    ) {{
        $InstallDir = $DefaultInstallDir
    }}
    Write-UpdateLog "Starting installer for $InstallDir."

    # Force-close processes holding files that the installer must replace.
    # Do not let Restart Manager relaunch browser helpers against mixed old/new files.
    $InstallerArguments = '/NORESTART /SP- /NOAUTOLAUNCH /CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS /NORESTARTAPPLICATIONS /LOGCLOSEAPPLICATIONS /DIR="' + $InstallDir + '"'
    $InstallerProcess = Start-Process -FilePath $Installer -ArgumentList $InstallerArguments -Verb RunAs -Wait -PassThru
    if ($null -eq $InstallerProcess -or $InstallerProcess.ExitCode -ne 0) {{
        $ExitCode = if ($null -eq $InstallerProcess) {{ 'unknown' }} else {{ $InstallerProcess.ExitCode }}
        throw "The MultiV installer exited with code $ExitCode."
    }}
    Write-UpdateLog "Installer completed successfully."

    $InstalledExecutable = Join-Path $InstallDir 'MultiV.exe'
    if (-not (Test-Path -LiteralPath $InstalledExecutable -PathType Leaf)) {{
        throw "The installer completed, but MultiV.exe was not found in $InstallDir."
    }}

    Write-UpdateLog "Starting updated MultiV."
    Start-Process -FilePath $InstalledExecutable -WorkingDirectory $InstallDir
}} catch {{
    $Failure = $_.Exception.Message
    Write-UpdateLog "UPDATE FAILED: $Failure"

    # A cancelled elevation prompt or failed install must not leave the user
    # with a closed application. Restart the previous copy and show the log path.
    if (Test-Path -LiteralPath $OriginalExecutable -PathType Leaf) {{
        try {{
            Start-Process -FilePath $OriginalExecutable -WorkingDirectory (Split-Path -Parent $OriginalExecutable)
        }} catch {{
            Write-UpdateLog "Could not restart the previous application: $($_.Exception.Message)"
        }}
    }}
    try {{
        Add-Type -AssemblyName PresentationFramework
        $Message = "MultiV could not complete the update." + [Environment]::NewLine + [Environment]::NewLine + $Failure + [Environment]::NewLine + [Environment]::NewLine + "Details: $LogPath"
        [System.Windows.MessageBox]::Show(
            $Message,
            "MultiV update failed",
            [System.Windows.MessageBoxButton]::OK,
            [System.Windows.MessageBoxImage]::Error
        ) | Out-Null
    }} catch {{
        Write-UpdateLog "Could not display the update error dialog."
    }}
}} finally {{
    Remove-Item -LiteralPath $Installer -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
}}
"""
    script_path.write_text(script, encoding="utf-8")

    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    if not powershell.is_file():
        located = shutil.which("powershell.exe")
        if located:
            powershell = Path(located)
        else:
            script_path.unlink(missing_ok=True)
            installer.unlink(missing_ok=True)
            raise RuntimeError(
                "Windows PowerShell could not be found. The update was downloaded, "
                "but MultiV has not been closed."
            )

    flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    try:
        helper = subprocess.Popen(
            [
                str(powershell),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
        # Confirm that the detached helper actually started before allowing the
        # GUI to close. This catches missing executables and immediate launch errors.
        time.sleep(0.35)
        exit_code = helper.poll()
        if exit_code is not None:
            details = ""
            try:
                details = log_path.read_text(encoding="utf-8", errors="replace")[-1_000:]
            except OSError:
                pass
            raise RuntimeError(
                f"The Windows updater helper exited immediately with code {exit_code}. "
                + (details or "See MultiV-update.log in your temporary folder.")
            )
    except Exception:
        script_path.unlink(missing_ok=True)
        installer.unlink(missing_ok=True)
        raise


def _schedule_linux_appimage_update(download: Path) -> None:
    appimage = os.environ.get("APPIMAGE")
    if not appimage:
        download.unlink(missing_ok=True)
        raise RuntimeError(
            "MultiV could not locate the running AppImage. Start MultiV from its .AppImage file to update it."
        )
    target = Path(appimage).expanduser().resolve()
    if not target.is_file() or not os.access(target.parent, os.W_OK):
        download.unlink(missing_ok=True)
        raise RuntimeError(
            "The AppImage is not in a writable folder. Move it to a folder your account can modify, then retry."
        )

    log_dir = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    log_dir = log_dir / "TXITPY"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "update.log"

    script_path = Path(tempfile.gettempdir()) / f"multiv-update-{uuid.uuid4().hex}.sh"
    script = "\n".join([
        "#!/bin/sh",
        "set -eu",
        f"LOG={shlex.quote(str(log_path))}",
        'exec >>"$LOG" 2>&1',
        f"PARENT_PID={os.getpid()}",
        f"DOWNLOAD={shlex.quote(str(download))}",
        f"TARGET={shlex.quote(str(target))}",
        'while kill -0 "$PARENT_PID" 2>/dev/null; do sleep 0.25; done',
        'chmod 755 "$DOWNLOAD"',
        'mv -f -- "$DOWNLOAD" "$TARGET"',
        '"$TARGET" >/dev/null 2>&1 &',
        'rm -f -- "$0"',
        "",
    ])
    script_path.write_text(script, encoding="utf-8")
    script_path.chmod(0o700)
    try:
        subprocess.Popen(
            ["/bin/sh", str(script_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception:
        script_path.unlink(missing_ok=True)
        download.unlink(missing_ok=True)
        raise


def install_update(info: UpdateInfo) -> None:
    """Download and verify an update, then schedule replacement after this process exits."""
    if not is_packaged():
        raise RuntimeError("Updates are available only in the packaged application.")
    key = platform_key()
    if key is None:
        raise RuntimeError("Automatic updates are not available for this platform.")

    if key == "windows-x86_64":
        destination = Path(tempfile.gettempdir()) / f"multiv-update-{uuid.uuid4().hex}.exe"
        _download_verified_update(info, destination)
        _schedule_windows_update(destination)
        return

    if key == "linux-x86_64":
        appimage = os.environ.get("APPIMAGE")
        if not appimage:
            raise RuntimeError("MultiV must be started from its AppImage file to install updates.")
        target = Path(appimage).expanduser().resolve()
        if not target.is_file() or not os.access(target.parent, os.W_OK):
            raise RuntimeError(
                "The AppImage is not in a writable folder. Move it to a folder your account can modify, then retry."
            )
        with tempfile.NamedTemporaryFile(
            prefix=".multiv-update-",
            suffix=".AppImage",
            dir=target.parent,
            delete=False,
        ) as temporary:
            destination = Path(temporary.name)
        _download_verified_update(info, destination)
        _schedule_linux_appimage_update(destination)
        return

    raise RuntimeError("Automatic updates are not available for this platform.")
