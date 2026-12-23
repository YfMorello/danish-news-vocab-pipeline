import glob
import os
from datetime import datetime, timezone
import duckdb
import pandas as pd

DB_PATH = os.getenv("DUCKDB_PATH", "data/vocab.duckdb")


def init_db(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw_articles (
            link VARCHAR PRIMARY KEY,
            snapshot_date DATE,
            source VARCHAR,
            feed VARCHAR,
            domain VARCHAR,
            title VARCHAR,
            summary VARCHAR,
            body VARCHAR,
            published VARCHAR,
            fetched_at VARCHAR
        );
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS daily_word_counts (
            snapshot_date DATE,
            word VARCHAR,
            count BIGINT,
            source_file VARCHAR,
            updated_at TIMESTAMP,
            PRIMARY KEY (snapshot_date, word)
        );
    """)


def upsert_raw(con: duckdb.DuckDBPyConnection, csv_path: str, snapshot_date: str) -> None:
    df = pd.read_csv(csv_path).fillna("")
    for col in ["source", "feed", "domain", "title", "summary", "body", "published", "fetched_at"]:
        if col not in df.columns:
            df[col] = ""
    df["snapshot_date"] = snapshot_date
    df = df[
        [
            "link", "snapshot_date", "source", "feed", "domain",
            "title", "summary", "body", "published", "fetched_at",
        ]
    ].drop_duplicates(subset=["link"])

    con.register("raw_stage", df)
    con.execute("""
        INSERT INTO raw_articles
        SELECT * FROM raw_stage
        ON CONFLICT (link) DO NOTHING;
    """)
    con.unregister("raw_stage")


def upsert_vocab(con: duckdb.DuckDBPyConnection, csv_path: str, snapshot_date: str) -> None:
    df = pd.read_csv(csv_path).fillna("")
    if df.empty or "word" not in df.columns or "count" not in df.columns:
        return
    df["snapshot_date"] = snapshot_date
    df["count"] = pd.to_numeric(df["count"], errors="coerce").fillna(0).astype("int64")
    df["source_file"] = os.path.basename(csv_path)
    df["updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
    df = df[["snapshot_date", "word", "count", "source_file", "updated_at"]]

    con.register("vocab_stage", df)
    con.execute("""
        INSERT INTO daily_word_counts
        SELECT * FROM vocab_stage
        ON CONFLICT (snapshot_date, word) DO UPDATE SET
            count = EXCLUDED.count,
            source_file = EXCLUDED.source_file,
            updated_at = EXCLUDED.updated_at;
    """)
    con.unregister("vocab_stage")


def main() -> None:
    raw_files = sorted(glob.glob("data/raw/dr_news_*.csv"))
    proc_files = sorted(glob.glob("data/processed/top_words_*.csv"))
    if not raw_files or not proc_files:
        print("Missing raw or processed CSV files; skip DuckDB load.")
        return

    latest_raw = raw_files[-1]
    latest_proc = proc_files[-1]
    snapshot_date = latest_raw.split("_")[-1].replace(".csv", "")

    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = duckdb.connect(DB_PATH)
    try:
        init_db(con)
        upsert_raw(con, latest_raw, snapshot_date)
        upsert_vocab(con, latest_proc, snapshot_date)
        raw_total = con.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0]
        vocab_days = con.execute("SELECT COUNT(DISTINCT snapshot_date) FROM daily_word_counts").fetchone()[0]
        print(f"Loaded into {DB_PATH}: raw_articles={raw_total}, vocab_days={vocab_days}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
