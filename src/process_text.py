import glob
import re
from collections import Counter
from html import unescape
from pathlib import Path
import pandas as pd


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


def main():
    files = sorted(glob.glob("data/raw/dr_news_*.csv"))
    if not files:
        raise FileNotFoundError("No raw CSV found in data/raw/. Run src/fetch_news.py first.")

    latest_file = files[-1]
    df = pd.read_csv(latest_file)
    df = pd.read_csv(latest_file).fillna("")
    stopwords = load_stopwords()

    counter = Counter()
    for _, row in df.iterrows():
        tokens = tokenize_da(f"{row.get('title', '')} {row.get('summary', '')}")
        tokens = [t for t in tokens if t not in stopwords]
        counter.update(tokens)

    top_df = pd.DataFrame(counter.most_common(30), columns=["word", "count"])
    out_path = Path("data/processed") / f"top_words_{Path(latest_file).stem.replace('dr_news_', '')}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    top_df.to_csv(out_path, index=False, encoding="utf-8")

    print(f"Processed {latest_file} -> {out_path}")
    print(top_df.head(15).to_string(index=False))


if __name__ == "__main__":
    main()