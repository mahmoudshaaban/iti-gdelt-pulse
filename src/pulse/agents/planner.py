"""Offline mode: a scripted planner plays the model's part, so the demo runs with no API key and no cost.

It is NOT AI. It reads the question with simple rules (which country? which domain? which metric?) and walks
through the same tool calls a real model would make: ground the words in the ontology, query, fetch
evidence, answer. Everything else is real: the tools, the SQL guard, the approvals, the data, the trace.
The UI always says which mode is running.

How to read this file:
  1. `history()`      turns the conversation into a list of (tool, input, result) steps
  2. `Question`       extracts country / region / domain / keyword from the user's words, using the semantic layer
  3. `Plan`           one analyst intent = which words to look up, the main query, the evidence query, the table
  4. `ScriptedLLM`    picks the next step for each agent: analyst, briefing (supervisor), pipeline-ops
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pulse.agents.harness import Reply, Tool, ToolCall
from pulse.core.config import FOCUS_REGION
from pulse.semantics import ontology as semantics

LABEL = "offline: scripted planner (no AI, no cost)"


# ============================================================================ 1. reading the conversation
@dataclass
class Step:
    """One tool call the 'model' made, and what came back."""

    tool: str
    input: dict[str, Any]
    result: Any            # decoded JSON from the <untrusted_data> fence, or plain text (errors, approval notes)
    error: bool


def history(messages: list[dict[str, Any]]) -> list[Step]:
    """Pair every tool_use block with its tool_result block, in order."""
    calls: dict[str, dict[str, Any]] = {}
    steps: list[Step] = []
    for m in messages:
        if not isinstance(m["content"], list):
            continue
        for block in m["content"]:
            if m["role"] == "assistant" and block.get("type") == "tool_use":
                calls[block["id"]] = block
            elif m["role"] == "user" and block.get("type") == "tool_result":
                call_block = calls.get(block["tool_use_id"], {})
                text = block.get("content", "")
                match = re.search(r"<untrusted_data>\n(.*)\n</untrusted_data>", text, re.S)
                try:
                    result: Any = json.loads(match.group(1)) if match else text
                except json.JSONDecodeError:                 # the fence truncates very long outputs
                    result = text
                steps.append(Step(call_block.get("name", ""), call_block.get("input", {}), result, bool(block.get("is_error"))))
    return steps


def call(tool: str, /, **args: str) -> Reply:
    """A reply that asks for one tool call, in the same block format Claude uses."""
    cid = f"toolu_offline_{tool}_{abs(hash(json.dumps(args, sort_keys=True))) % 10**8}"
    return Reply("", [ToolCall(cid, tool, dict(args))], [{"type": "tool_use", "id": cid, "name": tool, "input": args}])


def say(text: str) -> Reply:
    """A final answer: text and no tool call, so the harness loop stops."""
    return Reply(text, [], [{"type": "text", "text": text}])


def table(rows: list[dict[str, Any]], limit: int = 8, cols: list[str] | None = None) -> str:
    """A small markdown table. Long titles are cut, pipes removed, so the table never breaks."""
    if not rows:
        return "(no rows)"
    cols = cols or list(rows[0])

    def cell(v: Any) -> str:
        text = f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v if v is not None else "")
        text = text.replace("|", "/").replace("\n", " ")
        return text[:90] + "..." if len(text) > 90 else text

    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(cell(r.get(c)) for c in cols) + " |" for r in rows[:limit]]
    return "\n".join(lines)


def lit(value: str) -> str:
    """A SQL string literal. Only for values from the semantic layer or from data, never raw user text."""
    return "'" + value.replace("'", "''") + "'"


# ============================================================================ 2. understanding the question
def has_word(text: str, word: str) -> bool:
    """Whole-word match, plural allowed: 'ai' must not match 'said', 'protest' must match 'protests'."""
    return re.search(rf"(?<![a-z]){re.escape(word)}(?:s|es)?(?![a-z])", text) is not None


COUNTRY_ALIASES = {"uae": "AE", "emirates": "AE", "usa": "US", "united states": "US", "u.s.": "US", "uk": "UK",
                   "britain": "UK", "ksa": "SA", "gaza": "GZ", "west bank": "WE"}
REGION_ALIASES = [("middle east", "Middle East & North Africa"), ("north africa", "Middle East & North Africa"),
                  ("mena", "Middle East & North Africa"), ("arab world", "Middle East & North Africa"),
                  ("sub-saharan africa", "Sub-Saharan Africa"), ("africa", "Sub-Saharan Africa"),
                  ("europe", "Europe & Central Asia"), ("central asia", "Europe & Central Asia"),
                  ("south asia", "South Asia"), ("east asia", "East Asia & Pacific"), ("asia", "East Asia & Pacific"),
                  ("pacific", "East Asia & Pacific"), ("north america", "North America"),
                  ("latin america", "Latin America & Caribbean"), ("south america", "Latin America & Caribbean"),
                  ("caribbean", "Latin America & Caribbean")]
WORLD_WORDS = ["world", "worldwide", "global", "globally", "international", "everywhere", "all regions", "all countries"]
NEWS_CUE = r"\b(news|headlines?|stories|articles?|latest|coverage|reports?)\b"
EVENT_CUE = r"\b(events?|per day|daily|how many|trend|over time|happened|each day)\b"


@dataclass
class Scope:
    """Where the question is about. `defaulted` = the user named no place, so we used the focus region."""

    kind: str                     # country | region | world
    label: str
    fips: str = ""
    region: str = ""
    defaulted: bool = False


@dataclass
class Question:
    text: str
    scope: Scope
    domain: str = ""              # a news domain from domains.yaml, or ""
    keyword: str = ""             # free text to search in titles, or ""
    country_named: bool = False

    @classmethod
    def parse(cls, task: str) -> Question:
        q = " " + task.lower().strip() + " "
        country = find_country(q)
        region = find_region(q)
        if country:
            fips, name, reg = country
            scope = Scope("country", name, fips=fips, region=reg)
        elif region:
            scope = Scope("region", region, region=region)
        elif any(has_word(q, w) for w in WORLD_WORDS):
            scope = Scope("world", "the world")
        else:
            scope = Scope("region", FOCUS_REGION, region=FOCUS_REGION, defaulted=True)
        return cls(q, scope, find_domain(q), find_keyword(task), country_named=country is not None)


def find_country(q: str) -> tuple[str, str, str] | None:
    """(fips, name, region) of the first country named in the question. Longest names first: 'Niger' vs 'Nigeria'."""
    rows = {fips: (fips, name, region) for fips, name, region in semantics.country_rows()}
    for alias, fips in COUNTRY_ALIASES.items():
        if has_word(q, alias) and fips in rows:
            return rows[fips]
    for fips, name, region in sorted(rows.values(), key=lambda r: -len(r[1])):
        if has_word(q, name.lower()):
            return fips, name, region
    return None


def find_region(q: str) -> str | None:
    known = semantics.region_names()
    for name in sorted(known, key=len, reverse=True):
        if name.lower() in q:
            return name
    return next((reg for alias, reg in REGION_ALIASES if has_word(q, alias) and reg in known), None)


def find_domain(q: str) -> str:
    """Domain names and their synonyms come from 3-semantics/domains.yaml, so the planner learns new domains for free."""
    for name in semantics.domain_names():
        if has_word(q, name.lower()):
            return str(name)
    for name, d in semantics.domains()["domains"].items():
        if any(has_word(q, s.lower()) for s in d.get("synonyms", [])):
            return str(name)
    return ""


def find_keyword(task: str) -> str:
    """A title keyword: text in quotes, or what follows 'about / mentioning / regarding / on'.

    Words the semantic layer already understands (a domain, a country, a region, 'world') are filters, not keywords.
    """
    quoted = re.search(r"[\"']([^\"']{2,40})[\"']", task)
    found = quoted.group(1) if quoted else None
    if not found:
        m = re.search(r"\b(?:about|mentioning|regarding|on)\s+(?:the\s+)?([a-z0-9][\w\- ]{1,40}?)"
                      r"(?=\s+(?:in|from|across|for|this|last|over|news|headlines)\b|[?.!]|$)", task.lower())
        found = m.group(1) if m else None
    if not found:
        return ""
    probe = " " + found.lower() + " "
    if find_domain(probe) or find_country(probe) or find_region(probe) or any(has_word(probe, w) for w in WORLD_WORDS):
        return ""
    return found.strip()


def find_cameo_term(q: str) -> str:
    """An event word the ontology knows (protest, clash, arrest...). Protest words alone are enough; other
    event words also need an event cue ('per day', 'how many'), because words like 'visit' or 'aid' are common."""
    protest_words = semantics.load()["cameo_root_codes"]["14"][2]
    for w in protest_words + ["riot", "demonstrator"]:
        if has_word(q, w):
            return "protest"
    if re.search(EVENT_CUE, q):
        for _name, _quad, synonyms in semantics.load()["cameo_root_codes"].values():
            for w in synonyms:
                if has_word(q, w.lower()):
                    return str(w)
    return ""


# ============================================================================ 3. analyst intents as plans
@dataclass
class Grounding:
    """What the ontology said about the question's words (collected from the lookup_ontology results)."""

    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)
    event_types: dict[str, dict[str, Any]] = field(default_factory=dict)
    caveat: str = ""

    def f(self, metric: str) -> str:
        """The agreed SQL formula of a metric, pasted into our query as-is."""
        return str(self.metrics[metric]["sql"])


@dataclass
class Plan:
    title: str
    lookups: list[str]                                        # ontology words to ground first
    metrics: list[str]                                        # metric formulas the SQL needs
    main: Callable[[Grounding], Reply]                        # the main tool call
    evidence: Callable[[Grounding, Any], Reply | None]        # the evidence call (from the main result), or None
    body: Callable[[Any, Any], str] = lambda main, ev: table(main if isinstance(main, list) else [])
    notes: list[str] = field(default_factory=list)            # extra caveats for this kind of answer
    intro: str = ""                                           # shown first, e.g. "I did not recognise the question"


def article_scope(s: Scope) -> str:
    """Articles ABOUT a place = articles that mention a country there (bridge table, many-to-many)."""
    if s.kind == "country":
        return (" AND a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b "
                f"WHERE b.country_fips = {lit(s.fips)})")
    if s.kind == "region":
        return (" AND a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b "
                f"JOIN gold.dim_country c ON c.country_fips = b.country_fips WHERE c.region = {lit(s.region)})")
    return ""


def domain_filter(domain: str) -> str:
    """'Technology news' = articles in the bridge table with that domain, not only their primary domain."""
    if not domain:
        return ""
    return f" AND a.article_id IN (SELECT d.article_id FROM gold.bridge_article_domain d WHERE d.domain = {lit(domain)})"


def event_scope(s: Scope) -> str:
    if s.kind == "country":
        return f" AND c.country_fips = {lit(s.fips)}"
    if s.kind == "region":
        return f" AND c.region = {lit(s.region)}"
    return ""


def country_fips(name: str) -> str:
    return next((fips for fips, n, _r in semantics.country_rows() if n == name), "")


def search_args(q: Question, s: Scope | None = None, domain: str | None = None) -> dict[str, str]:
    """search_news arguments for a scope: every filter is a string, '' means 'no filter'."""
    s = s or q.scope
    return {"keyword": q.keyword, "domain": q.domain if domain is None else domain,
            "region": s.region if s.kind == "region" else "", "country": s.label if s.kind == "country" else "", "days": ""}


def headlines_of(result: Any) -> list[dict[str, Any]]:
    return result.get("headlines", []) if isinstance(result, dict) else []


def top(rows: Any, col: str) -> str:
    return str(rows[0][col]) if isinstance(rows, list) and rows and col in rows[0] else ""


# --- the derived table `t` keeps column names unambiguous, so each ontology formula can be pasted as-is.
def plan_domain_mix(q: Question) -> Plan:
    s = q.scope
    sql = lambda g: (  # noqa: E731
        f"SELECT domain, {g.f('article_count')} AS article_count, "
        f"ROUND(100.0 * {g.f('article_count')} / "
        f"(SELECT {g.f('article_count')} FROM gold.fct_articles a WHERE 1 = 1{article_scope(s)}), 1) "
        "AS pct_of_articles "
        "FROM (SELECT DISTINCT d.domain, a.article_id FROM gold.bridge_article_domain d "
        f"JOIN gold.fct_articles a ON a.article_id = d.article_id WHERE 1 = 1{article_scope(s)}) t "
        "GROUP BY domain ORDER BY article_count DESC")
    return Plan("Which domains dominate the news", ["article count"], ["article_count"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("search_news", **search_args(q, domain=top(rows, "domain"))),
                notes=["An article can belong to several domains, so the shares add up to more than 100%."])


def plan_regions(q: Question) -> Plan:
    sql = lambda g: (  # noqa: E731
        f"SELECT region, {g.f('article_count')} AS article_count, {g.f('source_count')} AS source_count, "
        f"ROUND({g.f('article_tone')}, 2) AS article_tone "
        "FROM (SELECT DISTINCT c.region, a.article_id, a.source_name, a.tone FROM gold.fct_articles a "
        "JOIN gold.bridge_article_country b ON b.article_id = a.article_id "
        f"JOIN gold.dim_country c ON c.country_fips = b.country_fips WHERE 1 = 1{domain_filter(q.domain)}) t "
        "GROUP BY region ORDER BY article_count DESC")
    world = Scope("world", "the world")
    q.scope = world                                           # comparing regions only makes sense worldwide
    return Plan("Which regions have the most news" + (f" ({q.domain})" if q.domain else ""),
                ["article count", "source count", "tone"] + ([q.domain] if q.domain else []),
                ["article_count", "source_count", "article_tone"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("search_news", **search_args(
                    q, Scope("region", top(rows, "region"), region=top(rows, "region")) if top(rows, "region") else world)),
                notes=["An article that mentions countries in two regions counts once in each region."])


def plan_countries(q: Question) -> Plan:
    region = f" AND c.region = {lit(q.scope.region)}" if q.scope.kind == "region" else ""
    sql = lambda g: (  # noqa: E731
        f"SELECT country_name, {g.f('article_count')} AS article_count, ROUND({g.f('article_tone')}, 2) AS article_tone "
        "FROM (SELECT DISTINCT c.country_name, a.article_id, a.tone FROM gold.fct_articles a "
        "JOIN gold.bridge_article_country b ON b.article_id = a.article_id "
        f"JOIN gold.dim_country c ON c.country_fips = b.country_fips WHERE 1 = 1{region}{domain_filter(q.domain)}) t "
        "GROUP BY country_name ORDER BY article_count DESC LIMIT 10")
    return Plan("Which countries are most in the news" + (f" ({q.domain})" if q.domain else ""),
                ["article count", "tone"] + ([q.domain] if q.domain else []), ["article_count", "article_tone"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("search_news", **search_args(
                    q, Scope("country", top(rows, "country_name"), fips=country_fips(top(rows, "country_name"))))))


def plan_tone(q: Question) -> Plan:
    positive = any(has_word(q.text, w) for w in ["positive", "best", "happiest", "optimistic"])
    order = "DESC" if positive else "ASC"
    region = f" AND c.region = {lit(q.scope.region)}" if q.scope.kind == "region" else ""
    country = f" AND c.country_fips = {lit(q.scope.fips)}" if q.scope.kind == "country" else ""
    sql = lambda g: (  # noqa: E731
        f"SELECT country_name, ROUND({g.f('article_tone')}, 2) AS article_tone, {g.f('article_count')} AS article_count "
        "FROM (SELECT DISTINCT c.country_name, a.article_id, a.tone FROM gold.fct_articles a "
        "JOIN gold.bridge_article_country b ON b.article_id = a.article_id "
        f"JOIN gold.dim_country c ON c.country_fips = b.country_fips WHERE 1 = 1{region}{country}{domain_filter(q.domain)}) t "
        f"GROUP BY country_name HAVING {g.f('article_count')} >= 10 ORDER BY article_tone {order} LIMIT 10")
    evidence_sql = lambda rows: (  # noqa: E731
        "SELECT a.published_date, a.source_name, a.title, a.url, ROUND(a.tone, 1) AS tone FROM gold.fct_articles a "
        "WHERE a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b "
        f"WHERE b.country_fips = {lit(country_fips(top(rows, 'country_name')))}){domain_filter(q.domain)} "
        f"ORDER BY a.tone {order}, a.article_id LIMIT 5")
    return Plan(("Most positive" if positive else "Most negative") + " news tone by country",
                ["tone", "article count"] + ([q.domain] if q.domain else []), ["article_tone", "article_count"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("run_sql", sql=evidence_sql(rows)) if top(rows, "country_name") else None,
                notes=["Countries with fewer than 10 articles are left out: an average of a handful of articles is noise.",
                       f"Sources below are the most {'positive' if positive else 'negative'} articles about the top country."])


def plan_sources(q: Question) -> Plan:
    s = q.scope
    sql = lambda g: (  # noqa: E731
        f"SELECT source_name, {g.f('article_count')} AS article_count, ROUND({g.f('article_tone')}, 2) AS article_tone "
        f"FROM (SELECT DISTINCT a.article_id, a.source_name, a.tone FROM gold.fct_articles a WHERE 1 = 1{article_scope(s)}"
        f"{domain_filter(q.domain)}) t GROUP BY source_name ORDER BY article_count DESC LIMIT 10")
    evidence_sql = lambda rows: (  # noqa: E731
        "SELECT a.published_date, a.source_name, a.title, a.url FROM gold.fct_articles a "
        f"WHERE a.source_name = {lit(top(rows, 'source_name'))}{article_scope(s)}{domain_filter(q.domain)} "
        "ORDER BY a.published_at DESC, a.article_id LIMIT 5")
    return Plan("Which outlets publish the most", ["source count", "article count", "tone"],
                ["article_count", "article_tone"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("run_sql", sql=evidence_sql(rows)) if top(rows, "source_name") else None)


def plan_latest(q: Question) -> Plan:
    s = q.scope

    def evidence(g: Grounding, result: Any) -> Reply | None:
        if not headlines_of(result) and s.kind == "country":          # nothing for the country: widen to its region
            return call("search_news", **search_args(q, Scope("region", s.region, region=s.region)))
        if not headlines_of(result) and s.kind == "region":           # nothing in the region: widen to the world
            return call("search_news", **search_args(q, Scope("world", "the world")))
        if q.keyword:                    # free text never goes into run_sql: the trend query would need it as SQL text
            return None
        return call("run_sql", sql=f"SELECT published_date, {g.f('article_count')} AS article_count FROM gold.fct_articles a "
                                   f"WHERE 1 = 1{article_scope(s)}{domain_filter(q.domain)} GROUP BY published_date "
                                   "ORDER BY published_date")

    def body(result: Any, ev: Any) -> str:
        found, out = result, []
        if not headlines_of(result) and headlines_of(ev):
            found = ev
            wider = s.region if s.kind == "country" else "the whole world"
            out.append(f"No matching articles mention {s.label}, so I widened the search to {wider}.")
        count = found.get("article_count", 0) if isinstance(found, dict) else 0
        out.append(f"**{count} matching articles.** Latest headlines:\n\n"
                   + table(headlines_of(found), limit=6, cols=["published_date", "source_name", "title", "primary_domain"]))
        if isinstance(ev, list) and ev:
            out.append("Articles per day:\n\n" + table(ev, limit=10))
        return "\n\n".join(out)

    what = " ".join(x for x in [q.domain, "news", f'mentioning "{q.keyword}"' if q.keyword else ""] if x)
    return Plan(f"Latest {what}", ([q.domain] if q.domain else []) + ["article count"], ["article_count"],
                main=lambda g: call("search_news", **search_args(q)), evidence=evidence, body=body,
                notes=["An article is counted for every country it mentions, and for every domain it belongs to."])


def plan_event_type(q: Question, term: str) -> Plan:
    s = q.scope

    def codes(g: Grounding) -> str:
        return ", ".join(lit(c) for c in sorted(g.event_types)) or "''"   # no code in the ontology -> matches nothing

    sql = lambda g: (  # noqa: E731
        f"SELECT event_date, {g.f('event_count')} AS event_count FROM (SELECT f.* FROM gold.fct_events_daily f "
        f"JOIN gold.dim_country c ON c.country_fips = f.country_fips WHERE f.event_root_code IN ({codes(g)}){event_scope(s)}) t "
        "GROUP BY event_date ORDER BY event_date")
    evidence_sql = lambda g: (  # noqa: E731
        "SELECT s.event_date, s.actor1_name, s.actor2_name, s.action_geo_name, s.num_articles, a.title, s.source_url "
        "FROM gold.fct_event_sources s JOIN gold.dim_country c ON c.country_fips = s.country_fips "
        "LEFT JOIN gold.fct_articles a ON a.url = s.source_url "
        f"WHERE s.event_root_code IN ({codes(g)}){event_scope(s)} ORDER BY s.num_articles DESC, s.global_event_id LIMIT 5")
    def evidence(g: Grounding, rows: Any) -> Reply:
        if not rows and s.kind == "country":                  # none in the country: show the nearest answer, its region
            wider = Scope("region", s.region, region=s.region)
            return call("run_sql", sql=evidence_sql(g).replace(event_scope(s), event_scope(wider)))
        return call("run_sql", sql=evidence_sql(g))

    def body(rows: Any, ev: Any) -> str:
        if rows:
            return table(rows, limit=10)
        if s.kind != "country":
            return f"No {term} events were recorded in {s.label} in the data window."
        return (f"No {term} events were recorded in {s.label} in the data window. The nearest answer: the most-covered "
                f"{term} events elsewhere in {s.region}:\n\n"
                + table(ev if isinstance(ev, list) else [],
                        cols=["event_date", "actor1_name", "actor2_name", "action_geo_name", "num_articles"]))

    return Plan(f"{term.capitalize()} events per day", [term, "event count"], ["event_count"],
                main=lambda g: call("run_sql", sql=sql(g)), evidence=evidence, body=body,
                notes=["Events come from the GDELT Events feed (CAMEO codes), not from the article domains."])


def plan_conflict(q: Question) -> Plan:
    s = q.scope
    sql = lambda g: (  # noqa: E731
        f"SELECT country_name, ROUND({g.f('conflict_share')}, 2) AS conflict_share, {g.f('event_count')} AS event_count "
        "FROM (SELECT f.*, c.country_name FROM gold.fct_events_daily f "
        f"JOIN gold.dim_country c ON c.country_fips = f.country_fips WHERE 1 = 1{event_scope(s)}) t "
        f"GROUP BY country_name HAVING {g.f('event_count')} >= 20 ORDER BY conflict_share DESC LIMIT 10")
    return Plan("Where the conflict share is highest", ["conflict share", "event count"], ["conflict_share", "event_count"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("run_sql", sql=event_evidence(top(rows, "country_name"), "s.quad_class = 4")),
                notes=["Countries with fewer than 20 events are left out.", "Sources below are material-conflict events "
                       "(quad class 4) in the top country."])


def plan_top_events(q: Question) -> Plan:
    s = q.scope
    sql = lambda g: (  # noqa: E731
        f"SELECT country_name, {g.f('event_count')} AS event_count, {g.f('event_coverage')} AS event_coverage "
        "FROM (SELECT f.*, c.country_name FROM gold.fct_events_daily f "
        f"JOIN gold.dim_country c ON c.country_fips = f.country_fips WHERE 1 = 1{event_scope(s)}) t "
        "GROUP BY country_name ORDER BY event_count DESC LIMIT 10")
    return Plan("Which countries had the most events", ["event count", "event coverage"], ["event_count", "event_coverage"],
                main=lambda g: call("run_sql", sql=sql(g)),
                evidence=lambda g, rows: call("run_sql", sql=event_evidence(top(rows, "country_name"), "1 = 1")))


def event_evidence(country_name: str, condition: str) -> str:
    """The most-covered events behind a result, with the article title when GDELT's GKG feed has the same URL."""
    where = f" AND s.country_fips = {lit(country_fips(country_name))}" if country_name else ""
    return ("SELECT s.event_date, s.actor1_name, s.actor2_name, s.action_geo_name, s.num_articles, a.title, s.source_url "
            "FROM gold.fct_event_sources s LEFT JOIN gold.fct_articles a ON a.url = s.source_url "
            f"WHERE {condition}{where} ORDER BY s.num_articles DESC, s.global_event_id LIMIT 5")


def choose_plan(q: Question) -> Plan:
    """Rules, top to bottom. The order matters: 'protest news' is about articles, 'protests per day' about events."""
    t = q.text
    news_only = bool(re.search(NEWS_CUE, t)) and not re.search(EVENT_CUE, t)
    cameo = find_cameo_term(t)
    if cameo and not news_only:
        return plan_event_type(q, cameo)
    if re.search(r"\b(conflict|violence|tensions?)\b", t) and (not news_only or "share" in t):
        return plan_conflict(q)
    if re.search(r"\b(tone|sentiment|negative|positive|mood)\b", t):
        return plan_tone(q)
    if re.search(r"\bregions\b|\b(by|each|per|compare|every) regions?\b", t):
        return plan_regions(q)
    if re.search(r"\b(domains?|dominat\w*|topics?|categor\w*|mix|breakdown|themes?)\b", t):
        return plan_domain_mix(q)
    if re.search(r"\b(outlets?|publishers?|newspapers?|top sources|which sources|news sources)\b", t):
        return plan_sources(q)
    if re.search(r"\bevents?\b", t):
        return plan_top_events(q)
    if re.search(r"\bcountr(y|ies)\b", t):
        return plan_countries(q)
    if re.search(NEWS_CUE, t) or q.domain or q.keyword or q.country_named:
        return plan_latest(q)
    plan = plan_domain_mix(q)                                  # graceful default, and we say so
    plan.intro = ("This question is not covered by offline mode. Instead, I answered a default question: which "
                  "domains dominate the news in the scope below. "
                         "Try 'latest technology news in Egypt', 'which regions have the most news', 'most negative tone "
                         "by country', 'protests per day in Egypt' or 'where is the conflict share highest'. "
                  "Use --live to let Claude answer any question.")
    return plan


def sources_md(rows: list[dict[str, Any]], limit: int = 3) -> str:
    """Markdown links: [title](url) (outlet, date). Events without a matching article get an actor label."""
    out: list[str] = []
    for r in rows:
        url = r.get("url") or r.get("source_url")
        if not url or any(url in line for line in out):
            continue
        label = r.get("title") or " / ".join(x for x in [r.get("actor1_name"), r.get("actor2_name")] if x) or "event"
        if not r.get("title") and r.get("action_geo_name"):
            label += f" in {r['action_geo_name']} (event)"
        meta = ", ".join(str(x) for x in [r.get("source_name"), r.get("published_date") or r.get("event_date")] if x)
        out.append(f"- [{str(label).replace('[', '(').replace(']', ')')}]({url})" + (f" ({meta})" if meta else ""))
        if len(out) == limit:
            break
    return "\n".join(out) or "- No source links were found for this result."


# ============================================================================ 4. the scripted 'model'
BRIEF_WORLD = ["Which regions have the most news worldwide?", "What are the latest headlines worldwide?"]


def briefing_focus(task: str) -> str:
    """The place the briefing is about, from the task text: a named region wins ('Egypt and MENA' -> MENA),
    then a named country, then 'the world', then the focus region from config.py."""
    region = find_region(" " + task.lower() + " ")
    if region:
        return f"the {region}"
    scope = Question.parse(task).scope
    if scope.kind == "world":
        return "the world"
    return scope.label if scope.kind == "country" else f"the {scope.region}"


def briefing_questions(focus: str, ranked_domains: list[str] | None) -> list[str]:
    """The supervisor's plan. Every question names its place, because the analyst sees nothing else."""
    questions = [f"Which domains dominate the news in {focus}?"]
    if ranked_domains is not None:                           # known after the first answer: one section per domain
        questions += [f"What is the latest {d} news in {focus}?" for d in ranked_domains]
        questions += BRIEF_WORLD + [f"Where is the conflict share highest in {focus}?"]
    return questions


class ScriptedLLM:
    """One deterministic 'model' per agent name."""

    def __init__(self, agent: str) -> None:
        self.agent = agent
        self.label = LABEL

    def next(self, system: str, messages: list[dict[str, Any]], tools: list[Tool]) -> Reply:
        task = messages[0]["content"]
        steps = history(messages)
        return {"analyst": self._analyst, "pipeline-ops": self._ops, "briefing": self._briefing}[self.agent](task, steps)

    # ------------------------------------------------------------------ analyst: ground -> query -> evidence -> answer
    def _analyst(self, task: str, steps: list[Step]) -> Reply:
        q = Question.parse(task)
        plan = choose_plan(q)
        n = len(plan.lookups)
        if len(steps) < n:                                       # 1. what do the words mean? (one lookup per turn)
            return call("lookup_ontology", term=plan.lookups[len(steps)])

        g = Grounding()
        for s in steps[:n]:
            if isinstance(s.result, dict):
                g.metrics.update(s.result.get("metrics", {}))
                g.event_types.update(s.result.get("event_types", {}))
                g.caveat = s.result.get("caveat", g.caveat)
        missing = [m for m in plan.metrics if m not in g.metrics]
        if missing:                                              # never invent a formula the ontology does not have
            return say(f"The ontology has no definition for {', '.join(missing)}, so I will not invent one. "
                       "Add it to 3-semantics/ontology.yaml (metrics) and ask again.")

        if len(steps) == n:                                      # 2. the main query
            return plan.main(g)
        main = steps[n]
        if main.error:
            return say(f"I could not answer: the tool refused or failed ({main.result}). Nothing was guessed.")
        if len(steps) == n + 1:                                  # 3. the evidence behind the main result
            ev_call = plan.evidence(g, main.result)
            if ev_call is not None:
                return ev_call
        evidence = steps[n + 1].result if len(steps) > n + 1 and not steps[n + 1].error else None
        return say(self._answer(q, plan, g, main.result, evidence))   # 4. the answer

    @staticmethod
    def _answer(q: Question, plan: Plan, g: Grounding, main: Any, evidence: Any) -> str:
        s = q.scope
        scope = "worldwide" if s.kind == "world" else f"in {s.label}"
        parts = [f"**{plan.title} {scope}**"] + ([f"_{plan.intro}_"] if plan.intro else [])
        if s.defaulted:
            parts.append(f"_You did not name a place, so I used the focus region, {FOCUS_REGION}. "
                         "Name a country or region, or say 'worldwide', for another scope._")
        parts.append(plan.body(main, evidence))
        defs = [f"- **{m}** = `{g.metrics[m]['sql']}`: {g.metrics[m]['description']}" for m in plan.metrics]
        if g.event_types and "events per day" in plan.title:
            defs.append("- Event type: " + ", ".join(f"CAMEO **{c}** = {v['name']}" for c, v in sorted(g.event_types.items())))
        parts.append("Metric definitions (from the ontology):\n" + "\n".join(defs))
        rows = headlines_of(main) + headlines_of(evidence) + (evidence if isinstance(evidence, list) else [])
        parts.append("Sources:\n" + sources_md(rows))
        parts.append("_" + " ".join([g.caveat] + plan.notes).strip() + "_")
        return "\n\n".join(parts)

    # ------------------------------------------------------------------ briefing: plan, delegate, write, save
    def _briefing(self, task: str, steps: list[Step]) -> Reply:
        if not steps:
            return call("get_data_window")                       # date the briefing by the data, not the clock
        focus = briefing_focus(task)
        asked = [s for s in steps if s.tool == "ask_analyst"]
        questions = briefing_questions(focus, self._ranked_domains(asked[0]) if asked else None)  # ranking orders sections
        if len(asked) < len(questions):
            return call("ask_analyst", question=questions[len(asked)])

        window = steps[0].result if isinstance(steps[0].result, dict) else {}
        md = self._compose(window, focus, questions, asked)
        if steps[-1].tool != "save_briefing":
            return call("save_briefing", markdown=md, date=str(window.get("latest_date", "")))
        saved = steps[-1].result.get("written", "") if isinstance(steps[-1].result, dict) else ""
        return say(md + f"\n\n_(saved to sandbox/{saved})_")

    @staticmethod
    def _ranked_domains(mix: Step) -> list[str]:
        """Domains in the order they appear in the analyst's table (= most articles first)."""
        answer = mix.result.get("answer", "") if isinstance(mix.result, dict) else ""
        found = [(answer.find(f"| {d} |"), d) for d in semantics.domain_names() if f"| {d} |" in answer]
        return [d for _pos, d in sorted(found)] or semantics.domain_names()

    @staticmethod
    def _compose(window: dict[str, Any], focus: str, questions: list[str], asked: list[Step]) -> str:
        def answer(i: int) -> dict[str, Any]:
            return asked[i].result if isinstance(asked[i].result, dict) else {"answer": str(asked[i].result), "sources": []}

        def table_of(i: int) -> str:
            return "\n".join(line for line in answer(i)["answer"].splitlines() if line.startswith("|")) or "(no data)"

        shown: set[str] = set()                              # a headline appears in one section only

        def links(i: int, n: int = 3) -> str:
            src = [s for s in answer(i).get("sources", []) if s["url"] not in shown][:n]
            shown.update(s["url"] for s in src)
            return "\n".join(f"- [{s['title'] or s['url']}]({s['url']}) ({s['source']}, {s['date']})" for s in src) \
                or "- No new articles in the data window."

        n_domains = len(questions) - 1 - len(BRIEF_WORLD) - 1
        md = [f"# GDELT Pulse news radar: {window.get('latest_date', '')}",
              f"_Focus: {focus}, plus the world. Data window {window.get('first_date', '')} to "
              f"{window.get('latest_date', '')}, {window.get('articles', '?')} articles. Every line below comes from an "
              "analyst answer with source links._",
              f"## What the news is about in {focus}", table_of(0)]
        for i in range(1, 1 + n_domains):
            domain = questions[i].removeprefix("What is the latest ").split(" news in")[0]
            md += [f"## {domain}", links(i)]
        w = 1 + n_domains
        md += ["## The world", "### Where the news is", table_of(w), "### Latest headlines worldwide", links(w + 1, 5),
               f"## Events: where the conflict share is highest in {focus}", table_of(w + 2), links(w + 2, 2),
               "---", "_GDELT measures news coverage, not ground truth: locations can be wrong, stories duplicated._"]
        return "\n\n".join(md)

    # ------------------------------------------------------------------ pipeline-ops: evidence first, then approval
    def _ops(self, task: str, steps: list[Step]) -> Reply:
        done = {s.tool: s for s in steps}                        # the latest result of each tool
        if "get_quality_results" not in done:
            return call("get_quality_results")
        quality = done["get_quality_results"].result if isinstance(done["get_quality_results"].result, dict) else {}
        failing = quality.get("failing", [])
        if not failing:
            return say(f"All {quality.get('passed', '?')} of {quality.get('total', '?')} data quality checks pass. "
                       "The pipeline is healthy; nothing to fix.")
        failing_ids = ", ".join(f["id"] for f in failing)

        if "get_ingest_log" not in done:
            return call("get_ingest_log")
        bad_files = done["get_ingest_log"].result if isinstance(done["get_ingest_log"].result, list) else []
        if not bad_files and "profile_files" not in done:        # loaded fine, but warnings: look for floods and spikes
            return call("profile_files")
        profiled = done["profile_files"].result if "profile_files" in done else []
        profiled = profiled if isinstance(profiled, list) else []
        suspects = bad_files or profiled
        if not suspects:
            return say(f"{len(failing)} checks fail ({failing_ids}) but no file looks suspicious. A human should look.")
        target = suspects[0]
        file_name = target["file"]

        if "inspect_file" not in done:
            return call("inspect_file", file_name=file_name)
        evidence = done["inspect_file"].result
        cause, runbook = self._cause(target)
        if "read_runbook" not in done:
            return call("read_runbook", name=runbook)
        book = done["read_runbook"].result if isinstance(done["read_runbook"].result, dict) else {}

        if "write_fix_proposal" not in done:
            return call("write_fix_proposal", file_name=file_name,
                        markdown=self._proposal(file_name, failing_ids, cause, evidence, runbook, book))
        if "reingest_file" not in done:
            return call("reingest_file", file_name=file_name)

        outcome = done["reingest_file"].result
        summary = (f"Diagnosis: `{file_name}` ({cause}) broke these checks: {failing_ids}. "
                   f"I followed runbook `{runbook}` and wrote a fix proposal to the sandbox.")
        if isinstance(outcome, str) and "waiting for human approval" in outcome:
            return say(summary + " I asked to re-load the file: waiting for a human to approve.")
        if isinstance(outcome, str) and "declined" in outcome:
            return say(summary + f" The re-load of `{file_name}` was declined, so I did not retry. "
                                 "The proposal is in the sandbox for review.")
        if isinstance(outcome, dict) and outcome.get("ok"):
            q = outcome.get("quality", {})
            passing = f"{q.get('passed')}/{q.get('total')}"         # counted by the tool, never typed in code
            return say(summary + f" After approval I re-loaded it. Quality checks passing now: {passing}.")
        return say(summary + f" The re-load did not succeed: {outcome}")

    @staticmethod
    def _cause(target: dict[str, Any]) -> tuple[str, str]:
        """(cause in words, runbook name) from the ledger status or the profile numbers."""
        status = target.get("status", "")
        if status in ("corrupt", "empty", "schema_drift"):
            runbook = {"corrupt": "corrupt_file", "empty": "empty_file", "schema_drift": "schema_drift"}[status]
            return f"{status}: {target.get('reason', '')}", runbook
        if (target.get("actor1_country_null_share") or 0) > 0.95:
            return f"null spike: Actor1CountryCode is blank in {target['actor1_country_null_share']:.0%} of rows", "null_spike"
        return (f"duplicate flood: {target.get('rows_in_file')} rows but only {target.get('distinct_ids')} distinct ids",
                "duplicates")

    @staticmethod
    def _proposal(file_name: str, failing_ids: str, cause: str, evidence: Any, runbook: str, book: dict[str, Any]) -> str:
        if book.get("found"):
            steps = [ln.strip() for ln in book.get("text", "").splitlines() if re.match(r"\s*\d+\.\s", ln)][:6]
            fix = f"Follow `{book.get('path')}`:\n\n" + ("\n".join(steps) or "(see the runbook)")
        else:
            fix = (f"No runbook `{runbook}` yet (available: {book.get('available', [])}). Standard fix: re-load this file "
                   "from its clean source and rebuild silver and gold.")
        return (f"# Fix proposal: {file_name}\n\n**Failing checks:** {failing_ids}\n\n**Cause:** {cause}\n\n"
                f"**Evidence (inspect_file):** `{json.dumps(evidence, default=str)[:400]}`\n\n**Fix:** {fix}\n\n"
                "**Risk:** low. Only this file's rows are replaced, the load is idempotent, and the clean original "
                "was never modified.\n")
