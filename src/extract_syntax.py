import glob
import hashlib
import os
import re
from datetime import datetime, timezone
import duckdb
import pandas as pd

DB_PATH = os.getenv("DUCKDB_PATH", "data/vocab.duckdb")
MAX_INV_PER_RUN = int(os.getenv("MAX_INVERSION_EXAMPLES", "30"))

COLLOCATIONS: dict[str, list[str]] = {
    "verb_prep": [
        "fokusere på",
        "deltage i",
        "tage del i",
        "advare mod",
        "advare om",
        "pege på",
        "handle om",
        "bidrage til",
        "reagere på",
        "arbejde med",
        "kræve af",
        "følge op på",
        "lægge op til",
        "gå ud over",
        "holde fast i",
        "støtte op om",
        "sætte fokus på",
        "tage stilling til",
        "ramme hårdt",
        "skære ned på",
    ],
    "adj_prep": [
        "bekymret for",
        "opmærksom på",
        "klar over",
        "afhængig af",
        "kritisk over for",
        "skeptisk over for",
        "ansvarlig for",
        "præget af",
        "bundet op på",
        "relevant for",
    ],
    "fixed_prep_phrase": [
        "i forhold til",
        "på trods af",
        "som følge af",
        "på vegne af",
        "med hensyn til",
        "i forbindelse med",
        "på baggrund af",
        "i løbet af",
        "til trods for",
        "under pres",
        "på sigt",
        "i praksis",
    ],
}

TIME_ADVERB_TRIGGERS = [
    "i dag",
    "i går",
    "i forgårs",
    "i morges",
    "i aftes",
    "i år",
    "sidste år",
    "næste år",
    "foreløbig",
    "samtidig",
    "desuden",
    "derfor",
    "dermed",
    "alligevel",
    "ifølge",
]

PREP_TRIGGERS = [
    "på trods af",
    "som følge af",
    "i forhold til",
    "på baggrund af",
    "i løbet af",
    "efter",
    "inden",
    "under",
    "bag",
]

CLAUSE_STARTERS = ("da ", "når ", "selvom ", "fordi ", "hvis ", "mens ", "eftersom ")
V2_VERBS = {
    "er", "var", "har", "havde", "blev", "bliver", "skal", "skulle",
    "kan", "kunne", "vil", "ville", "må", "måtte", "bør", "burde",
    "sagde", "oplyser", "vurderer", "viser", "peger", "mener", "kommer",
}
SUBJECT_CANDIDATES = {
    "det", "der", "man", "vi", "de", "han", "hun", "den",
    "regeringen", "politiet", "myndighederne", "landene", "virksomhederne",
    "eksperter", "forskere", "partierne", "myndighed",
}


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def split_sentences(text: str) -> list[str]:
    cleaned = normalize_space(text)
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [p for p in parts if 45 <= len(p) <= 280]


def init_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS daily_collocations (
            snapshot_date DATE,
            pattern VARCHAR,
            category VARCHAR,
            count BIGINT,
            sample_source VARCHAR,
            sample_sentence VARCHAR,
            updated_at TIMESTAMP,
            PRIMARY KEY (snapshot_date, pattern, category)
        );
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS inversion_examples (
            example_hash VARCHAR PRIMARY KEY,
            snapshot_date DATE,
            trigger_type VARCHAR,
            trigger VARCHAR,
            sentence VARCHAR,
            source VARCHAR,
            link VARCHAR,
            updated_at TIMESTAMP
        );
    """)


def detect_inversion(sentence: str) -> tuple[str, str] | None:
    low = sentence.lower().strip()

    # 1. Subordinate clause fronted before comma -> main clause V2 inversion
    if "," in low:
        left, right = low.split(",", 1)
        if left.startswith(CLAUSE_STARTERS):
            tokens = re.findall(r"[a-zæøå0-9-]+", right)
            if len(tokens) >= 2 and tokens[0] in V2_VERBS and tokens[1] in SUBJECT_CANDIDATES:
                return ("clause_fronting", left.strip()[:40])

    # 2. Adverbial / prepositional phrase fronted -> verb + subject
    for trig in TIME_ADVERB_TRIGGERS:
        if low.startswith(trig + " "):
            rest = low[len(trig) + 1 :]
            tokens = re.findall(r"[a-zæøå0-9-]+", rest)
            if len(tokens) >= 2 and tokens[0] in V2_VERBS and tokens[1] in SUBJECT_CANDIDATES:
                return ("adverb_fronting", trig)

    for trig in PREP_TRIGGERS:
        if low.startswith(trig + " "):
            tokens = re.findall(r"[a-zæøå0-9-]+", low)
            # Light check: verb-like token appears early after prepositional phrase
            window = tokens[len(trig.split()) : len(trig.split()) + 6]
            if any(t in V2_VERBS for t in window) and any(t in SUBJECT_CANDIDATES for t in window):
                return ("prep_fronting", trig)

    return None


def main() -> None:
    raw_files = sorted(glob.glob("data/raw/dr_news_*.csv"))
    if not raw_files:
        print("No raw CSV found; skip syntax extraction.")
        return

    latest_raw = raw_files[-1]
    snapshot_date = latest_raw.split("_")[-1].replace(".csv", "")
    df = pd.read_csv(latest_raw).fillna("")

    colloc_stats: dict[tuple[str, str], dict] = {}
    inv_rows: list[dict] = []
    seen_hashes: set[str] = set()
    now_ts = datetime.now(timezone.utc).replace(tzinfo=None)

    for _, row in df.iterrows():
        source = str(row.get("source", "")).strip()
        link = str(row.get("link", "")).strip()
        body = str(row.get("body", "")).strip()
        summary = str(row.get("summary", "")).strip()
        title = str(row.get("title", "")).strip()
        text = body or summary or title
        if not text:
            continue

        sentences = split_sentences(text)
        for sent in sentences:
            sent_low = sent.lower()

            # Collocations (word-boundary-aware substring check)
            for category, patterns in COLLOCATIONS.items():
                for pat in patterns:
                    pattern_re = r"(?<!\w)" + re.escape(pat) + r"(?!\w)"
                    hits = len(re.findall(pattern_re, sent_low))
                    if hits > 0:
                        key = (pat, category)
                        if key not in colloc_stats:
                            colloc_stats[key] = {
                                "count": 0,
                                "sample_source": source,
                                "sample_sentence": sent[:240],
                            }
                        colloc_stats[key]["count"] += hits

            # Inversion heuristic
            if len(inv_rows) < MAX_INV_PER_RUN:
                inv = detect_inversion(sent)
                if inv:
                    trig_type, trig = inv
                    h = hashlib.sha256(f"{snapshot_date}|{trig_type}|{sent}".encode("utf-8")).hexdigest()[:16]
                    if h not in seen_hashes:
                        seen_hashes.add(h)
                        inv_rows.append(
                            {
                                "example_hash": h,
                                "snapshot_date": snapshot_date,
                                "trigger_type": trig_type,
                                "trigger": trig,
                                "sentence": sent[:280],
                                "source": source,
                                "link": link,
                                "updated_at": now_ts,
                            }
                        )

    colloc_rows = [
        {
            "snapshot_date": snapshot_date,
            "pattern": pat,
            "category": cat,
            "count": data["count"],
            "sample_source": data["sample_source"],
            "sample_sentence": data["sample_sentence"],
            "updated_at": now_ts,
        }
        for (pat, cat), data in colloc_stats.items()
    ]

    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = duckdb.connect(DB_PATH)
    try:
        init_tables(con)

        if colloc_rows:
            cdf = pd.DataFrame(colloc_rows)
            con.register("colloc_stage", cdf)
            con.execute("""
                INSERT INTO daily_collocations
                SELECT * FROM colloc_stage
                ON CONFLICT (snapshot_date, pattern, category) DO UPDATE SET
                    count = EXCLUDED.count,
                    sample_source = EXCLUDED.sample_source,
                    sample_sentence = EXCLUDED.sample_sentence,
                    updated_at = EXCLUDED.updated_at;
            """)
            con.unregister("colloc_stage")

        if inv_rows:
            idf = pd.DataFrame(inv_rows)
            con.register("inv_stage", idf)
            con.execute("""
                INSERT INTO inversion_examples
                SELECT * FROM inv_stage
                ON CONFLICT (example_hash) DO NOTHING;
            """)
            con.unregister("inv_stage")

        print(
            f"Extracted for {snapshot_date}: "
            f"collocations={len(colloc_rows)} patterns, inversions={len(inv_rows)} examples"
        )
    finally:
        con.close()


if __name__ == "__main__":
    main()