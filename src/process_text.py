import argparse
import csv
import glob
import os
import re
from collections import Counter
from html import unescape
from pathlib import Path
import duckdb


def load_stopwords(path: str = "stopwords_da.txt") -> set[str]:
    p = Path(path)
    if not p.exists():
        return set()
    return {
        line.strip().lower()
        for line in p.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def clean_html(text: str) -> str:
    text = unescape(str(text or ""))
    return re.sub(r"<[^>]+>", " ", text)


def tokenize_da(text: str) -> list[str]:
    text = clean_html(text).lower()
    return re.findall(r"[a-zæøå]{2,}", text)


def load_rows_from_duckdb(db_path: str, fetched_date: str | None) -> tuple[list[tuple[str, str]], str]:
    con = duckdb.connect(db_path, read_only=True)
    try:
        if fetched_date:
            rows = con.execute(
                """
                SELECT title, description
                FROM articles_api
                WHERE fetched_date = ?
                """,
                [fetched_date],
            ).fetchall()
            label = f"api_{fetched_date}"
        else:
            rows = con.execute("SELECT title, description FROM articles_api").fetchall()
            label = "api_all"
    finally:
        con.close()

    normalized = [(str(t or ""), str(d or "")) for t, d in rows]
    return normalized, label


def load_rows_from_csv(csv_path: str) -> list[tuple[str, str]]:
    with open(csv_path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [
            (str(row.get("title") or ""), str(row.get("summary") or ""))
            for row in reader
        ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Count Danish word frequencies from CSV or DuckDB")
    parser.add_argument(
        "--source",
        choices=["csv", "duckdb"],
        default="csv",
        help="Input source: legacy dr_news_*.csv or DuckDB articles_api",
    )
    parser.add_argument(
        "--db-path",
        default=os.getenv("DUCKDB_PATH", "data/vocab.duckdb"),
        help="DuckDB path when --source duckdb",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Optional fetched_date filter (YYYY-MM-DD) when --source duckdb",
    )
    args = parser.parse_args()

    if args.source == "duckdb":
        rows, label = load_rows_from_duckdb(args.db_path, args.date)
        source_desc = f"{args.db_path}:articles_api" + (f" (fetched_date={args.date})" if args.date else "")
        out_path = Path("data/processed") / f"top_words_{label}.csv"
    else:
        files = sorted(glob.glob("data/raw/dr_news_*.csv"))
        if not files:
            raise FileNotFoundError("No raw CSV found in data/raw/. Run src/fetch_news.py first.")
        latest_file = files[-1]
        rows = load_rows_from_csv(latest_file)
        source_desc = latest_file
        out_path = Path("data/processed") / f"top_words_{Path(latest_file).stem.replace('dr_news_', '')}.csv"

    stopwords = load_stopwords()
    counter = Counter()
    for title, summary in rows:
        tokens = tokenize_da(f"{title} {summary}")
        tokens = [t for t in tokens if t not in stopwords]
        counter.update(tokens)

    top_rows = counter.most_common(30)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["word", "count"])
        writer.writerows(top_rows)

    print(f"Processed {source_desc} ({len(rows)} rows) -> {out_path}")
    print(f"{'word':<20} count")
    for word, count in top_rows[:15]:
        print(f"{word:<20} {count}")


if __name__ == "__main__":
    main()
