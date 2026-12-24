import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests


def fetch_page(url: str, params: dict, headers: dict, max_retries: int = 4) -> dict:
    for attempt in range(max_retries):
        resp = requests.get(url, params=params, headers=headers, timeout=20)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After")
            wait = int(retry_after) if retry_after and retry_after.isdigit() else 10 * (attempt + 1)
            time.sleep(wait)
            continue
        if resp.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        resp.raise_for_status()
    raise RuntimeError("Exceeded max retries for news API")


def main() -> None:
    base_url = os.getenv("NEWS_API_URL", "https://api.worldnewsapi.com/search-news").strip()
    api_key = os.getenv("NEWS_API_KEY", "").strip()
    lookback_hours = int(os.getenv("API_LOOKBACK_HOURS", "24"))
    max_pages = int(os.getenv("MAX_PAGES", "1"))
    page_size = int(os.getenv("API_PAGE_SIZE", "2"))

    headers = {"x-api-key": api_key} if api_key else {}
    since_iso = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime("%Y-%m-%d %H:%M:%S")

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = Path("data/raw/api_snapshots") / day
    out_dir.mkdir(parents=True, exist_ok=True)

    seen_keys = set()
    records = []
    manifest = {"date": day, "from": since_iso, "pages": []}

    for page in range(1, max_pages + 1):
        offset = (page - 1) * page_size
        payload = fetch_page(
            base_url,
            params={
                "source-country": "dk",
                "language": "da",
                "earliest-publish-date": since_iso,
                "offset": offset,
                "number": page_size,
            },
            headers=headers,
        )
        items = payload.get("news") or payload.get("articles") or payload.get("results") or []
        snap_path = out_dir / f"page_{page}.json"
        snap_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["pages"].append({"page": page, "count": len(items), "file": str(snap_path)})

        if not items:
            break
        for item in items:
            raw_key = item.get("id") if item.get("id") is not None else item.get("url")
            key = str(raw_key or "").strip()
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            item["_dedup_key"] = key
            item["_payload_hash"] = hashlib.sha256(
                json.dumps(item, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            records.append(item)

    (out_dir / "normalized_preview.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(records)} deduplicated articles to {out_dir}")


if __name__ == "__main__":
    main()
