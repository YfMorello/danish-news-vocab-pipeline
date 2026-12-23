import feedparser
import pandas as pd
from datetime import datetime
from pathlib import Path

RSS_FEEDS = {
    "DR_Nyheder": "https://www.dr.dk/nyheder/service/feeds/allenyheder",
    "DR_Indland": "https://www.dr.dk/nyheder/service/feeds/indland",
    "DR_Udland": "https://www.dr.dk/nyheder/service/feeds/udland",
    "DR_Penge": "https://www.dr.dk/nyheder/service/feeds/penge",
    "DR_Politik": "https://www.dr.dk/nyheder/service/feeds/politik",
    "DR_Viden": "https://www.dr.dk/nyheder/service/feeds/viden",
    "DR_Kultur": "https://www.dr.dk/nyheder/service/feeds/kultur",
}


def fetch_feeds():
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")

    for source, url in RSS_FEEDS.items():
        feed = feedparser.parse(url)
        print(f"Fetched {len(feed.entries)} entries from {source}")
        for entry in feed.entries:
            rows.append({
                "date": today,
                "source": source,
                "title": entry.get("title", ""),
                "summary": entry.get("summary", ""),
                "link": entry.get("link", ""),
                "published": entry.get("published", ""),
            })

    df = pd.DataFrame(rows).drop_duplicates(subset=["link"])
    output_path = Path(f"data/raw/dr_news_{today}.csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding="utf-8")
    print(f"Saved {len(df)} unique articles to {output_path}")


if __name__ == "__main__":
    fetch_feeds()
