# danish-news-vocab-pipeline

An automated ETL pipeline that aggregates daily Danish news from multiple RSS source (DR, TV 2, and Politiken), optionally extracts bodies, deduplicates articles, filters Danish stopwords, and publishes daily common words summaries for B2-C1 vocabulary building.

## Architecture

1. **Ingestion (`src/fetch_news.py`)**
   - Pulls RSS feeds across DR categories plus TV 2 Nyheder and Politiken (`source`, `feed`, `domain`, `title`, `summary`, `body`, `link`, `published`, `fetched_at`).
   - Deduplicates articles by `link` and writes daily snapshots to `data/raw/dr_news_YYYY-MM-DD.csv`.
   - Supports optional full-article extraction via `FETCH_BODY=1` and `MAX_BODY_ARTICLES`, with timeout/error fallback to RSS summaries.
2. **Transformation (`src/process_text.py` & `src/store_duckdb.py`)**
   - Handles missing fields with `fillna("")` to prevent `nan` tokens from entering rankings.
   - Filters noise with `stopwords_da.txt` and exports `data/processed/top_words_YYYY-MM-DD.csv`.
   - Persists historical snapshots idempotently into `data/vocab.duckdb` (`raw_articles` and `daily_word_counts`).
3. **Orchestration (`.github/workflows/daily_scrape.yml`)**
   - Runs daily via GitHub Actions (`schedule`) and supports manual runs (`workflow_dispatch`).
   - Renders a Markdown Job Summary (`$GITHUB_STEP_SUMMARY`) with a collapsible full vocabulary table.
   - Uses `permissions: contents: write` and `git pull --rebase --autostash origin main` to reduce push conflicts.

## Project Structure
```text
danish-news-vocab-pipeline/
├── .github/workflows/
│   └── daily_scrape.yml
├── data/
│   ├── raw/
│   ├── processed/
│   └── vocab.duckdb
├── src/
│   ├── fetch_news.py
│   ├── process_text.py
│   └── store_duckdb.py
├── README.md
├── requirements.txt
└── stopwords_da.txt
```



## Quickstart

```bash
pip install -r requirements.txt
python src/fetch_news.py
FETCH_BODY=1 MAX_BODY_ARTICLES=50 python src/fetch_news.py
python src/process_text.py
python src/store_duckdb.py
```

## Limitations & Roadmap

- Paywalled or JS-rendered pages may return empty `body` text; treat `body` as best-effort enrichment.
- [x] Persist historical snapshots in DuckDB (`data/vocab.duckdb`).
- [ ] Add lemmatization / POS tagging for Danish inflections.
- [ ] Extract common prepositional collocations and V2 inversion examples.
- [ ] Add automated data quality checks (non-empty output, schema checks, source coverage alerts).
