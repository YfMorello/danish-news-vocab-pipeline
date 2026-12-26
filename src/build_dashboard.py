from __future__ import annotations

import json
import re
from pathlib import Path
import duckdb

DB_PATH = Path("data/vocab.duckdb")
OUT_PATH = Path("docs/index.html")


def table_names(con: duckdb.DuckDBPyConnection) -> list[str]:
    return [r[0] for r in con.execute("SHOW TABLES").fetchall()]


def columns_of(con: duckdb.DuckDBPyConnection, table: str) -> list[str]:
    return [r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()]


def pick_col(cols: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def tokenize_da(text: str) -> list[str]:
    return re.findall(r"[a-zæøåA-ZÆØÅ]{3,}", (text or "").lower())


def load_payload(con: duckdb.DuckDBPyConnection) -> dict:
    tables = table_names(con)

    # 1. Preferred word/snapshot table
    word_table = next(
        (t for t in tables if t != "raw_articles" and any(k in t.lower() for k in ("word", "vocab", "token", "freq", "snapshot"))),
        None,
    )

    daily_counts: dict[str, dict[str, int]] = {}
    dates_order: list[str] = []

    if word_table:
        wcols = columns_of(con, word_table)
        dcol = pick_col(wcols, ("snapshot_date", "date", "day", "published_date", "created_at"))
        word_col = pick_col(wcols, ("word", "lemma", "token", "term"))
        cnt_col = pick_col(wcols, ("count", "freq", "frequency", "hits", "n"))

        if dcol and word_col:
            cnt_expr = f'SUM(CAST("{cnt_col}" AS BIGINT))' if cnt_col else "COUNT(*)"
            sql = f'''
                SELECT SUBSTR(CAST("{dcol}" AS VARCHAR), 1, 10) AS d,
                       LOWER(CAST("{word_col}" AS VARCHAR)) AS w,
                       {cnt_expr} AS c
                FROM "{word_table}"
                WHERE "{dcol}" IS NOT NULL AND "{word_col}" IS NOT NULL
                GROUP BY 1, 2
                ORDER BY 1 ASC, c DESC
            '''
            for d, w, c in con.execute(sql).fetchall():
                if not d or not w:
                    continue
                daily_counts.setdefault(d, {})
                daily_counts[d][w] = daily_counts[d].get(w, 0) + int(c or 0)
            dates_order = sorted(daily_counts.keys())

    # 2. Fallback to raw_articles multi-day history if word table has < 2 days
    if len(dates_order) < 2 and "raw_articles" in tables:
        rcols = columns_of(con, "raw_articles")
        dcol = pick_col(rcols, ("snapshot_date", "date", "published"))
        if dcol:
            rows = con.execute(
                f'''
                SELECT SUBSTR(CAST("{dcol}" AS VARCHAR), 1, 10) AS d,
                       COALESCE(title, '') || ' ' || COALESCE(summary, '') AS txt
                FROM raw_articles
                WHERE "{dcol}" IS NOT NULL
                ORDER BY 1 ASC
                '''
            ).fetchall()
            raw_daily: dict[str, dict[str, int]] = {}
            for d, txt in rows:
                if not d:
                    continue
                bucket = raw_daily.setdefault(d, {})
                for tok in tokenize_da(txt):
                    bucket[tok] = bucket.get(tok, 0) + 1
            if len(raw_daily) >= len(dates_order):
                daily_counts = raw_daily
                dates_order = sorted(daily_counts.keys())

    seen_words: set[str] = set()
    trend_dates: list[str] = []
    trend_unique: list[int] = []
    trend_new: list[int] = []
    new_words_by_date: dict[str, list[str]] = {}

    for d in dates_order:
        words_today = set(daily_counts[d].keys())
        fresh = sorted(words_today - seen_words)
        seen_words |= words_today
        trend_dates.append(d)
        trend_unique.append(len(words_today))
        trend_new.append(len(fresh))
        new_words_by_date[d] = fresh

    latest_date = dates_order[-1] if dates_order else ""
    latest_map = daily_counts.get(latest_date, {})
    top_words = [
        {"word": w, "count": c}
        for w, c in sorted(latest_map.items(), key=lambda kv: (-kv[1], kv[0]))[:30]
    ]
    new_words = new_words_by_date.get(latest_date, [])[:80]

    # 3. Collocations
    collocs: list[dict] = []
    colloc_table = next((t for t in tables if "colloc" in t.lower() or "phrase" in t.lower()), None)
    if colloc_table:
        ccols = columns_of(con, colloc_table)
        pcol = pick_col(ccols, ("pattern", "phrase", "collocation", "expression"))
        catcol = pick_col(ccols, ("category", "type", "pos"))
        hcol = pick_col(ccols, ("hits", "count", "freq"))
        if pcol:
            order_expr = f'ORDER BY CAST("{hcol}" AS BIGINT) DESC' if hcol else ""
            select_cat = f'CAST("{catcol}" AS VARCHAR)' if catcol else "'phrase'"
            select_hits = f'CAST("{hcol}" AS BIGINT)' if hcol else "1"
            rows = con.execute(
                f'SELECT CAST("{pcol}" AS VARCHAR), {select_cat}, {select_hits} FROM "{colloc_table}" {order_expr} LIMIT 50'
            ).fetchall()
            collocs = [{"pattern": r[0], "category": r[1], "hits": int(r[2] or 0)} for r in rows]

    # 4. V2 inversions
    inversions: list[dict] = []
    inv_table = next((t for t in tables if "inv" in t.lower() or "syntax" in t.lower() or "v2" in t.lower()), None)
    if inv_table:
        icols = columns_of(con, inv_table)
        dcol = pick_col(icols, ("date", "snapshot_date", "published_date", "created_at"))
        scol = pick_col(icols, ("source", "feed", "outlet"))
        tcol = pick_col(icols, ("trigger", "pattern", "type"))
        xcol = pick_col(icols, ("sentence", "text", "example"))
        if xcol:
            d_expr = f'SUBSTR(CAST("{dcol}" AS VARCHAR), 1, 10)' if dcol else "''"
            s_expr = f'CAST("{scol}" AS VARCHAR)' if scol else "''"
            t_expr = f'CAST("{tcol}" AS VARCHAR)' if tcol else "''"
            order_expr = f'ORDER BY {d_expr} DESC' if dcol else ""
            rows = con.execute(
                f'SELECT {d_expr}, {s_expr}, {t_expr}, CAST("{xcol}" AS VARCHAR) FROM "{inv_table}" {order_expr} LIMIT 50'
            ).fetchall()
            inversions = [
                {"date": r[0] or "", "source": r[1] or "", "trigger": r[2] or "", "sentence": r[3] or ""}
                for r in rows
            ]

    return {
        "latest_date": latest_date,
        "trend_dates": trend_dates,
        "trend_unique": trend_unique,
        "trend_new": trend_new,
        "top_words": top_words,
        "new_words": new_words,
        "collocs": collocs,
        "inversions": inversions,
    }
   # 4. V2 inversions
    inversions: list[dict] = []
    inv_table = next((t for t in tables if "inv" in t.lower() or "syntax" in t.lower() or "v2" in t.lower()), None)
    if inv_table:
        icols = columns_of(con, inv_table)
        dcol = pick_col(icols, ("date", "snapshot_date", "published_date", "created_at"))
        scol = pick_col(icols, ("source", "feed", "outlet"))
        tcol = pick_col(icols, ("trigger", "pattern", "type"))
        xcol = pick_col(icols, ("sentence", "text", "example"))
        if xcol:
            s_expr = f'CAST("{scol}" AS VARCHAR)' if scol else "''"
            t_expr = f'CAST("{tcol}" AS VARCHAR)' if tcol else "''"
            sentence_expr = f'CAST("{xcol}" AS VARCHAR)'

            if dcol:
                d_expr = f'SUBSTR(CAST("{dcol}" AS VARCHAR), 1, 10)'
                sql = f'''
                    SELECT date, source, trigger, sentence
                    FROM (
                        SELECT
                            {d_expr} AS date,
                            {s_expr} AS source,
                            {t_expr} AS trigger,
                            {sentence_expr} AS sentence,
                            ROW_NUMBER() OVER (
                                PARTITION BY LOWER(TRIM({sentence_expr}))
                                ORDER BY {d_expr} DESC, source ASC
                            ) AS rn
                        FROM "{inv_table}"
                        WHERE "{xcol}" IS NOT NULL
                          AND LENGTH(TRIM({sentence_expr})) >= 25
                    ) sub
                    WHERE rn = 1
                    ORDER BY date DESC, source ASC
                    LIMIT 50
                '''
            else:
                sql = f'''
                    SELECT '' AS date, source, trigger, sentence
                    FROM (
                        SELECT
                            {s_expr} AS source,
                            {t_expr} AS trigger,
                            {sentence_expr} AS sentence,
                            ROW_NUMBER() OVER (
                                PARTITION BY LOWER(TRIM({sentence_expr}))
                                ORDER BY source ASC
                            ) AS rn
                        FROM "{inv_table}"
                        WHERE "{xcol}" IS NOT NULL
                          AND LENGTH(TRIM({sentence_expr})) >= 25
                    ) sub
                    WHERE rn = 1
                    ORDER BY source ASC
                    LIMIT 50
                '''

            rows = con.execute(sql).fetchall()
            inversions = [
                {
                    "date": r[0] or "",
                    "source": r[1] or "",
                    "trigger": (r[2] or "")[:36],
                    "sentence": (r[3] or "").strip(),
                }
                for r in rows
            ]

def build_html(data: dict) -> str:
    payload_json = json.dumps(data, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" href="data:," />
  <title>Danish News Vocab Dashboard</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }}
    h1 {{ margin-bottom: 4px; }}
    .meta {{ color: #64748b; margin-bottom: 24px; font-size: 14px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 20px; margin-bottom: 24px; }}
    .card {{ background: #fff; border-radius: 12px; padding: 18px; box-shadow: 0 1px 4px rgba(15,23,42,0.08); }}
    .tags {{ display: flex; flex-wrap: wrap; gap: 8px; max-height: 260px; overflow-y: auto; }}
    .tag {{ background: #e0f2fe; color: #0369a1; padding: 4px 10px; border-radius: 999px; font-size: 13px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }}
    th {{ background: #f1f5f9; position: sticky; top: 0; }}
    .scroll {{ max-height: 360px; overflow-y: auto; }}
    .bar-row {{ display: flex; align-items: center; gap: 8px; margin: 6px 0; font-size: 12px; }}
    .bar-label {{ width: 130px; flex: 0 0 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .bar-track {{ flex: 1; background: #e2e8f0; border-radius: 4px; height: 14px; overflow: hidden; }}
    .bar-fill {{ background: #0284c7; height: 100%; border-radius: 4px; }}
    .bar-val {{ width: 32px; text-align: right; color: #334155; }}
  </style>
</head>
<body>
  <h1>Danish News Vocab &amp; Syntax Dashboard</h1>
  <div class="meta">Latest snapshot: <strong id="latest-date"></strong> | New words today: <strong id="new-count"></strong></div>

  <div class="grid">
    <div class="card">
      <h3>Daily Unique Words &amp; First-Seen New Words</h3>
      <div id="trend-chart" style="min-height:260px;"></div>
    </div>
    <div class="card">
      <h3>Top 30</h3>
      <div id="top-words-chart" style="min-height:260px;"></div>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h3>New Words</h3>
      <div id="new-words-tags" class="tags"></div>
    </div>
    <div class="card">
      <h3>Top Collocations</h3>
      <div class="scroll">
        <table>
          <thead><tr><th>Pattern</th><th>Category</th><th>Hits</th></tr></thead>
          <tbody id="colloc-body"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div class="card">
    <h3>V2 Inversion Examples</h3>
    <div class="scroll">
      <table>
        <thead><tr><th>Date</th><th>Source</th><th>Trigger</th><th>Sentence</th></tr></thead>
        <tbody id="inv-body"></tbody>
      </table>
    </div>
  </div>

  <script>
    const DATA = {payload_json};

    let rendered = false;
    function renderBars(containerId, items) {{
      const el = document.getElementById(containerId);
      const maxVal = Math.max(...items.map(r => r.count), 1);
      el.innerHTML = items.map(r => {{
        const pct = Math.max(4, Math.round((r.count / maxVal) * 100));
        return `<div class="bar-row">
          <div class="bar-label" title="${{r.word}}">${{r.word}}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${{pct}}%"></div></div>
          <div class="bar-val">${{r.count}}</div>
        </div>`;
      }}).join("");
    }}

    function renderAll() {{
      if (rendered) return;
      rendered = true;

      document.getElementById("latest-date").textContent = DATA.latest_date || "N/A";
      document.getElementById("new-count").textContent = DATA.new_words.length;

      if (window.Plotly && DATA.trend_dates.length) {{
        Plotly.newPlot("trend-chart", [
          {{ x: DATA.trend_dates, y: DATA.trend_unique, name: "Unique words", type: "scatter", mode: "lines+markers" }},
          {{ x: DATA.trend_dates, y: DATA.trend_new, name: "New words", type: "bar", opacity: 0.6 }}
        ], {{ height: 300, xaxis: {{ type: "category" }}, margin: {{ t: 20, r: 20, b: 40, l: 45 }}, legend: {{ orientation: "h", y: 1.15 }} }}, {{ responsive: true }});

        const topRev = [...DATA.top_words].reverse();
        Plotly.newPlot("top-words-chart", [
          {{ x: topRev.map(r => r.count), y: topRev.map(r => r.word), type: "bar", orientation: "h", marker: {{ color: "#0284c7" }} }}
        ], {{ height: 320, margin: {{ t: 20, r: 20, b: 35, l: 130 }} }}, {{ responsive: true }});
      }} else {{
        renderBars("top-words-chart", DATA.top_words);
        document.getElementById("trend-chart").innerHTML =
          `<p style="font-size:13px;color:#475569;">Snapshot dates: ${{DATA.trend_dates.join(", ") || "N/A"}} | Unique: ${{DATA.trend_unique.join("/") || "0"}} | New: ${{DATA.trend_new.join("/") || "0"}}</p>`;
      }}

      const tagsEl = document.getElementById("new-words-tags");
      tagsEl.innerHTML = DATA.new_words.length
        ? DATA.new_words.map(w => `<span class="tag">${{w}}</span>`).join("")
        : "No new words today.";

      document.getElementById("colloc-body").innerHTML = DATA.collocs
        .map(r => `<tr><td>${{r.pattern}}</td><td>${{r.category}}</td><td>${{r.hits}}</td></tr>`).join("");

      document.getElementById("inv-body").innerHTML = DATA.inversions
        .map(r => `<tr><td>${{r.date}}</td><td>${{r.source}}</td><td>${{r.trigger}}</td><td>${{r.sentence}}</td></tr>`).join("");
    }}

    window.addEventListener("DOMContentLoaded", () => {{
      renderAll();
      setTimeout(() => {{
        if (window.Plotly) {{
          rendered = false;
          renderAll();
        }}
      }}, 1500);
    }});
  </script>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js" onload="rendered = false; renderAll();"></script>
</body>
</html>
"""


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        data = load_payload(con)
    finally:
        con.close()
    OUT_PATH.write_text(build_html(data), encoding="utf-8")
    print(f"Wrote {OUT_PATH} | dates={data['trend_dates']} | top_words={len(data['top_words'])}")


if __name__ == "__main__":
    main()
