"""Node graphs for the app: the news knowledge graph and the ontology graph share these helpers.

A graph is two lists:
  nodes  {"id", "name" (the label), "value" (the size measure), "category" (index of the kind), "tooltip" ...}
  links  {"source" (a node id), "target", "value" (the weight)}
ECharts lays them out with a force simulation: linked nodes pull together, all nodes push apart, so clusters
(topics that are covered together) appear by themselves.

The news knowledge graph is built in SQL, from the gold tables:
  ontology class  -> node kind       Domain, Subtopic, Country, Person, Organisation, Source (outlet)
  relationship    -> edge            two nodes are linked when the SAME articles mention both (co-occurrence)
Every article "belongs" to a few nodes (its domains, subtopics, countries, people, organisations and its outlet);
counting the articles two nodes share gives the edge weight.
"""
from __future__ import annotations

import html
import math
from typing import Any

import pandas as pd

import charts
import prefs
import queries
from queries import Filters

# Node kinds, in legend order, with their colour (from the shared palette) and how many nodes of each kind we keep.
# The quotas keep the full graph near 100 nodes: enough to see structure, few enough to read the labels.
KINDS = ["domain", "subtopic", "country", "person", "organization", "outlet"]
KIND_COLORS = {"domain": charts.PALETTE[0], "subtopic": charts.PALETTE[3], "country": charts.PALETTE[1],
               "person": charts.PALETTE[4], "organization": charts.PALETTE[2], "outlet": charts.PALETTE[7]}
QUOTA = {"domain": 8, "subtopic": 22, "country": 20, "person": 20, "organization": 16, "outlet": 12}
FOCUS_QUOTA = {"domain": 8, "subtopic": 12, "country": 12, "person": 12, "organization": 10, "outlet": 8}
MAX_LINKS = 170            # most associated edges kept for the drawing (plus the strongest edge of every node)

# Which article belongs to which node: one SELECT per node kind, all reading the filtered articles `fa`.
# persons and organizations are ';'-separated lists in gold.fct_articles: unnest() makes one row per name.
MEMBERS = """
m AS (
    SELECT DISTINCT article_id, kind, key FROM (
        SELECT article_id, 'domain' AS kind, domain AS key
          FROM gold.bridge_article_domain WHERE article_id IN (SELECT article_id FROM fa)
        UNION ALL
        SELECT article_id, 'subtopic', domain || ' / ' || subtopic
          FROM gold.bridge_article_subtopic WHERE article_id IN (SELECT article_id FROM fa)
        UNION ALL
        SELECT article_id, 'country', country_fips
          FROM gold.bridge_article_country WHERE article_id IN (SELECT article_id FROM fa)
        UNION ALL
        SELECT article_id, 'person', trim(p) FROM fa, unnest(string_split(coalesce(persons, ''), ';')) AS u(p)
        UNION ALL
        SELECT article_id, 'organization', trim(o) FROM fa, unnest(string_split(coalesce(organizations, ''), ';')) AS u(o)
        UNION ALL
        SELECT article_id, 'outlet', source_name FROM fa
    ) WHERE key IS NOT NULL AND key <> ''
)"""


def node_id(kind: str, key: str) -> str:
    """'person:donald trump': unique across kinds (the country 'United States' and the organisation are two nodes)."""
    return f"{kind}:{key}"


def split_id(nid: str) -> tuple[str, str]:
    kind, _, key = nid.partition(":")
    return kind, key


def _scope(focus: str | None, hops: int) -> tuple[str, list[Any]]:
    """The articles the graph is drawn from: all filtered articles, or only those around the focus node.

    1 hop  = articles that mention the focus node, so every other node is a direct neighbour.
    2 hops = also the articles of its 8 strongest neighbours, so the neighbours' neighbours appear too.
    """
    if not focus:
        return "s AS (SELECT DISTINCT article_id FROM m)", []
    kind, key = split_id(focus)
    one = "SELECT article_id FROM m WHERE kind = ? AND key = ?"
    if hops < 2:
        return f"s AS ({one})", [kind, key]
    near = f"""SELECT kind, key FROM m WHERE article_id IN ({one}) AND NOT (kind = ? AND key = ?)
               GROUP BY ALL ORDER BY COUNT(*) DESC, key LIMIT 8"""
    return (f"s AS ({one} UNION SELECT article_id FROM m WHERE (kind, key) IN ({near}))",
            [kind, key] * 3)


def _quota_sql(quota: dict[str, int]) -> str:
    """CASE expression that gives each kind its node quota (only constants from QUOTA, never user text)."""
    return "CASE kind " + " ".join(f"WHEN '{k}' THEN {int(n)}" for k, n in quota.items()) + " ELSE 0 END"


def build(f: Filters, focus: str | None = None, hops: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Nodes and edges of the knowledge graph for the current filters (optionally an ego network around `focus`).

    nodes: kind, key, articles, tone, headline, url   edges: kind_a, key_a, kind_b, key_b, weight
    """
    scope, scope_params = _scope(focus, hops)
    quota = FOCUS_QUOTA if focus else QUOTA
    fkind, fkey = split_id(focus) if focus else ("", "")
    # top: the biggest nodes of each kind inside the scope (the focus node always stays in).
    cte = f""", {MEMBERS.strip()}, {scope},
    ms AS (SELECT m.* FROM m JOIN s USING (article_id)),
    top AS (SELECT kind, key, COUNT(*) AS articles FROM ms GROUP BY kind, key
            QUALIFY ROW_NUMBER() OVER (PARTITION BY kind ORDER BY (kind = ? AND key = ?) DESC, COUNT(*) DESC, key)
                    <= {_quota_sql(quota)}),
    mt AS (SELECT ms.* FROM ms JOIN top USING (kind, key))
    """
    params = [*scope_params, fkind, fkey]
    nodes = queries.articles(f, cte + """
        SELECT mt.kind, mt.key, COUNT(*) AS articles, AVG(fa.tone) AS tone,
               arg_max(fa.title, fa.published_at) AS headline, arg_max(fa.url, fa.published_at) AS url
        FROM mt JOIN fa USING (article_id) GROUP BY ALL ORDER BY articles DESC""", extra=tuple(params))
    edges = queries.articles(f, cte + """
        SELECT a.kind AS kind_a, a.key AS key_a, b.kind AS kind_b, b.key AS key_b, COUNT(*) AS weight
        FROM mt a JOIN mt b ON a.article_id = b.article_id AND (a.kind, a.key) < (b.kind, b.key)
        GROUP BY ALL HAVING COUNT(*) >= 2 ORDER BY weight DESC""", extra=tuple(params))
    return nodes, _thin(nodes, edges)


def _thin(nodes: pd.DataFrame, edges: pd.DataFrame) -> pd.DataFrame:
    """Keep the graph readable: the MAX_LINKS most ASSOCIATED pairs, plus each node's strongest edge.

    Raw counts would keep only "Politics - everything" (big nodes share many articles with anyone). Association
    = shared / sqrt(articles_a * articles_b) (cosine similarity, 0..1) favours pairs that really go together, such as
    a person and their organisation. The edge width still shows the raw count of shared articles.
    """
    if edges.empty:
        return edges
    size = dict(zip(nodes.kind + ":" + nodes.key, nodes.articles, strict=True))
    edges = edges.assign(a=edges.kind_a + ":" + edges.key_a, b=edges.kind_b + ":" + edges.key_b)
    edges["association"] = edges.weight / (edges.a.map(size) * edges.b.map(size)) ** 0.5
    edges = edges.sort_values("association", ascending=False).reset_index(drop=True)
    keep = set(edges.index[:MAX_LINKS]) | set(edges.groupby("a").head(1).index) | set(edges.groupby("b").head(1).index)
    return edges.loc[sorted(keep)].drop(columns=["a", "b"])


def neighbours(f: Filters, nid: str, limit: int = 8) -> pd.DataFrame:
    """The nodes that share the most articles with `nid` (any kind, not only the ones drawn): kind, key, shared."""
    kind, key = split_id(nid)
    return queries.articles(f, f""", {MEMBERS.strip()}
        SELECT kind, key, COUNT(*) AS shared FROM m
        WHERE article_id IN (SELECT article_id FROM m WHERE kind = ? AND key = ?) AND NOT (kind = ? AND key = ?)
        GROUP BY ALL ORDER BY shared DESC, key LIMIT ?""", extra=(kind, key, kind, key, limit))


def stories(f: Filters, ids: list[str], limit: int = 8) -> pd.DataFrame:
    """The latest articles that mention ALL the given nodes (one node, or the two ends of an edge)."""
    where = " AND ".join("article_id IN (SELECT article_id FROM m WHERE kind = ? AND key = ?)" for _ in ids)
    params: list[Any] = [part for nid in ids for part in split_id(nid)]
    return queries.articles(f, f""", {MEMBERS.strip()}
        SELECT fa.*, c.country_name FROM fa LEFT JOIN gold.dim_country c ON c.country_fips = fa.primary_country_fips
        WHERE {where} ORDER BY published_at DESC LIMIT ?""", extra=(*params, limit))


def daily(f: Filters, nid: str) -> pd.DataFrame:
    """Articles per day for one node: the small trend line in the details panel."""
    kind, key = split_id(nid)
    return queries.articles(f, f""", {MEMBERS.strip()}
        SELECT CAST(fa.published_at AS DATE) AS day, COUNT(*) AS n FROM fa
        WHERE article_id IN (SELECT article_id FROM m WHERE kind = ? AND key = ?) GROUP BY 1 ORDER BY 1""",
        extra=(kind, key))


# ----------------------------------------------------------------------------- drawing
def size(value: float, biggest: float, lo: float = 8, hi: float = 46) -> float:
    """Node diameter: square root of the count, so the AREA grows with the number of articles (honest bubbles)."""
    return lo + (hi - lo) * math.sqrt(max(value, 0) / biggest) if biggest > 0 else lo


def tip(title: str, lines: list[str]) -> dict[str, str]:
    """An item tooltip from ready text: bold title, then one line each. Text is HTML-escaped and ECharts' template
    braces are removed, so a headline like '{breaking}' shows as plain text."""
    def clean(text: str) -> str:
        return html.escape(str(text)).replace("{", "(").replace("}", ")")
    body = "<br/>".join(clean(x) for x in lines if x)
    return {"formatter": f"<b>{clean(title)}</b><br/>{body}"}


def option(nodes: list[dict[str, Any]], links: list[dict[str, Any]], categories: list[dict[str, Any]],
           repulsion: int = 200, edge_length: tuple[int, int] = (40, 150), gravity: float = 0.18, **extra: Any) -> dict[str, Any]:
    """The ECharts option for a force-directed graph with a legend that toggles node kinds (categories)."""
    text = "#E6E6E6" if prefs.is_dark() else "#262730"          # labels in the theme's text colour (as charts.base)
    return charts.base(
        legend=[{"data": [c["name"] for c in categories], "top": 0, "type": "scroll"}],
        series=[{
            "type": "graph", "layout": "force", "roam": True, "draggable": True,
            "data": nodes, "links": links, "categories": categories,
            "force": {"repulsion": repulsion, "edgeLength": list(edge_length), "gravity": gravity, "friction": 0.2},
            "label": {"show": True, "position": "right", "fontSize": 11, "color": text, "textBorderWidth": 0},
            "labelLayout": {"hideOverlap": True},
            "lineStyle": {"color": "source", "opacity": 0.28, "curveness": 0.08},
            "emphasis": {"focus": "adjacency", "lineStyle": {"opacity": 0.9}},
            "scaleLimit": {"min": 0.3, "max": 4},
            "top": 60, "bottom": 20, "left": 20, "right": 90,
        }],
        **extra,
    )
