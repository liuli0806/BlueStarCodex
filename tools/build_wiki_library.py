"""Build a local pet image/name/map library from prominia.wiki.

The site exposes a static pet list in its Next.js payload and one small gzipped
JSON document per pet.  We download those once, normalise names with OpenCC
(simplified -> traditional), and store only the fields this app needs.

Run from the app folder:
    python tools/build_wiki_library.py
"""

from __future__ import annotations

import gzip
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from opencc import OpenCC
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PETS_DIR = ASSETS / "pets"
ICONS_DIR = PETS_DIR / "icons"
CACHE = ROOT / "_tmp" / "wiki"
BASE = "https://promilia.wiki"
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124 Safari/537.36"
}
CC = OpenCC("s2t")


def ensure_dirs() -> None:
    for path in (ASSETS, PETS_DIR, ICONS_DIR, CACHE / "details", CACHE / "images"):
        path.mkdir(parents=True, exist_ok=True)


def fetch(url: str, retries: int = 4) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=45) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 - network retry
            last = exc
            time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"fetch failed: {url}: {last}")


def decode_next_payload(html: str) -> str:
    chunks = []
    pattern = re.compile(r'<script>self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', re.S)
    for match in pattern.finditer(html):
        try:
            chunks.append(json.loads('"' + match.group(1) + '"'))
        except Exception:
            continue
    return "".join(chunks)


def balanced_array(text: str, start: int) -> str:
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start: index + 1]
    raise ValueError("unbalanced array")


def get_items() -> list[dict]:
    html_path = CACHE / "pet.html"
    if html_path.exists():
        html = html_path.read_text(encoding="utf-8")
    else:
        html = fetch(BASE + "/pet").decode("utf-8", "replace")
        html_path.write_text(html, encoding="utf-8")
    decoded = decode_next_payload(html)
    marker = '"initialItems":['
    index = decoded.find(marker)
    if index < 0:
        raise RuntimeError("initialItems not found")
    start = decoded.index("[", index)
    return json.loads(balanced_array(decoded, start))


def download_image(item: dict) -> tuple[str, str, bool]:
    number = str(item.get("iconographyNumber", "")).strip()
    image = item.get("image") or {}
    url = str(image.get("url") or "")
    if not url:
        return number, "", False
    extension = Path(url.split("?", 1)[0]).suffix or ".webp"
    target = PETS_DIR / f"{safe(number)}{extension}"
    if target.exists() and target.stat().st_size > 100:
        return number, str(target.relative_to(ASSETS)).replace("\\", "/"), True
    try:
        data = fetch(urljoin(BASE, url))
        # Verify before writing so a bad CDN response never ends up in the UI.
        from io import BytesIO

        Image.open(BytesIO(data)).verify()
        target.write_bytes(data)
        return number, str(target.relative_to(ASSETS)).replace("\\", "/"), True
    except Exception as exc:  # noqa: BLE001
        print("IMAGE FAIL", number, url, exc)
        return number, "", False


def safe(number: str) -> str:
    return "".join(ch for ch in number if ch.isalnum() or ch in "_-") or "unknown"


def download_icon(number: str, detail: dict | None) -> tuple[str, str]:
    if not detail:
        return number, ""
    image = detail.get("image") or {}
    url = str(image.get("url") or "")
    if not url:
        return number, ""
    extension = Path(url.split("?", 1)[0]).suffix or ".png"
    target = ICONS_DIR / f"{safe(number)}{extension}"
    if target.exists() and target.stat().st_size > 100:
        return number, str(target.relative_to(ASSETS)).replace("\\", "/")
    try:
        data = fetch(urljoin(BASE, url))
        from io import BytesIO

        Image.open(BytesIO(data)).verify()
        target.write_bytes(data)
        return number, str(target.relative_to(ASSETS)).replace("\\", "/")
    except Exception as exc:  # noqa: BLE001
        print("ICON FAIL", number, url, exc)
        return number, ""


def download_detail(item: dict) -> tuple[dict | None, str]:
    pet_id = str(item.get("id", ""))
    target = CACHE / "details" / f"{pet_id}.json.gz"
    try:
        if not target.exists() or target.stat().st_size < 100:
            target.write_bytes(fetch(BASE + str(item.get("detailUrl"))))
        data = gzip.decompress(target.read_bytes())
        return json.loads(data), pet_id
    except Exception as exc:  # noqa: BLE001
        print("DETAIL FAIL", pet_id, exc)
        return None, pet_id


def locations_from_detail(detail: dict | None) -> tuple[list[dict], int, list[str], str]:
    if not detail:
        return [], 0, [], ""
    acquisition = detail.get("petAcquisition") or {}
    raw_locations = acquisition.get("locations") or []
    locations = []
    regions = []
    total = 0
    first_map_url = ""
    for item in raw_locations:
        if not isinstance(item, dict):
            continue
        count = int(item.get("count") or 0)
        map_name = str(item.get("mapName") or "")
        href = str(item.get("href") or "")
        map_url = urljoin(BASE, href) if href else ""
        if not first_map_url and map_url:
            first_map_url = map_url
        if map_name and map_name not in regions:
            regions.append(map_name)
        total += count
        examples = []
        for example in (item.get("examples") or [])[:3]:
            pos = example.get("position") if isinstance(example, dict) else None
            if isinstance(pos, dict):
                examples.append({
                    "x": pos.get("x"),
                    "y": pos.get("y"),
                    "z": pos.get("z"),
                })
        locations.append({
            "map_id": str(item.get("mapId") or ""),
            "map_name": map_name,
            "count": count,
            "map_url": map_url,
            "examples": examples,
        })
    coverage = acquisition.get("coverage") or {}
    return locations, total, regions, first_map_url


def main() -> None:
    ensure_dirs()
    items = get_items()
    print("items", len(items))
    images: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(download_image, item) for item in items]
        for future in as_completed(futures):
            number, path, ok = future.result()
            if ok:
                images[number] = path

    details: dict[str, dict | None] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(download_detail, item): item for item in items}
        for future in as_completed(futures):
            item = futures[future]
            detail, pet_id = future.result()
            details[str(item.get("iconographyNumber", ""))] = detail

    icons: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(download_icon, str(item.get("iconographyNumber", "")), details.get(str(item.get("iconographyNumber", "")))) for item in items]
        for future in as_completed(futures):
            number, path = future.result()
            if path:
                icons[number] = path

    pets: dict[str, dict] = {}
    missing_images = []
    missing_details = []
    for item in items:
        number = str(item.get("iconographyNumber", "")).strip()
        if not number:
            continue
        simplified = str(item.get("title", "")).strip()
        traditional = CC.convert(simplified)
        facets = item.get("facets") or {}
        locations, capture_count, regions, map_url = locations_from_detail(details.get(number))
        pet_id = str(item.get("id", ""))
        image = images.get(number, "")
        if not image:
            missing_images.append(number)
        if details.get(number) is None:
            missing_details.append(number)
        if not map_url:
            map_url = "https://promilia.wiki/pet/" + pet_id if pet_id else ""
        pets[number] = {
            "number": number,
            "name": traditional,
            "name_simplified": simplified,
            "id": pet_id,
            "image": image,
            "icon": icons.get(number, ""),
            "wiki_url": f"https://promilia.wiki/pet/{pet_id}" if pet_id else "",
            "map_url": map_url,
            "regions": regions,
            "locations": locations,
            "capture_count": capture_count,
            "element": CC.convert(str(item.get("subtitle") or "")),
            "role": CC.convert((facets.get("战斗定位") or [""])[0] if facets.get("战斗定位") else ""),
            "stage": CC.convert((facets.get("阶段") or [""])[0] if facets.get("阶段") else ""),
            "work": CC.convert("、".join(facets.get("家园工种") or [])),
        }

    payload = {
        "source": "https://promilia.wiki/pet",
        "source_note": "非官方資料站；遊戲文本、立繪與圖示版權歸《藍色星原：旅謠》所有。",
        "data_version": "国服公测 3217420",
        "fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "count": len(pets),
        "pets": {number: pets[number] for number in sorted(pets, key=lambda n: (int(re.match(r"\d+", n).group()) if re.match(r"\d+", n) else 9999, n))},
    }
    (ASSETS / "pets.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", len(pets), "pets")
    print("missing images", len(missing_images), missing_images[:20])
    print("missing details", len(missing_details), missing_details[:20])
    print("with capture map", sum(1 for p in pets.values() if p["locations"]))


if __name__ == "__main__":
    main()
