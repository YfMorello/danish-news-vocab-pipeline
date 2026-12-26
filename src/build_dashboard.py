import glob
import json
import os
import re
from pathlib import Path

import duckdb
import pandas as pd


def extract_date(path: str) -> str:
    m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(path))
    return m.group(1) if m else os.path.basename(path)


def build_html() -> None:
    csv_files = sorted(glob.glob("data/processed/top_words_*.csv"))
    trend_dates = []
    trend_unique_counts = []
    trend_new_counts = []

    seen_words = set()
    latest_new_words = []
    latest_date = ""
    latest_top_words = []

    for fpath in csv_files:
        d = extract_date(fpath)
        df = pd.read_csv(fpath)
        if "word" not in df.columns:
            continue
        df["word"] = df["word"].astype(str).str.strip()
        df = df[df["word"] != ""]
        words_today = set(df["word"].tolist())
        new_today = sorted(words_today - seen_words)
        seen_words.update(words_today)

        trend_dates.append(d)
        trend_unique_counts.append(len(words_today))
        trend_new_counts.append(len(new_today))

        latest_date = d
        latest_new_words = new_today
        if "count" in df.columns:
            df["count"] = pd.to_numeric(df["count"], errors="coerce").fillna(0).astype(int)
            top_df = df.sort_values("count", ascending=False).head(30)
            latest_top_words = top_df[["word", "count"]].to_dict(orient="records")

    # 读取 DuckDB 中的搭配与 V2 倒装例句
    collocs = []
    inversions = []
    if os.path.exists("data/vocab.duckdb"):
        con = duckdb.connect("data/vocab.duckdb", read_only=True)
        try:
            tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
            if "daily_collocations" in tables:
                rows = con.execute("""
                    SELECT pattern, category, SUM(count) AS hits
                    FROM daily_collocations
                    GROUP BY pattern, category
                    ORDER BY hits DESC
                    LIMIT 20
                """).fetchall()
                collocs = [{"pattern": r[0], "category": r[1], "hits": int(r[2])} for r in rows]

            if "inversion_examples" in tables:
                rows = con.execute("""
                    SELECT trigger_type, source, TRIM(sentence) AS sentence, MAX(snapshot_date) AS last_seen
                    FROM inversion_examples
                    GROUP BY trigger_type, source, TRIM(sentence)
                    ORDER BY last_seen DESC
                    LIMIT 25
                """).fetchall()
                inversions = [
                    {"trigger": r[0], "source": r[1], "sentence": r[2], "date": str(r[3])}
                    for r in rows
                ]
        finally:
            con.close()

    payload = {
        "latest_date": latest_date,
        "trend_dates": trend_dates,
        "trend_unique": trend_unique_counts,
        "trend_new": trend_new_counts,
        "top_words": latest_top_words,
        "new_words": latest_new_words,
        "collocs": collocs,
        "inversions": inversions,
    }

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Danish News Vocab Dashboard</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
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
  </style>
</head>
<body>
  <h1>Danish News Vocab &amp; Syntax Dashboard</h1>
  <div class="meta">Latest snapshot: <strong id="latest-date"></strong> | New words today: <strong id="new-count"></strong></div>

  <div class="grid">
    <div class="card">
      <h3>每日唯一词数量 &amp; 首次新增词趋势</h3>
      <div id="trend-chart" style="height:320px;"></div>
    </div>
    <div class="card">
      <h3> Top 30 </h3>
      <div id="top-words-chart" style="height:320px;"></div>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h3> New Words </h3>
      <div id="new-words-tags" class="tags"></div>
    </div>
    <div class="card">
      <h3>Top Collocations </h3>
      <div class="scroll">
        <table>
          <thead><tr><th>Pattern</th><th>Category</th><th>Hits</th></tr></thead>
          <tbody id="colloc-body"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div class="card">
    <h3>V2 Inversion Examples（倒装例句）</h3>
    <div class="scroll">
      <table>
        <thead><tr><th>Date</th><th>Source</th><th>Trigger</th><th>Sentence</th></tr></thead>
        <tbody id="inv-body"></tbody>
      </table>
    </div>
  </div>

  <script>
    const DATA = {json.dumps(payload, ensure_ascii=False)};

    document.getElementById("latest-date").textContent = DATA.latest_date || "N/A";
    document.getElementById("new-count").textContent = DATA.new_words.length;

    Plotly.newPlot("trend-chart", [
      {{ x: DATA.trend_dates, y: DATA.trend_unique, name: "唯一词总数", type: "scatter", mode: "lines+markers" }},
      {{ x: DATA.trend_dates, y: DATA.trend_new, name: "首次出现新词", type: "bar", opacity: 0.6 }}
    ], {{ margin: {{ t: 20, r: 20, b: 40, l: 45 }}, legend: {{ orientation: "h", y: 1.15 }} }}, {{ responsive: true }});

    const topRev = [...DATA.top_words].reverse();
    Plotly.newPlot("top-words-chart", [
      {{ x: topRev.map(r => r.count), y: topRev.map(r => r.word), type: "bar", orientation: "h", marker: {{ color: "#0284c7" }} }}
    ], {{ margin: {{ t: 20, r: 20, b: 35, l: 100 }} }}, {{ responsive: true }});

    const tagsEl = document.getElementById("new-words-tags");
    if (DATA.new_words.length === 0) {{
      tagsEl.textContent = "今日暂无首次出现的新词。";
    }} else {{
      DATA.new_words.forEach(w => {{
        const span = document.createElement("span");
        span.className = "tag";
        span.textContent = w;
        tagsEl.appendChild(span);
      }});
    }}

    const collocBody = document.getElementById("colloc-body");
    DATA.collocs.forEach(r => {{
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${{r.pattern}}</td><td>${{r.category}}</td><td>${{r.hits}}</td>`;
      collocBody.appendChild(tr);
    }});

    const invBody = document.getElementById("inv-body");
    DATA.inversions.forEach(r => {{
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${{r.date}}</td><td>${{r.source}}</td><td>${{r.trigger}}</td><td>${{r.sentence}}</td>`;
      invBody.appendChild(tr);
    }});
  </script>
</body>
</html>
"""
    Path("docs").mkdir(exist_ok=True)
    Path("docs/index.html").write_text(html, encoding="utf-8")
    print(f"Generated docs/index.html (latest={latest_date}, new_words={len(latest_new_words)})")


if __name__ == "__main__":
    build_html()
