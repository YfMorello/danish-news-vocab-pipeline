import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import duckdb

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS articles_api (
    article_id     VARCHAR PRIMARY KEY,
    source_name    VARCHAR,
    title          VARCHAR,
    url            VARCHAR,
    published_at   VARCHAR,
    description    VARCHAR,
    payload_hash   VARCHAR,
    fetched_date   VARCHAR,
    raw_json       VARCHAR
);
"""

UPSERT_SQL = """
INSERT INTO articles_api (
    article_id,
    source_name,
    title,
    url,
    published_at,
    description,
    payload_hash,
    fetched_date,
    raw_json
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (article_id) DO UPDATE SET
    source_name  = EXCLUDED.source_name,
    title        = EXCLUDED.title,
    url          = EXCLUDED.url,
    published_at = EXCLUDED.published_at,
    description  = EXCLUDED.description,
    payload_hash = EXCLUDED.payload_hash,
    fetched_date = EXCLUDED.fetched_date,
    raw_json     = EXCLUDED.raw_json
WHERE EXCLUDED.payload_hash <> articles_api.payload_hash;
"""


def extract_source_name(item: dict) -> str:
    source = item.get("source")
    if isinstance(source, dict):
        return str(source.get("name") or source.get("id") or "").strip()
    if isinstance(source, str):
        return source.strip()
    return ""


def normalize_row(item: dict, fetched_date: str) -> tuple | None:
    article_id = str(item.get("_dedup_key") or item.get("id") or item.get("url") or "").strip()
    if not article_id:
        return None

    url = str(item.get("url") or "").strip()
    title = str(item.get("title") or "").strip()
    published_at = str(item.get("publishedAt") or item.get("published_at") or item.get("publish_date") or "").strip()
    description = str(item.get("description") or item.get("summary") or item.get("text") or "").strip()
    payload_hash = str(item.get("_payload_hash") or "").strip()
    raw_json = json.dumps(item, ensure_ascii=False, sort_keys=True)

    return (
        article_id,
        extract_source_name(item),
        title,
        url,
        published_at,
        description,
        payload_hash,
        fetched_date,
        raw_json,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load API snapshot into DuckDB articles_api")
    parser.add_argument(
        "--date",
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Snapshot date (YYYY-MM-DD, UTC)",
    )
    parser.add_argument(
        "--db-path",
        default=os.getenv("DUCKDB_PATH", "data/vocab.duckdb"),
        help="Path to DuckDB database",
    )
    parser.add_argument(
        "--snapshots-root",
        default=os.getenv("API_SNAPSHOTS_ROOT", "data/raw/api_snapshots"),
        help="Root directory of API snapshots",
    )
    args = parser.parse_args()

    preview_path = Path(args.snapshots_root) / args.date / "normalized_preview.json"
    if not preview_path.exists():
        raise FileNotFoundError(f"Snapshot preview not found: {preview_path}")

    items = json.loads(preview_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError(f"Expected JSON list in {preview_path}")

    rows = [row for item in items if (row := normalize_row(item, args.date)) is not None]

    Path(args.db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(args.db_path)
    try:
        con.execute("BEGIN TRANSACTION;")
        con.execute(CREATE_TABLE_SQL)
        if rows:
            con.executemany(UPSERT_SQL, rows)
        con.execute("COMMIT;")
        total = con.execute("SELECT COUNT(*) FROM articles_api").fetchone()[0]
    except Exception:
        con.execute("ROLLBACK;")
        raise
    finally:
        con.close()

    print(f"Processed {len(rows)} rows from {preview_path}; articles_api total={total}")


if __name__ == "__main__":
    main()
