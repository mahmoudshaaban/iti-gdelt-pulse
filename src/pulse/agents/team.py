"""The three agents of GDELT Pulse and their tools.

    analyst       answers questions about news articles and events: read-only, cites every source
    pipeline-ops  diagnoses a broken load, follows a runbook, asks a human before re-loading a file
    briefing      a supervisor: delegates questions to the analyst and writes the daily news radar

An agent = a briefing (system prompt) + tools + a turn budget. The briefings live in
5-agents/prompts/<agent>.md, so people can review and change them like any other document, without
touching code. The same agents run on DuckDB and on Databricks: only the `Context` changes.
"""
from __future__ import annotations

import html
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pulse.agents.guardrails import check_output
from pulse.agents.harness import EXTERNAL, LLM, READ, WRITE, Agent, Tool, Trace, guard_sql, run_agent
from pulse.core.config import FOCUS_REGION, PROMPTS_DIR, RUNBOOKS_DIR
from pulse.core.gdelt import EVENT_COLUMNS, feed_of
from pulse.core.warehouse import Warehouse
from pulse.semantics import ontology


@dataclass
class Context:
    """What tools are allowed to touch. Built once per run by run.py, app.py or a Databricks notebook."""

    wh: Warehouse                                   # READ-ONLY connection for agents
    sandbox: Path                                   # the only folder agents can write to
    file_dirs: list[Path]                           # where raw files live (faults first), each with events/ and gkg/
    reingest: Callable[[str], dict[str, Any]]       # how to re-load one file (engine-specific)
    make_llm: Callable[[str], LLM]                  # builds the model for a (sub-)agent by name
    approve: Callable[[str, dict[str, Any]], bool | None] = field(default=lambda tool, args: False)  # safe default
    # The app's edition (3-semantics/editions.yaml) as a condition on gold.fct_articles `a`, e.g. "a.in_focus".
    # search_news and get_data_window apply it; run_sql (free SQL) reads every row. "TRUE" = the whole warehouse.
    articles_where: str = "TRUE"


def load_prompt(agent_name: str) -> str:
    """Read 5-agents/prompts/<agent>.md. Prompts are files: reviewed in pull requests, diffed, versioned.

    The only substitution is {focus_region}, so changing FOCUS_REGION in config.py changes every prompt.
    """
    text = (PROMPTS_DIR / f"{agent_name}.md").read_text(encoding="utf-8")
    return text.replace("{focus_region}", FOCUS_REGION)


def safe_name(name: str) -> str:
    """Accept a bare file or runbook name only. A model must never be able to say '../../etc/passwd'."""
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"give a bare name, not a path: {name!r}")
    return name


def clean_title(title: Any) -> str:
    """GDELT titles keep HTML entities (&#x2013; is an en dash). Show people the real characters."""
    return html.unescape(str(title or "")).strip()


# ============================================================================ analyst
# search_news is a FIXED query: the user's words travel as bound parameters (?), never as SQL text.
# Each filter is "switched off" when its parameter is an empty string, so one query serves every combination.
SEARCH_FILTERS = """
FROM gold.fct_articles a
WHERE {scope}
  AND (? = '' OR a.title ILIKE '%' || ? || '%')
  AND (? = '' OR a.article_id IN (SELECT d.article_id FROM gold.bridge_article_domain d WHERE d.domain = ?))
  AND (? = '' OR a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b
                                  JOIN gold.dim_country c ON c.country_fips = b.country_fips WHERE c.region = ?))
  AND (? = '' OR a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b WHERE b.country_fips = ?))
  AND a.published_date > (SELECT MAX(published_date) FROM gold.fct_articles) - CAST(? AS INTEGER)
"""
# Order: articles MAINLY about the requested place first (their primary country is that country, or in that region),
# then newest. Without a place filter nothing matches the first rule, so the order is simply "latest first".
# The rank is computed in SELECT (as about_place), not inside ORDER BY: Spark allows an IN (subquery) in a
# projection but not in a sort, and DuckDB accepts both. Portable SQL runs on both engines unchanged.
SEARCH_HEADLINES = ("""SELECT a.published_date, a.source_name, a.title, a.url, a.primary_domain, ROUND(a.tone, 1) AS tone,
       (a.primary_country_fips = ?
        OR a.primary_country_fips IN (SELECT c.country_fips FROM gold.dim_country c WHERE c.region = ?)) AS about_place"""
                    + SEARCH_FILTERS
                    + """ORDER BY about_place DESC, a.published_at DESC, a.article_id
LIMIT ?""")
SEARCH_COUNT = "SELECT COUNT(DISTINCT a.article_id) AS article_count" + SEARCH_FILTERS


def query_bound(wh: Warehouse, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    """Run SQL with bound parameters: the values travel as data, never as SQL text.

    DuckDB and Spark (SparkWarehouse.query_bound) bind `?` natively. Only an engine without a bind API falls back
    to inlining, escaping both quotes and backslashes (in Spark SQL a backslash escapes the next quote).
    """
    con = getattr(wh, "con", None)
    if getattr(wh, "name", "") == "duckdb" and con is not None:
        cur = con.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
    if hasattr(wh, "query_bound"):
        return list(wh.query_bound(sql, params))
    parts = sql.split("?")
    literal = [str(p) if isinstance(p, int) else "'" + str(p).replace("\\", "\\\\").replace("'", "''") + "'"
               for p in params]
    return wh.query("".join(part + (literal[i] if i < len(literal) else "") for i, part in enumerate(parts)))


def resolve_country(text: str) -> tuple[str, str]:
    """Country name or FIPS code -> (fips, name), using the semantic layer. Raise if unknown."""
    t = text.strip().lower()
    for fips, name, _region in ontology.country_rows():
        if t in (fips.lower(), name.lower()):
            return fips, name
    raise ValueError(f"unknown country {text!r}: use a country name from 3-semantics/regions.yaml")


def analyst_tools(ctx: Context) -> list[Tool]:
    def lookup_ontology(term: str, trace: Trace) -> Any:
        return ontology.lookup(term)

    def list_tables(trace: Trace) -> Any:
        return ctx.wh.query(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'gold' ORDER BY table_name, ordinal_position"
        )

    def run_sql(sql: str, trace: Trace) -> Any:
        safe = guard_sql(sql)                       # raises -> the model gets an is_error result and can fix it
        rows = ctx.wh.query(safe)
        trace.sql.append(sql)
        for r in rows:                              # collect citations automatically, from the data itself
            if "title" in r:
                r["title"] = clean_title(r["title"])
            trace.cite(r.get("url") or r.get("source_url"), r.get("title", ""), r.get("source_name", ""),
                       r.get("published_date") or r.get("event_date", ""))
        return rows

    def search_news(keyword: str = "", domain: str = "", region: str = "", country: str = "", days: str = "",
                    trace: Trace | None = None) -> Any:
        # 1. Validate: every filter except the keyword must be a value the semantic layer knows.
        #    A wrong value becomes a helpful error the model can fix ("did you mean...").
        keyword = keyword.strip()[:60]
        if domain and domain not in ontology.domain_names():
            raise ValueError(f"unknown domain {domain!r}; choose one of {ontology.domain_names()}")
        if region and region not in ontology.region_names():
            raise ValueError(f"unknown region {region!r}; choose one of {ontology.region_names()}")
        fips, country_name = resolve_country(country) if country else ("", "")
        n_days = min(max(int(days), 1), 31) if days.strip() else 31      # the window ends at the LATEST date in data
        # 2. Bind: the same five filters, in the order of the ? marks in SEARCH_FILTERS.
        params: list[Any] = [keyword, keyword, domain, domain, region, region, fips, fips, n_days]
        # {scope} = the edition's condition, from our own editions.yaml (never from the model or the user)
        headlines = query_bound(ctx.wh, SEARCH_HEADLINES.replace("{scope}", ctx.articles_where),
                                [fips, region] + params + [10])                       # ? marks in text order
        total = query_bound(ctx.wh, SEARCH_COUNT.replace("{scope}", ctx.articles_where), params)[0]["article_count"]
        for h in headlines:
            h["title"] = clean_title(h["title"])
            if trace is not None:
                trace.cite(h["url"], h["title"], h["source_name"], h["published_date"])
        if trace is not None:
            trace.sql.append(f"search_news(keyword={keyword!r}, domain={domain!r}, region={region!r}, "
                             f"country={country_name!r}, days={n_days})  -- fixed query, bound parameters")
        return {"filters": {"keyword": keyword, "domain": domain, "region": region, "country": country_name,
                            "days": n_days},
                "article_count": total, "headlines": headlines}

    return [
        Tool("lookup_ontology", "Look up a business word in the GDELT Pulse semantic layer: returns matching metrics with "
             "their SQL formula, news domains, regions and countries (with FIPS code), CAMEO event types with codes, and "
             "the caveat. Use it before writing SQL, for every metric, domain or event word in the question.",
             {"term": "One word or short phrase, e.g. 'tone', 'technology', 'protest', 'article count', 'Egypt'."},
             READ, lookup_ontology),
        Tool("list_tables", "List the gold tables and their columns. Use it when you are unsure of a table or column name.",
             {}, READ, list_tables),
        Tool("run_sql", "Run ONE read-only SELECT on gold.* tables (max 200 rows). Use it for every number you report "
             "(counts, tone, shares, rankings). Rows with a url or source_url column are recorded as citations.",
             {"sql": "A single SELECT on gold tables, using the metric formulas from lookup_ontology."}, READ, run_sql),
        Tool("search_news", "Find news headlines (title, url, outlet, date, domain, tone) with optional filters, plus how "
             "many articles match. Articles mainly about the requested place first, then newest. "
             "Use it for 'latest news', 'headlines', 'what is the news about X' questions, "
             "and to fetch article evidence behind a number. Safe for free text: the keyword is a bound parameter. "
             "Use an empty string for any filter you do not need.",
             {"keyword": "Word or phrase to find in article titles, e.g. 'Suez'; '' for none.",
              "domain": "One of Politics, Economy, Technology, Security & Conflict, Health, Environment, Society; '' for all.",
              "region": "A world region, e.g. 'Middle East & North Africa', 'Europe & Central Asia'; '' for the world.",
              "country": "A country name or FIPS code, e.g. 'Egypt' or 'EG'; '' for all countries.",
              "days": "Only the last N days of the data window, e.g. '1'; '' for the whole window."},
             READ, search_news),
    ]


def analyst(ctx: Context) -> Agent:
    return Agent("analyst", load_prompt("analyst"), analyst_tools(ctx), max_turns=8)


# ============================================================================ pipeline-ops
def find_raw_file(ctx: Context, file_name: str) -> Path | None:
    """Find a bare file name in <dir>/<feed>/ for each raw folder (faults first, so the broken copy wins)."""
    feed = feed_of(safe_name(file_name)).name              # raises for a name that is not a GDELT file
    for d in ctx.file_dirs:
        for candidate in (d / feed / file_name, d / file_name):   # d/file_name: older flat layouts
            if candidate.exists():
                return candidate
    return None


def ops_tools(ctx: Context) -> list[Tool]:
    def get_quality_results(trace: Trace) -> Any:
        # Counts come from the results table, never from a number typed in code: contracts grow over time.
        totals = ctx.wh.query("SELECT COUNT(*) AS total, SUM(CASE WHEN passed THEN 1 ELSE 0 END) AS passed "
                              "FROM meta.dq_results")[0]
        failing = ctx.wh.query("SELECT id, layer, severity, bad, description, remedy FROM meta.dq_results "
                               "WHERE NOT passed ORDER BY severity, id")
        return {"total": int(totals["total"] or 0), "passed": int(totals["passed"] or 0), "failing": failing}

    def get_ingest_log(trace: Trace) -> Any:
        return ctx.wh.query("SELECT file, feed, status, rows_loaded, reason FROM meta.ingest_log "
                            "WHERE status <> 'loaded' ORDER BY file")

    def profile_files(trace: Trace) -> Any:
        # Per loaded file, both feeds: rows vs distinct record ids (a duplicate flood repeats rows) and,
        # for events, the share of rows with no Actor1 country (a null spike blanks a column).
        return ctx.wh.query(
            """SELECT * FROM (
                   SELECT 'events' AS feed, _source_file AS file, COUNT(*) AS rows_in_file,
                          COUNT(DISTINCT GlobalEventID) AS distinct_ids,
                          ROUND(AVG(CASE WHEN COALESCE(Actor1CountryCode, '') = '' THEN 1.0 ELSE 0.0 END), 2)
                              AS actor1_country_null_share
                   FROM bronze.events GROUP BY _source_file
                   UNION ALL
                   SELECT 'gkg' AS feed, _source_file AS file, COUNT(*) AS rows_in_file,
                          COUNT(DISTINCT GKGRECORDID) AS distinct_ids, NULL AS actor1_country_null_share
                   FROM bronze.gkg GROUP BY _source_file) p
               WHERE rows_in_file > 1.5 * distinct_ids OR actor1_country_null_share > 0.95
               ORDER BY file"""
        )

    def inspect_file(file_name: str, trace: Trace) -> Any:
        path = find_raw_file(ctx, file_name)
        if path is None:
            return {"file": file_name, "found": False}
        feed = feed_of(file_name)
        info: dict[str, Any] = {"file": file_name, "feed": feed.name, "found_in": f"{path.parent.parent.name}/{path.parent.name}",
                                "size_bytes": path.stat().st_size, "expected_columns": len(feed.columns)}
        try:
            with zipfile.ZipFile(path) as zf:
                lines = [ln for ln in zf.read(zf.namelist()[0]).decode("utf-8", errors="replace").splitlines() if ln.strip()]
        except (zipfile.BadZipFile, IndexError) as err:
            return info | {"opens": False, "error": str(err)}
        rows = [ln.split("\t") for ln in lines]
        info |= {"opens": True, "rows": len(rows), "column_counts": sorted({len(r) for r in rows}),
                 "distinct_ids": len({r[0] for r in rows}), "first_row_preview": lines[0][:200] if lines else ""}
        if feed.name == "events" and rows:
            idx = EVENT_COLUMNS.index("Actor1CountryCode")
            blank = sum(1 for r in rows if len(r) <= idx or not r[idx])
            info["actor1_country_null_share"] = round(blank / len(rows), 2)
        return info

    def read_runbook(name: str, trace: Trace) -> Any:
        safe_name(name)
        path = RUNBOOKS_DIR / f"{name.removesuffix('.md')}.md"
        if not path.exists():
            available = sorted(p.stem for p in RUNBOOKS_DIR.glob("*.md")) if RUNBOOKS_DIR.exists() else []
            return {"name": name, "found": False, "available": available}
        return {"name": name, "found": True, "path": f"8-ops/runbooks/{path.name}", "text": path.read_text(encoding="utf-8")}

    def write_fix_proposal(file_name: str, markdown: str, trace: Trace) -> Any:
        ctx.sandbox.mkdir(parents=True, exist_ok=True)
        out = ctx.sandbox / f"fix-{Path(safe_name(file_name)).stem}.md"   # WRITE: sandbox only, always reversible
        # The file leaves the agent's hands, so it gets the same output guardrail as the final answer.
        safe, _ = check_output(markdown, sources=trace.citations if trace else ())
        out.write_text(safe, encoding="utf-8")
        return {"written": str(out.name)}

    def reingest_file(file_name: str, trace: Trace) -> Any:
        return ctx.reingest(safe_name(file_name))

    return [
        Tool("get_quality_results", "Return how many data quality checks pass, out of how many, and list the failing ones "
             "with severity and remedy (the remedy names the runbook). Start every diagnosis here.",
             {}, READ, get_quality_results),
        Tool("get_ingest_log", "List raw files (both feeds) that did not load cleanly: corrupt, empty or schema_drift, with "
             "the reason. Use it right after get_quality_results.", {}, READ, get_ingest_log),
        Tool("profile_files", "Find loaded files with a duplicate flood or a null spike, for bronze.events and bronze.gkg. "
             "Use it when checks warn but get_ingest_log shows no failed file.", {}, READ, profile_files),
        Tool("inspect_file", "Open one raw GDELT file and report where it was found, whether it opens, rows, column counts "
             "vs expected, distinct ids and (events) the Actor1 country null share. Use it to confirm a cause with evidence.",
             {"file_name": "Bare file name only, e.g. 20261220180000.export.CSV.zip"}, READ, inspect_file),
        Tool("read_runbook", "Read the team's runbook for a failure type (8-ops/runbooks/<name>.md). Use it before writing "
             "a fix proposal, so the fix follows the agreed procedure.",
             {"name": "Runbook name, e.g. corrupt_file, schema_drift, duplicates, null_spike, empty_file, "
                      "prompt_injection."}, READ, read_runbook),
        Tool("write_fix_proposal", "Save a short markdown fix proposal (cause, evidence, fix, risk) to the sandbox folder.",
             {"file_name": "The affected file name.", "markdown": "The proposal text in markdown."}, WRITE, write_fix_proposal),
        Tool("reingest_file", "Re-load one file from its clean source and rebuild silver/gold, then re-run the checks. "
             "Changes the real system: needs human approval.", {"file_name": "The bare file name to re-load."},
             EXTERNAL, reingest_file),
    ]


def pipeline_ops(ctx: Context) -> Agent:
    return Agent("pipeline-ops", load_prompt("pipeline-ops"), ops_tools(ctx), max_turns=10)


# ============================================================================ briefing (supervisor)
def briefing_tools(ctx: Context) -> list[Tool]:
    def get_data_window(trace: Trace | None = None) -> Any:
        # The briefing is dated by the DATA, not by the calendar: sample data can be days or weeks old.
        row = ctx.wh.query("SELECT MIN(published_date) AS first_date, MAX(published_date) AS latest_date, "
                           f"COUNT(*) AS articles FROM gold.fct_articles a WHERE {ctx.articles_where}")[0]
        return {k: str(v) for k, v in row.items()}

    def ask_analyst(question: str, trace: Trace) -> Any:
        sub = run_agent(analyst(ctx), question, ctx.make_llm("analyst"), ctx.approve)   # a separate, fresh run
        trace.sql.extend(sub.sql)
        trace.input_tokens += sub.input_tokens            # the cost card counts the delegated run too:
        trace.output_tokens += sub.output_tokens          # the supervisor pays for its analysts
        for s in sub.sources:
            trace.cite(s["url"], s["title"], s["source"], s["date"])
        return {"answer": sub.answer, "sources": sub.sources[:5]}

    def save_briefing(markdown: str, date: str = "", trace: Trace | None = None) -> Any:
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):           # the date becomes part of a file name
            raise ValueError("date must look like 2026-12-20")
        day = date or get_data_window(trace)["latest_date"]                # no date given: ask the data, not the clock
        ctx.sandbox.mkdir(parents=True, exist_ok=True)
        out = ctx.sandbox / f"briefing-{day}.md"
        # The file leaves the agent's hands, so it gets the same output guardrail as the final answer.
        safe, _ = check_output(markdown, sources=trace.citations if trace else ())
        out.write_text(safe, encoding="utf-8")
        return {"written": out.name}

    return [
        Tool("get_data_window", "Return the first and latest publication date in the data and the number of articles. "
             "Call it first: date the briefing with latest_date, never with today's date.", {}, READ, get_data_window),
        Tool("ask_analyst", "Delegate ONE self-contained question to the analyst agent; returns its answer and sources. "
             "The analyst sees only this question, so name the region or country and the domain.",
             {"question": "A complete question, e.g. 'What is the latest Technology news in the Middle East & North Africa?'"},
             READ, ask_analyst),
        Tool("save_briefing", "Save the finished briefing (markdown) to the sandbox folder as briefing-<date>.md.",
             {"markdown": "The full briefing text.", "date": "The data's latest date, YYYY-MM-DD (from get_data_window)."},
             WRITE, save_briefing),
    ]


def briefing(ctx: Context) -> Agent:
    return Agent("briefing", load_prompt("briefing"), briefing_tools(ctx), max_turns=16)


AGENTS: dict[str, Callable[[Context], Agent]] = {"analyst": analyst, "pipeline-ops": pipeline_ops, "briefing": briefing}
