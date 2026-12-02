# Building the Windows EXE

The release is a **one-folder** build. Users double-click `BlueStarCodex.exe`; no Python or `.bat` is required.

## 1. Runtime dependencies

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
```

The upstream APbetterMap source needs `opencv-python`, `mss`, `numpy`,
`Pillow`; BlueStarCodex also uses OpenCC to match Traditional pet names to
APbetterMap's Simplified names.

## 2. APbetterMap source and maps

Vendor the upstream source at `vendor/APbetterMap` and download the matching
`APbetterMap-assets-*.zip` from:

https://github.com/KaCarl19/APbetterMap/releases

Extract so the layout is:

```text
vendor/APbetterMap/app.py
vendor/APbetterMap/bsm/
vendor/APbetterMap/maps/tiles/
vendor/APbetterMap/maps/poi/
vendor/APbetterMap/maps/native/
```

The maps are intentionally ignored by Git. Stage only source for PyInstaller:

```powershell
New-Item -ItemType Directory -Force _build\vendor_src\APbetterMap | Out-Null
Copy-Item vendor\APbetterMap\app.py _build\vendor_src\APbetterMap -Force
Copy-Item vendor\APbetterMap\bsm _build\vendor_src\APbetterMap -Recurse -Force
Copy-Item vendor\APbetterMap\assets _build\vendor_src\APbetterMap -Recurse -Force
```

## 3. Build

```powershell
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean `
  --distpath _build\dist --workpath _build\work BlueStarCodex.spec
```

PyInstaller dynamically loads APbetterMap from `_internal/vendor`, so the
spec includes `bsm` submodules and the OpenCV/mss/OpenCC hidden imports.

## 4. Stage data next to the EXE

```powershell
$dist = "_build\dist\BlueStarCodex"
Copy-Item assets $dist -Recurse -Force
Copy-Item ocr_json.ps1 $dist -Force
Copy-Item ATTRIBUTION.md,README.md $dist -Force
New-Item -ItemType Directory -Force "$dist\maps" | Out-Null
Copy-Item vendor\APbetterMap\maps\tiles "$dist\maps" -Recurse -Force
Copy-Item vendor\APbetterMap\maps\poi "$dist\maps" -Recurse -Force
Copy-Item vendor\APbetterMap\maps\native "$dist\maps" -Recurse -Force
New-Item -ItemType Directory -Force "$dist\data" | Out-Null
```

`bsm.mapdata.ROOT` is the EXE directory when frozen, so `maps/`, `data/`, and
`config.json` live beside the EXE and stay writable.

## 5. Smoke test

```powershell
BlueStarCodex.exe --smoke-map
```

Then read `data/smoke_map.json`:

```json
{
  "map_loaded": true,
  "pause_ok": true,
  "kibo_filter_ok": true,
  "progress_loaded": true,
  "error": null
}
```

## 6. Package

```powershell
tar.exe -a -c -f _build\BlueStarCodex-v1.0.0-win64.zip -C _build\dist BlueStarCodex
```

The ZIP is one top-level folder. Do not include generated `maps/cache`,
`data/user.json`, `config.json`, or `logs/` in the release.

## Notes

- The EXE is unsigned. SmartScreen may show an unknown publisher warning.
- Do not redistribute the APbetterMap map assets commercially; see
  `ATTRIBUTION.md` and the upstream README.
- The first map load generates a cache in `maps/cache` (can take several
  seconds and hundreds of MB).
