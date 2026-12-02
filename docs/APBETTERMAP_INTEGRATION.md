# APbetterMap integration

Status: implemented in `star_codex/map_panel.py` and the vendored APbetterMap
source. The packaged EXE passes a smoke test for map loading, scan pause, the
kibo filter, and progress loading. This file records the architecture for
future maintenance.

## Goal

One `BlueStarCodex.exe` with a **Live map** tab, no `.bat` required.

Non-commercial personal use only. APbetterMap code and assets remain attributed
to KaCarl19 / the original map-data sources. The upstream project has no
LICENSE file, so this fork must stay private and must not be redistributed
commercially.

## Source layout

- Vendor upstream source under `vendor/APbetterMap/` (remove its `.git`).
- Do **not** commit map tiles, generated cache, logs, or upstream user data.
- Map assets live in a user-writable folder next to the EXE:
  `maps/tiles/`, `maps/poi/`, `maps/native/`; cache in `maps/cache/`.
- Add an `ATTRIBUTION.md` and a non-commercial notice.

## Embedding

APbetterMap's `MapWindow` already builds its UI with Tkinter. It expects a
root window. Use a `MapHost(tk.Frame)` proxy that forwards:

- window methods (`title`, `geometry`, `minsize`, `wm_attributes`, `protocol`)
  to no-ops or to the BlueStarCodex root;
- `after`, `bind`, `state`, `tk` to the BlueStarCodex root;
- `destroy` to "stop map worker and hide the tab", not destroy the app.

Pass that frame as `root` to `MapWindow`. Do not rewrite the whole upstream UI
first. This keeps the map canvas, POI search, layers, routes, overlay, and LAN
features intact.

App shutdown must call `MapWindow.close()` before destroying the Tk root.

## Scan pause bridge

Shared per-user folder:

`%LOCALAPPDATA%\BlueStarCodex\`

Files:

- `scan_active.json` — written by BlueStarCodex on scan start:
  `{ "pid": 1234, "started_at": "..." }`
- `star_progress.json` — written after every scan/data change:
  `{ "updated_at": "...", "completed": [{"number":"10","name":"嘟嚕"}],
     "completed_names": ["嘟嚕"] }`

BlueStarCodex removes `scan_active.json` in a `finally` block and on app close.
APbetterMap's live worker checks the flag every loop; while present it skips
`Capture.grab`, tracker updates, and overlay position updates. On resume it
resets the capture/tracker and reacquires the game window. Ignore the flag if
the PID is gone or the timestamp is older than 30 minutes.

## Kibo filter

Add a persisted boolean `only_unfinished_kibo` to APbetterMap's user store.
Add a toggle in the **Layers** tab:

> 只顯示未滿星結奇波

When enabled, in `MapWindow.visible_pins` filter only `Point.category == "kibo"`
whose normalized name is in `star_progress.json.completed_names`. Never filter:

- `egg`
- `kibo-puzzle`
- chests / teleports / bosses / custom markers / any other category

Unknown names stay visible. Normalize by removing whitespace/punctuation and
case-folding; add a manual alias table if Traditional/Simplified names differ.
Reload the progress file when its mtime changes.

## Packaging

Use a one-folder PyInstaller build, not a single-file EXE:

- `BlueStarCodex.exe`
- `_internal/`
- `assets/` (pet icons)
- `maps/` (APbetterMap assets; optional download on first run)
- `data/` created beside the EXE

PyInstaller hidden imports: `cv2`, `mss`, `numpy`, `PIL`, `tkinter`, `bsm.*`.
Keep map assets outside the bundle so updates do not require rebuilding and
so upsteam non-redistribution terms are respected.

## Acceptance checks

1. App starts with one EXE, no `.bat`.
2. Live-map tab renders APbetterMap canvas.
3. Starting a star scan writes `scan_active.json`; map status shows paused and
   stops moving. Finishing/stopping scan removes it and map resumes.
4. Completing a pet, then enabling the kibo toggle, hides only matching `kibo`
   icons; eggs/puzzles/other icons remain.
5. `git status` contains no `data/`, map tiles, cache, logs, or secrets.
