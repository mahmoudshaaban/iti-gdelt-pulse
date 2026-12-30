"""Compare the ontology NVIDIA auto-ontology DRAFTED with the one an expert WROTE.

    python 3-semantics/auto-ontology/compare.py --url http://localhost:3000 --key <auto-ontology API key>

Lesson: a machine can draft an ontology from tables, column names and sample rows in minutes.
It cannot know that GDELT root code 14 means "Protest" unless something tells it. So the draft
is a starting point a human reviews, and the reviewed version (3-semantics/ontology.yaml + domains.yaml) is
what the agents use.

What this script does:
  1. export the auto-drafted ontology  (POST /api/model/export)
  2. ask auto-ontology the same question we ask our analyst  (POST /api/chat/completions)
  3. print which of OUR terms (classes, metrics, CAMEO names) the draft also found

UNTESTED against a live auto-ontology stack: it needs Docker and an NVIDIA API key (see README.md).
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
EXPERT = HERE.parent / "ontology.yaml"
DOMAINS = HERE.parent / "domains.yaml"


def post(url: str, key: str, body: dict) -> bytes:
    """One POST with the auto-ontology API key header. Returns the raw response body."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key})
    with urllib.request.urlopen(req, timeout=300) as resp:  # noqa: S310 - local URL given by the user
        return resp.read()


def ask(base: str, key: str, question: str) -> dict:
    """The chat endpoint streams Server-Sent Events; the line with type == "result" holds the answer."""
    raw = post(f"{base}/api/chat/completions", key, {"question": question}).decode()
    for line in raw.splitlines():
        if line.startswith("data:"):
            event = json.loads(line[5:].strip() or "{}")
            if event.get("type") == "result":
                answer = event.get("answer", {})
                return {"answer": answer.get("response"), "sql": answer.get("sql_code")}
    return {"answer": None, "sql": None}


def expert_terms() -> set[str]:
    """The words our reviewed ontology defines, lower-cased."""
    onto = yaml.safe_load(EXPERT.read_text(encoding="utf-8"))
    terms = set(onto["classes"]) | set(onto["metrics"])
    terms |= {name for name, _quad, _syn in onto["cameo_root_codes"].values()}
    terms |= set(yaml.safe_load(DOMAINS.read_text(encoding="utf-8"))["domains"])     # Technology, Economy, ...
    return {t.lower().replace("_", " ") for t in terms}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--key", required=True, help="API key created in the auto-ontology web app")
    p.add_argument("--database", default="gdelt", help="database name as auto-ontology shows it")
    a = p.parse_args()

    draft = post(f"{a.url}/api/model/export", a.key,
                 {"databases": [a.database], "format": "auto_ontology", "include_ontology": True}).decode()
    (HERE / "draft_ontology.yaml").write_text(draft, encoding="utf-8")       # keep it for the class to read
    print("saved the draft to 3-semantics/auto-ontology/draft_ontology.yaml")

    found = {t for t in expert_terms() if t in draft.lower()}
    missing = sorted(expert_terms() - found)
    print(f"\nterms in OUR ontology that the draft also found: {len(found)} / {len(expert_terms())}")
    print("missing from the draft (a human must add these):", ", ".join(missing[:25]))

    result = ask(a.url, a.key, "What are the latest technology news about Egypt?")
    print("\nauto-ontology answer:", result["answer"])
    print("auto-ontology SQL:\n", result["sql"])
    print("\nCompare with: python run.py ask \"latest technology news in Egypt\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
