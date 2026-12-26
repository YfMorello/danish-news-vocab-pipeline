import csv
import json
import re
from pathlib import Path

SUBORD_STARTERS = (
    "hvis", "når", "da", "selvom", "selv om", "fordi",
    "efterhånden som", "mens", "idet", "så snart", "uanset",
)

ADV_TRIGGERS = [
    r"\bi dag\b", r"\bi går\b", r"\bi morgen\b", r"\bi år\b",
    r"\bderfor\b", r"\balligevel\b", r"\bdesuden\b", r"\bfølgende\b",
    r"\bifølge [^,]+\b", r"\bpå sigt\b", r"\bpå den anden side\b",
]

FINITE_VERBS = {
    "er", "var", "været", "bliver", "blev", "har", "havde",
    "kan", "kunne", "skal", "skulle", "vil", "ville", "må", "måtte", "bør",
}


def is_complete_sentence(s: str) -> bool:
    s = s.strip()
    if len(s) < 20:
        return False
    if re.search(r"\b\d+\.$", s):
        return False
    if s.count('"') % 2 == 1 or s.count("”") != s.count("“"):
        return False
    return True


def extract_v2_trigger(sentence: str) -> str | None:
    s = re.sub(r"\s+", " ", sentence.strip().strip('"“”'))
    if not is_complete_sentence(s):
        return None

    if "," in s:
        left, right = s.split(",", 1)
        left_low = left.strip().lower()
        right_tokens = re.findall(r"[a-zæøå]+", right.strip().lower())
        has_v2_verb = bool(right_tokens and right_tokens[0] in FINITE_VERBS)

        for starter in SUBORD_STARTERS:
            if left_low.startswith(starter + " ") or left_low == starter:
                return f"{starter} (ledsagende sætning)" if has_v2_verb else f"{starter}-clause"

        for pat in ADV_TRIGGERS:
            m = re.search(pat, left_low)
            if m and has_v2_verb:
                return m.group(0).strip()

        words = left_low.split()
        if words and has_v2_verb:
            return " ".join(words[:3]) + (" …" if len(words) > 3 else "")

    low = s.lower()
    for pat in ADV_TRIGGERS:
        m = re.match(r"^\s*" + pat.lstrip(r"\b"), low)
        if m:
            return m.group(0).strip()

    return None


def main() -> None:
    html_path = Path("docs/index.html")
    if not html_path.exists():
        print("Missing docs/index.html")
        return

    html = html_path.read_text(encoding="utf-8")
    m = re.search(r"const DATA\s*=\s*(\{.*?\});", html, re.S)
    data = json.loads(m.group(1)) if m else {}

    cleaned = []
    for row in data.get("inversions", []):
        trigger = extract_v2_trigger(row.get("sentence", ""))
        if trigger:
            cleaned.append({**row, "trigger": trigger})

    out_path = Path("data/v2_inversions_clean.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "source", "trigger", "sentence"])
        writer.writeheader()
        for r in cleaned:
            writer.writerow({k: r.get(k, "") for k in writer.fieldnames})

    print(f"Kept {len(cleaned)} rows -> {out_path}")


if __name__ == "__main__":
    main()
