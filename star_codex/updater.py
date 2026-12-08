"""Small GitHub-release updater.

The app intentionally downloads the release zip instead of replacing its own
running files.  Windows cannot overwrite a running EXE; the user gets the
official archive next to the app and can close/extract it when convenient.
Downloads are resumable so an interrupted 190MB update does not start over.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

REPO = "liuli0806/BlueStarCodex"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
UPDATE_DIR = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home())
    / "BlueStarCodex"
    / "updates"
)
USER_AGENT = "BlueStarCodex-Updater"


@dataclass
class Release:
    version: str
    title: str
    body: str
    asset_name: str
    asset_url: str
    asset_size: int
    asset_digest: str


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", (value or "").lstrip("vV"))
    return tuple(int(part) for part in parts[:3]) if parts else (0,)


def is_newer(latest: str, current: str) -> bool:
    return _version_tuple(latest) > _version_tuple(current)


def pick_asset(assets: list[dict]) -> dict | None:
    zips = [
        asset for asset in assets
        if isinstance(asset, dict)
        and str(asset.get("name", "")).lower().endswith(".zip")
        and "win64" in str(asset.get("name", "")).lower()
    ]
    if not zips:
        zips = [
            asset for asset in assets
            if isinstance(asset, dict)
            and str(asset.get("name", "")).lower().endswith(".zip")
        ]
    return zips[0] if zips else None


def fetch_latest(timeout: float = 12.0) -> Release:
    request = urllib.request.Request(
        API_LATEST,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    asset = pick_asset(payload.get("assets") or [])
    if asset is None:
        raise RuntimeError("最新 Release 沒有 Windows zip 附件")
    return Release(
        version=str(payload.get("tag_name") or "").lstrip("vV"),
        title=str(payload.get("name") or payload.get("tag_name") or ""),
        body=str(payload.get("body") or ""),
        asset_name=str(asset.get("name") or "BlueStarCodex-win64.zip"),
        asset_url=str(asset.get("browser_download_url") or ""),
        asset_size=int(asset.get("size") or 0),
        asset_digest=str(asset.get("digest") or ""),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_release(
    release: Release,
    progress: Callable[[int, int], None] | None = None,
    cancel=None,
) -> Path:
    """Download the release asset with HTTP Range resume and SHA-256 check."""
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    name = Path(release.asset_name).name or "BlueStarCodex-win64.zip"
    target = UPDATE_DIR / name
    if target.exists() and (not release.asset_size or target.stat().st_size == release.asset_size):
        # Already downloaded; do not transfer the 190MB archive again.
        return target
    part = target.with_suffix(target.suffix + ".part")
    existing = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": USER_AGENT}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    request = urllib.request.Request(release.asset_url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and target.exists():
            return target
        raise
    with response:
        status = getattr(response, "status", 200)
        if existing and status != 206:
            existing = 0
        total = release.asset_size
        if not total:
            length = response.headers.get("Content-Length")
            total = (existing + int(length)) if length else 0
        mode = "ab" if existing else "wb"
        done = existing
        last_report = 0.0
        with part.open(mode) as handle:
            while True:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("已取消下載")
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                now = time.time()
                if progress is not None and (now - last_report >= 0.25 or (total and done >= total)):
                    progress(done, total)
                    last_report = now
        if progress is not None:
            progress(done, total or done)
    if total and part.stat().st_size != total:
        raise RuntimeError(f"下載大小不符：{part.stat().st_size} / {total}")
    digest = release.asset_digest.lower()
    if digest.startswith("sha256:") and _sha256(part) != digest[7:]:
        part.unlink(missing_ok=True)
        raise RuntimeError("下載檔案 SHA-256 驗證失敗")
    if target.exists():
        target.unlink()
    os.replace(part, target)
    return target


def launch_installer(zip_path: Path, app_dir: Path, exe_path: Path, pid: int) -> Path:
    """Run a detached PowerShell helper that replaces the app after it exits.

    The helper lives outside the app folder, waits for this process, extracts
    the release zip, preserves ``data/``, and starts the new EXE.
    """
    script = UPDATE_DIR / "install_update.ps1"
    script.parent.mkdir(parents=True, exist_ok=True)
    q = lambda value: str(value).replace("'", "''")
    content = f"""$ErrorActionPreference = 'Stop'
$log = Join-Path '{q(UPDATE_DIR)}' 'update.log'
Set-Content -LiteralPath $log -Value ("Started " + (Get-Date).ToString('s')) -Encoding UTF8
try {{
    Wait-Process -Id {int(pid)} -Timeout 90 -ErrorAction SilentlyContinue
    $stage = Join-Path $env:TEMP 'BlueStarCodex_update_stage'
    if (Test-Path -LiteralPath $stage) {{ Remove-Item -LiteralPath $stage -Recurse -Force }}
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Expand-Archive -LiteralPath '{q(zip_path)}' -DestinationPath $stage -Force
    $root = Get-ChildItem -LiteralPath $stage -Directory | Select-Object -First 1
    if ($root) {{ $root = $root.FullName }} else {{ $root = $stage }}
    Get-ChildItem -LiteralPath $root -Force | Where-Object {{ $_.Name -ne 'data' }} | ForEach-Object {{
        Copy-Item -LiteralPath $_.FullName -Destination '{q(app_dir)}' -Recurse -Force
    }}
    Add-Content -LiteralPath $log -Value ("Updated " + (Get-Date).ToString('s'))
    Start-Process -FilePath '{q(exe_path)}' -WorkingDirectory '{q(app_dir)}'
}} catch {{
    Add-Content -LiteralPath $log -Value ("FAILED: " + $_.Exception.Message)
    Start-Process -FilePath '{q(exe_path)}' -WorkingDirectory '{q(app_dir)}'
}}
"""
    # Keep a debuggable copy, but execute via -EncodedCommand. Windows
    # PowerShell 5.1 reads a BOM-less UTF-8 script as ANSI, which previously
    # corrupted every Chinese path in the installer.
    script.write_text(content, encoding="utf-8-sig")
    encoded = base64.b64encode(content.encode("utf-16-le")).decode("ascii")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        cwd=str(UPDATE_DIR),
        creationflags=flags,
        close_fds=True,
    )
    return script
