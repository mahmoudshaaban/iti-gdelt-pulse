"""Look and feel, defined once: colours per domain, the lesson line, filter chips, headline cards, agent traces.

Why one file? If "Economy" is green on one page and orange on another, readers stop trusting the colours.
A dashboard is a small design system: decide each visual meaning once and reuse it everywhere.
"""
from __future__ import annotations

import html
import json
import os
import re
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from queries import Filters

# ----------------------------------------------------------------------------- public demo mode
# On the shared link (Streamlit Community Cloud) everyone uses ONE copy of the app. So there we switch off what
# costs money (live Claude) or changes shared data (the chaos lab). Set PULSE_PUBLIC_DEMO = "1" in the app's secrets.
# On your laptop the variable is not set and everything works.
PUBLIC_DEMO = os.environ.get("PULSE_PUBLIC_DEMO") == "1"
PUBLIC_NOTE = "Shared demo link: this part is switched off. Run the app on your laptop to try it (see README)."

# ----------------------------------------------------------------------------- colours (one meaning each)
# One fixed colour per domain, from a colour-blind-checked categorical palette. A colour follows the
# domain, never its rank, so filtering never repaints the bars that remain.
DOMAIN_COLORS: dict[str, str] = {
    "Politics": "#257de0",             # blue
    "Economy": "#008a17",              # green
    "Technology": "#6a4ce2",           # violet
    "Security & Conflict": "#ec4647",  # red
    "Health": "#00b894",               # aqua
    "Environment": "#f2a600",          # yellow
    "Society": "#ee7fac",              # magenta
    "Unclassified": "#9e9e9e",         # grey: "we could not tell"
}
NEUTRAL = "#9e9e9e"
SEQUENTIAL = "blues"                   # one hue, light -> dark, for magnitude (heatmaps)
TONE_SCALE = alt.Scale(domain=[-6, 0, 6], range=["#dc3c3d", "#efefef", "#257de0"], clamp=True)  # red = negative, blue = positive
RISK_COLORS = {"READ": "green", "WRITE": "orange", "EXTERNAL": "red"}   # Streamlit badge colours per tool risk


def domain_color(field: str = "domain", title: str | None = "Domain", legend: bool = True) -> alt.Color:
    """Altair colour encoding that always maps the same domain to the same colour."""
    return alt.Color(f"{field}:N", title=title, legend=alt.Legend(orient="bottom") if legend else None,
                     scale=alt.Scale(domain=list(DOMAIN_COLORS), range=list(DOMAIN_COLORS.values())))


def domain_rgb(domain: str) -> list[int]:
    """The same colour as [r, g, b] for pydeck maps."""
    h = DOMAIN_COLORS.get(domain, NEUTRAL).lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


# ----------------------------------------------------------------------------- page furniture
def lesson(concept: str, text: str) -> None:
    """One line at the top of each page that links what you see to a concept from the lecture."""
    st.caption(f":blue-badge[{concept}] {text}")


def chips(f: Filters, names: dict[str, str] | None = None) -> None:
    """Show the active filters as small badges, so a screenshot always says what it is showing."""
    names = names or {}
    parts = []
    parts.append("World" if not f.regions else ", ".join(f.regions))
    if f.countries:
        parts.append(", ".join(names.get(c, c) for c in f.countries))
    if f.domains:
        parts.append(", ".join(f.domains))
    if f.start and f.end:
        parts.append(f"{f.start:%d %b} to {f.end:%d %b %Y}")
    if f.keyword.strip():
        parts.append(f'"{f.keyword.strip()}"')
    if f.sources:
        parts.append(f"{len(f.sources)} source(s)")
    if f.tone != (-30.0, 30.0):
        parts.append(f"tone {f.tone[0]:+.0f} to {f.tone[1]:+.0f}")
    st.markdown(" ".join(f":gray-badge[{md_escape(p).replace(']', ')')}]" for p in parts))


def empty(what: str = "articles") -> None:
    st.info(f"No {what} match the current filters. Widen the date range, choose World, or press Reset filters.")


# ----------------------------------------------------------------------------- text helpers
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>()#+!|~$])")


def md_escape(text: str) -> str:
    """Escape Markdown so a headline like `*BREAKING* [video]` shows as text, not formatting."""
    return _MD_SPECIAL.sub(r"\\\1", str(text))


def clean_title(title: Any, url: Any = "") -> str:
    """GKG titles contain HTML entities (&amp; &#39;). Fall back to the URL when there is no title."""
    if isinstance(title, str) and title.strip():
        return html.unescape(title).strip()
    return str(url or "(no title)")


def safe_url(url: Any) -> str:
    """Only link to http(s) addresses: a `javascript:` link from a bad feed must never become clickable."""
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else ""


def tone_word(tone: float | None) -> str:
    if tone is None or pd.isna(tone):
        return "tone n/a"
    return f"tone {tone:+.1f}" + (" (negative)" if tone < -2 else " (positive)" if tone > 2 else "")


def headline_cards(df: pd.DataFrame) -> None:
    """Headlines as readable cards: clickable title, then source, time, domain, country and tone."""
    for row in df.itertuples():
        title, url = clean_title(row.title, row.url), safe_url(row.url)
        link = f"[{md_escape(title)}]({url})" if url else md_escape(title)
        color = DOMAIN_COLORS.get(row.primary_domain, NEUTRAL)
        meta = " · ".join(str(x) for x in [row.source_name, f"{pd.Timestamp(row.published_at):%d %b %H:%M}",
                                           row.country_name if isinstance(row.country_name, str) else "",
                                           tone_word(row.tone)] if x)
        st.markdown(f"**{link}**  \n<span style='color:{color}'>&#9632;</span> {md_escape(row.primary_domain)} · "
                    f"<span style='color:#666'>{md_escape(meta)}</span>", unsafe_allow_html=True)


def headline_table(df: pd.DataFrame) -> None:
    """Headlines as a sortable table. The link column shows the site name and opens the article."""
    view = pd.DataFrame({
        "published": pd.to_datetime(df.published_at),
        "headline": [clean_title(t, u) for t, u in zip(df.title, df.url, strict=True)],
        "domain": df.primary_domain,
        "country": df.country_name,
        "source": df.source_name,
        "tone": df.tone.round(1),
        "link": [safe_url(u) or None for u in df.url],
    })
    st.dataframe(view, hide_index=True, width="stretch", height=420, column_config={
        "published": st.column_config.DatetimeColumn(format="DD MMM HH:mm"),
        "headline": st.column_config.TextColumn(width="large"),
        "tone": st.column_config.NumberColumn(help="GDELT tone: below 0 negative, above 0 positive", format="%+.1f"),
        "link": st.column_config.LinkColumn(display_text=r"https?://(?:www\.)?([^/]+)"),
    })


# ----------------------------------------------------------------------------- agent traces
def show_trace(trace: Any) -> None:
    """Show an agent run with nothing hidden: answer, every tool call with its risk level, the SQL and the sources."""
    st.markdown(trace.answer or "_(no answer)_")
    citations = list(dict.fromkeys(getattr(trace, "citations", []) or []))   # de-duplicate, keep order
    if citations:
        with st.expander(f"Sources the answer is based on ({len(citations)})"):
            for url in citations[:30]:
                st.markdown(f"- [{md_escape(url[:110])}]({url})" if safe_url(url) else f"- {md_escape(url)}")
    tools = [s for s in trace.steps if s.get("kind") == "tool"]
    with st.expander(f"Agent trace: {len(tools)} tool calls · {trace.llm}"):
        st.caption("READ = no side effects · WRITE = local and reversible · EXTERNAL = needs a human to approve")
        for i, s in enumerate(trace.steps, 1):
            if s.get("kind") == "model":
                calls = ", ".join(s.get("calls") or []) or "final answer"
                st.markdown(f"**{i}. model** decides: {md_escape(calls)}")
            elif s.get("kind") == "tool":
                risk = str(s.get("risk", "?"))
                st.markdown(f"**{i}. tool** `{s.get('name')}` :{RISK_COLORS.get(risk, 'gray')}-badge[{risk}] "
                            f":gray-badge[{s.get('status', '')}]")
                st.code(json.dumps(s.get("input", {}), ensure_ascii=False, default=str)[:800], language="json")
        for q in getattr(trace, "sql", []) or []:
            st.code(q, language="sql")


# ----------------------------------------------------------------------------- diagrams
# Mermaid turns a few lines of text into a diagram (flowcharts, sequence, ER and state diagrams). The text lives in
# the code, so a diagram is reviewed and diffed like code. Streamlit has no Mermaid widget, so we load mermaid.js
# from a CDN inside a small HTML frame (st.iframe). Offline (no CDN), the frame shows the source text instead.
MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs"
MERMAID_THEME = {                      # white background, ITI red lines and borders, light red boxes
    "background": "#ffffff", "primaryColor": "#fdf0f0", "primaryBorderColor": "#C3272E", "primaryTextColor": "#1f1f1f",
    "lineColor": "#C3272E", "secondaryColor": "#f5f7fa", "tertiaryColor": "#ffffff", "fontFamily": "Helvetica, Arial",
    "fontSize": "14px", "actorBorder": "#C3272E", "actorBkg": "#fdf0f0", "signalColor": "#333333",
    "noteBkgColor": "#fff8e1", "noteBorderColor": "#f2a600",
}


def mermaid(code: str, height: int = 360, source: bool = True) -> None:
    """Draw a Mermaid diagram, with an expander that shows its source (students learn the syntax from it)."""
    natural = {"useMaxWidth": False}                   # natural size; the CSS below shrinks it to fit the frame
    config = json.dumps({"startOnLoad": False, "theme": "base", "themeVariables": MERMAID_THEME, "securityLevel": "strict",
                         "flowchart": natural, "sequence": natural, "er": natural, "state": natural})
    page = f"""
<style>body {{ margin: 0; }} #box svg {{ max-width: 100%; max-height: {height - 16}px; height: auto; }}</style>
<div id="box" style="background:#fff;display:flex;justify-content:center"><pre class="mermaid">{html.escape(code)}</pre></div>
<pre id="fallback" style="display:none;font-size:12px;color:#555;white-space:pre-wrap">{html.escape(code)}</pre>
<script type="module">
  try {{
    const {{ default: mm }} = await import("{MERMAID_CDN}");
    // Wait until the frame is laid out: text measured in a hidden frame comes out tiny.
    while (document.body.clientWidth === 0) {{ await new Promise((r) => setTimeout(r, 50)); }}
    mm.initialize({config});
    await mm.run({{ querySelector: ".mermaid" }});
  }} catch (err) {{                                   // no network or a syntax error: show the text, never a blank box
    document.getElementById("box").style.display = "none";
    document.getElementById("fallback").style.display = "block";
  }}
</script>"""
    st.iframe(page, height=height)                     # our own HTML (never user input), so an iframe is safe
    if source:
        with st.expander("Diagram source (Mermaid)"):
            st.code(code.strip(), language="text")
