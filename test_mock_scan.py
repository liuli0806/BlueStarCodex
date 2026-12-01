import threading
from pathlib import Path
from PIL import Image

from star_codex.automation import MockSource, ScanEngine
from star_codex.store import CodexStore
from star_codex.config import SETTINGS_PATH
import json

root = Path(__file__).parent
out_dir = root / "_tmp" / "mock_data"
out_dir.mkdir(parents=True, exist_ok=True)
grid = Image.open(root / "samples" / "grid.png")
p1 = Image.open(root / "samples" / "pet1.png")
p10 = Image.open(root / "samples" / "pet10.png")
source = MockSource(grid, {(0, 0): p1, (1, 1): p10})
# Use an isolated store so this test never clears the user's real scan data.
store = CodexStore(out_dir / "codex.json", data_dir=out_dir)
store.clear()
settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8")) if SETTINGS_PATH.exists() else {}
settings.update({"state_timeout": 1.0, "max_pages": 1, "skip_locked": True, "auto_next_page": True})

events = []
def emit(kind, **payload):
    events.append((kind, payload))
    if kind == "log":
        print("LOG", payload.get("level"), payload.get("message"))
    elif kind in ("page_done", "page_start", "progress", "activity"):
        print(kind.upper(), {k: v for k, v in payload.items() if k != "records"})

engine = ScanEngine(source, store, settings, emit, threading.Event())
result = engine.scan_all()
print("RESULT", result)
print("STORE", [(p.number, p.name, p.remaining, p.claimed, len(p.tasks), p.portrait) for p in store.sorted_pets()])
