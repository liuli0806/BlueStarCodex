"""Wiki and map asset updater.

The application bundle contains a baseline wiki/map snapshot.  This module
checks a small JSON manifest first, then downloads an optional ZIP that only
contains ``assets/`` and ``maps/`` content.  User records in ``data/`` are
never part of an update bundle and are never touched here.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import APP_DIR, DATA_DIR

MANIFEST_URL = (
    "https://raw.githubusercontent.com/liuli0806/BlueStarCodex/main/data-manifest.json"
)
LOCAL_MANIFEST = DATA_DIR / "data_manifest.json"
USER_AGENT = "BlueStarCodex-DataUpdater"
MAX_BUNDLE_BYTES = 1_200_000_000


@dataclass
class DataManifest:
    version: str
    wiki_version: str
    map_version: str
    bundle_url: str
    sha256: str
    regions: dict[str, str]


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def current_manifest() -> DataManifest:
    raw = _read_json(LOCAL_MANIFEST) or _read_json(APP_DIR / "data-manifest.json")
    return DataManifest(
        version=str(raw.get("version") or "builtin"),
        wiki_version=str(raw.get("wiki_version") or "内置"),
        map_version=str(raw.get("map_version") or "内置"),
        bundle_url="",
        sha256="",
        regions=raw.get("regions") if isinstance(raw.get("regions"), dict) else {},
    )


def _parse(raw: dict) -> DataManifest:
    if raw.get("schema") != 1:
        raise RuntimeError("不支援的圖資 manifest 格式")
    regions = raw.get("regions")
    return DataManifest(
        version=str(raw.get("version") or ""),
        wiki_version=str(raw.get("wiki_version") or ""),
        map_version=str(raw.get("map_version") or ""),
        bundle_url=str(raw.get("bundle_url") or ""),
        sha256=str(raw.get("sha256") or "").lower(),
        regions={str(k): str(v) for k, v in regions.items()} if isinstance(regions, dict) else {},
    )


def fetch_manifest(timeout: float = 15.0) -> DataManifest:
    request = urllib.request.Request(MANIFEST_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = json.loads(response.read().decode("utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError("圖資 manifest 格式錯誤")
    manifest = _parse(raw)
    if not manifest.version:
        raise RuntimeError("圖資 manifest 缺少版本")
    return manifest


def is_newer(latest: DataManifest, current: DataManifest) -> bool:
    return bool(latest.version) and latest.version != current.version


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_bundle(
    manifest: DataManifest,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    if not manifest.bundle_url:
        raise RuntimeError("這個圖資版本沒有提供下載包")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    target = DATA_DIR / "data_update.zip"
    part = target.with_suffix(".zip.part")
    request = urllib.request.Request(
        manifest.bundle_url, headers={"User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        total = int(response.headers.get("Content-Length") or 0)
        if total > MAX_BUNDLE_BYTES:
            raise RuntimeError("圖資包過大，已中止")
        done = 0
        with part.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total or done)
    if manifest.sha256 and _sha256(part) != manifest.sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError("圖資包 SHA-256 驗證失敗")
    target.unlink(missing_ok=True)
    part.replace(target)
    return target


def apply_bundle(zip_path: Path, manifest: DataManifest) -> None:
    """Merge only assets/ and maps/ into the program directory."""
    staging = Path(tempfile.mkdtemp(prefix="blue-star-data-"))
    try:
        with zipfile.ZipFile(zip_path) as bundle:
            for info in bundle.infolist():
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    raise RuntimeError("圖資包含不安全路徑")
                if name.startswith(("data/", "logs/", "config.json")):
                    continue
                bundle.extract(info, staging)
        source_assets = staging / "assets"
        source_maps = staging / "maps"
        if not (source_assets / "pets.json").is_file():
            raise RuntimeError("圖資包缺少 assets/pets.json")
        if not source_maps.is_dir():
            raise RuntimeError("圖資包缺少 maps/")
        for source, target in ((source_assets, APP_DIR / "assets"), (source_maps, APP_DIR / "maps")):
            if target.exists():
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                shutil.copytree(source, target)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": 1,
            "version": manifest.version,
            "wiki_version": manifest.wiki_version,
            "map_version": manifest.map_version,
            "regions": manifest.regions,
        }
        LOCAL_MANIFEST.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        zip_path.unlink(missing_ok=True)
