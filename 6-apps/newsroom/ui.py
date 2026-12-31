"""Look and feel, defined once: colours per domain, the lesson line, filter chips, news cards, agent traces, diagrams.

Why one file? If "Economy" is green on one page and orange on another, readers stop trusting the colours.
A dashboard is a small design system: decide each visual meaning once and reuse it everywhere.

Two rules every helper here follows:
- every word a reader sees goes through i18n (t, name, date), so the page reads the same in English, Arabic and German
- HTML never hardcodes a dark or light text colour: it uses `color: inherit`, `opacity` and transparent greys
  (rgba(128,128,128,.25)), so the same card looks right on the light and on the dark theme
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

import i18n
import prefs
from i18n import t
from queries import Filters

# ----------------------------------------------------------------------------- public demo mode
# On the shared link (Streamlit Community Cloud) everyone uses ONE copy of the app. So there we switch off what
# costs money (live Claude) or changes shared data (the chaos lab). Set PULSE_PUBLIC_DEMO = "1" in the app's secrets.
# On your laptop the variable is not set and everything works.
PUBLIC_DEMO = os.environ.get("PULSE_PUBLIC_DEMO") == "1"


def __getattr__(attr: str) -> Any:
    """`ui.PUBLIC_NOTE` is read in the reader's language at the moment it is used (a constant would stay English).

    Python calls a module's __getattr__ only for names the module does not define, so this covers just PUBLIC_NOTE.
    """
    if attr == "PUBLIC_NOTE":
        return t("common.sidebar.public_note")
    raise AttributeError(attr)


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
ITI_RED = "#C3272E"                    # the brand colour: readable on white and on dark grey
QUIET_LINE = "rgba(128,128,128,.25)"   # a grey that is visible on both themes (half transparent)
SEQUENTIAL = "blues"                   # one hue, light -> dark, for magnitude (heatmaps)
TONE_SCALE = alt.Scale(domain=[-6, 0, 6], range=["#dc3c3d", "#efefef", "#257de0"], clamp=True)  # red = negative, blue = positive
RISK_COLORS = {"READ": "green", "WRITE": "orange", "EXTERNAL": "red"}   # Streamlit badge colours per tool risk


def label_expr(kind: str, values: list[str]) -> str:
    """A Vega expression that shows translated labels on an axis or legend, while the DATA keeps the English value.

    Why: the colour scale is keyed by the English domain name (so Economy stays green in every language);
    only the text printed next to the colour changes. Result looks like:
    datum.label === "Economy" ? "الاقتصاد" : (datum.label === "Health" ? "الصحة" : (datum.label))
    """
    expr = "datum.label"
    for value in values:
        shown = i18n.name(kind, value)
        if shown != value:                             # json.dumps quotes and escapes the text safely
            expr = f"datum.label === {json.dumps(value)} ? {json.dumps(shown)} : ({expr})"
    return expr


def domain_color(field: str = "domain", title: str | None = None, legend: bool = True) -> alt.Color:
    """Altair colour encoding that always maps the same domain to the same colour, with translated legend labels."""
    legend_spec = alt.Legend(orient="bottom", labelExpr=label_expr("domain", list(DOMAIN_COLORS))) if legend else None
    return alt.Color(f"{field}:N", title=title if title is not None else t("ui.domain"), legend=legend_spec,
                     scale=alt.Scale(domain=list(DOMAIN_COLORS), range=list(DOMAIN_COLORS.values())))


def domain_rgb(domain: str) -> list[int]:
    """The same colour as [r, g, b] for pydeck maps."""
    h = DOMAIN_COLORS.get(domain, NEUTRAL).lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def time_axis(style: str = "day") -> alt.Axis:
    """A time axis with month names in the reader's language ('28 Dec' / 'Dez' / 'ديسمبر').

    Vega would print English month names, so we give it our own list from common.yaml.
    style "day" -> '28 Dec', "month" -> 'Dec'.
    """
    months = json.dumps(i18n.tl("common.calendar.months"), ensure_ascii=False)
    month = f"{months}[month(datum.value)]"           # month() is 0-based in Vega, like our list
    return alt.Axis(labelExpr=month if style == "month" else f"date(datum.value) + ' ' + {month}")


# ----------------------------------------------------------------------------- names shown to readers
def country_label(fips: Any, english: Any = "") -> str:
    """A country's name in the reader's language (semantics.yaml), looked up by English name, then by FIPS code.

    name() gives its input back when there is no translation, so "unchanged" means "try the next way".
    """
    fips = fips if isinstance(fips, str) else ""      # a missing code arrives as NaN (a float): never show "nan"
    english = english if isinstance(english, str) and english else fips
    for key in (english, fips):
        if isinstance(key, str) and key:
            shown = i18n.name("country", key)
            if shown != key:
                return shown
    return english


def domain_label(domain: Any) -> str:
    return i18n.name("domain", str(domain)) if isinstance(domain, str) and domain else ""


# ----------------------------------------------------------------------------- page furniture
def lesson(concept: str, text: str) -> None:
    """One line at the top of each page that links what you see to a concept from the lecture."""
    st.caption(f":blue-badge[{concept}] {text}")


def chips(f: Filters, names: dict[str, str] | None = None) -> None:
    """Show the active filters as small badges, so a screenshot always says what it is showing."""
    names = names or {}
    parts = [t("common.words.world") if not f.regions else ", ".join(i18n.name("region", r) for r in f.regions)]
    if f.countries:
        parts.append(", ".join(names.get(c, country_label(c)) for c in f.countries))
    if f.domains:
        parts.append(", ".join(domain_label(d) for d in f.domains))
    if f.start and f.end:
        parts.append(t("ui.chips.period", start=i18n.date(f.start, "full"), end=i18n.date(f.end, "full")))
    if f.keyword.strip():
        parts.append(f'"{f.keyword.strip()}"')
    if f.sources:
        parts.append(t("ui.chips.sources", n=len(f.sources)))
    if f.tone != (-30.0, 30.0):
        parts.append(t("ui.chips.tone", lo=f"{f.tone[0]:+.0f}", hi=f"{f.tone[1]:+.0f}"))
    st.markdown(" ".join(f":gray-badge[{md_escape(i18n.bidi(p)).replace(']', ')')}]" for p in parts))


def empty(what: str = "articles") -> None:
    """A friendly 'nothing found' box that says how to get results back.

    `what` is an English word from the caller ("articles", "countries", "events", "trend data"); it is looked up
    in ui.what.* and shown as it is when there is no translation yet.
    """
    key = f"ui.what.{what.replace(' ', '_')}"
    word = t(key)
    st.info(t("common.words.empty", what=what if word == key else word), icon=":material/search_off:")


# ----------------------------------------------------------------------------- text helpers
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>()#+!|~$])")


def md_escape(text: str) -> str:
    """Escape Markdown so a headline like `*BREAKING* [video]` shows as text, not formatting."""
    return _MD_SPECIAL.sub(r"\\\1", str(text))


def clean_title(title: Any, url: Any = "") -> str:
    """GKG titles contain HTML entities (&amp; &#39;). Fall back to the URL when there is no title."""
    if isinstance(title, str) and title.strip():
        return html.unescape(title).strip()
    return str(url or t("ui.no_title"))


def safe_url(url: Any) -> str:
    """Only link to http(s) addresses: a `javascript:` link from a bad feed must never become clickable."""
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else ""


def tone_word(tone: float | None) -> str:
    """'tone -3.2 (negative)' in the reader's language. GDELT tone: below 0 negative, above 0 positive."""
    if tone is None or pd.isna(tone):
        return t("common.words.tone_na")
    text = t("common.words.tone", v=f"{tone:+.1f}")
    if tone < -2:
        return f"{text} ({t('common.words.negative')})"
    if tone > 2:
        return f"{text} ({t('common.words.positive')})"
    return text


def headline_cards(df: pd.DataFrame) -> None:
    """Headlines as readable cards: clickable title, then source, time, domain, country and tone."""
    for row in df.itertuples():
        title, url = clean_title(row.title, row.url), safe_url(row.url)
        link = f"[{md_escape(title)}]({url})" if url else md_escape(title)
        color = DOMAIN_COLORS.get(row.primary_domain, NEUTRAL)
        meta = " · ".join(str(x) for x in [row.source_name, i18n.date(row.published_at, "time"),
                                           country_label(getattr(row, "country_fips", ""), row.country_name),
                                           tone_word(row.tone)] if x)
        st.markdown(f"**{link}**  \n<span style='color:{color}'>&#9632;</span> {md_escape(domain_label(row.primary_domain))} · "
                    f"<span style='opacity:.7'>{md_escape(i18n.bidi(meta))}</span>", unsafe_allow_html=True)


# ----------------------------------------------------------------------------- the news feed
def _utc_now() -> pd.Timestamp:
    """The current time in UTC, without a time zone (GDELT times are UTC and stored without a zone)."""
    return pd.Timestamp.now(tz="UTC").tz_localize(None)


def when(ts: Any, latest: Any = None) -> str:
    """How old a story is, honestly: 'just now', '25 min ago', '5 h ago', and after a day the clock time '18:00 UTC'.

    The age is measured against the real clock, not against the newest article. GDELT publishes in batches
    (every 15 minutes live, every 6 hours in the sample), so all the stories of one batch share one time;
    measuring against the newest article made the whole first page say "0 min ago". After 24 hours the card
    sits under a day heading, so the clock time is the useful part. `latest` is kept for older callers.
    """
    stamp = pd.Timestamp(ts)
    minutes = int((_utc_now() - stamp).total_seconds() // 60)
    if minutes < 1:                                    # also when the computer's clock is behind the data
        return t("common.words.just_now")
    if minutes < 60:
        return t("common.words.min_ago", n=minutes)
    if minutes < 24 * 60:
        return t("common.words.h_ago", n=minutes // 60)
    return t("ui.time.utc", time=f"{stamp:%H:%M}")


def day_heading(day: Any) -> str:
    """'Today', 'Yesterday' (by the real calendar) or 'Monday 28 December' in the reader's language."""
    stamp = pd.Timestamp(day)
    today = _utc_now().normalize()
    if stamp.normalize() == today:
        return f"{t('common.words.today')} · {i18n.date(stamp, 'long')}"
    if stamp.normalize() == today - pd.Timedelta(days=1):
        return f"{t('common.words.yesterday')} · {i18n.date(stamp, 'long')}"
    return i18n.date(stamp, "long")


def _topic(row: Any, max_subtopics: int = 2) -> str:
    """'Economy · Markets & finance' (translated). At most two subtopics: a card is scanned, not read."""
    parts = [domain_label(row.primary_domain)]
    if isinstance(getattr(row, "subtopics", None), str) and row.subtopics:
        parts += [i18n.name("subtopic", s) for s in row.subtopics.split(" · ")[:max_subtopics]]
    return " · ".join(p for p in parts if p)


def _link(title: str, url: str) -> str:
    """The headline as a link that opens the original article in a new tab (rel=noopener: the site cannot reach back)."""
    if not url:
        return f"<bdi>{html.escape(title)}</bdi>"
    # dir='auto': an English headline keeps its own order inside an Arabic page (the link is isolated, still right-aligned)
    return (f"<a dir='auto' href='{html.escape(url, quote=True)}' target='_blank' rel='noopener noreferrer' "
            f"title='{html.escape(t('ui.card.open'), quote=True)}' style='color:inherit;text-decoration:none'>"
            f"{html.escape(title)}</a>")


def _meta(row: Any) -> str:
    """The quiet line under a headline: source · time · country · +N outlets · tone (all HTML-escaped)."""
    published = pd.Timestamp(row.published_at)
    exact = t("ui.time.exact", when=i18n.date(published, "time"))          # shown when the mouse rests on the time
    age = f"<span title='{html.escape(exact, quote=True)}'>{html.escape(when(published))}</span>"
    where = country_label(getattr(row, "country_fips", ""), getattr(row, "country_name", ""))
    outlets = int(row.outlets) if pd.notna(row.outlets) else 1
    parts = [html.escape(str(row.source_name)) if isinstance(row.source_name, str) else "", age, html.escape(where)]
    if outlets > 1:
        parts.append(html.escape(t("ui.card.outlets", n=outlets - 1)))
    parts.append(f"<span title='{html.escape(t('ui.card.tone_help'), quote=True)}'>{html.escape(tone_word(row.tone))}</span>")
    return " · ".join(f"<bdi>{p}</bdi>" for p in parts if p)   # <bdi>: each part keeps its direction (kgou.org, 20 h)


def news_card(row: Any) -> str:
    """One story as HTML: headline (the link), then the topic in its domain colour and the quiet meta line."""
    color = DOMAIN_COLORS.get(row.primary_domain, NEUTRAL)
    return (f"<div style='padding:.6rem 0 .65rem;border-bottom:1px solid {QUIET_LINE}'>"
            f"<div style='font-size:1.02rem;font-weight:600;line-height:1.35'>"
            f"{_link(clean_title(row.title, row.url), safe_url(row.url))}</div>"
            f"<div style='font-size:.8rem;margin-top:.2rem'>"
            f"<span style='color:{color};font-weight:600'>&#9679; {html.escape(_topic(row))}</span>"
            f" &nbsp;<span style='opacity:.7'>{_meta(row)}</span></div></div>")


def feed_cards(df: pd.DataFrame, latest: Any = None) -> None:
    """The feed: one card per story, grouped under a day heading. Headline = link to the original article."""
    day = None
    for row in df.itertuples():
        published = pd.Timestamp(row.published_at)
        if published.date() != day:                    # a new day starts: draw its heading once
            day = published.date()
            st.markdown(f"<div style='margin:1.1rem 0 .3rem;color:{ITI_RED};font-weight:600;letter-spacing:.04em;"
                        f"font-size:.8rem'>{html.escape(day_heading(published))}</div>", unsafe_allow_html=True)
        st.markdown(news_card(row), unsafe_allow_html=True)


def hero_card(row: Any) -> None:
    """The top story: the headline most outlets are running right now, drawn bigger above the feed.

    'Most outlets' is a simple, explainable measure of importance: no ranking model, just a count.
    The class name `pulse-hero` lets tests tell it apart from the normal cards.
    """
    color = DOMAIN_COLORS.get(row.primary_domain, NEUTRAL)
    outlets = int(row.outlets) if pd.notna(row.outlets) else 1
    st.markdown(
        f"<div class='pulse-hero' style='padding:.8rem 1rem;margin:.2rem 0 .6rem;border:1px solid {QUIET_LINE};"
        f"border-inline-start:4px solid {ITI_RED};border-radius:.5rem'>"
        f"<div style='font-size:.72rem;font-weight:700;letter-spacing:.06em;color:{ITI_RED}'>"
        f"{html.escape(t('ui.hero.badge'))} · {html.escape(t('ui.hero.outlets', n=outlets))}</div>"
        f"<div style='font-size:1.3rem;font-weight:700;line-height:1.3;margin:.25rem 0'>"
        f"{_link(clean_title(row.title, row.url), safe_url(row.url))}</div>"
        f"<div style='font-size:.8rem'><span style='color:{color};font-weight:600'>&#9679; {html.escape(_topic(row))}</span>"
        f" &nbsp;<span style='opacity:.7'>{_meta(row)}</span></div></div>", unsafe_allow_html=True)


def headline_table(df: pd.DataFrame) -> None:
    """Headlines as a sortable table. The link column shows the site name and opens the article."""
    view = pd.DataFrame({
        "published": pd.to_datetime(df.published_at),
        "headline": [clean_title(x, u) for x, u in zip(df.title, df.url, strict=True)],
        "domain": [domain_label(d) for d in df.primary_domain],
        "country": df.country_name,
        "source": df.source_name,
        "tone": df.tone.round(1),
        "link": [safe_url(u) or None for u in df.url],
    })
    st.dataframe(view, hide_index=True, width="stretch", height=420, column_config={
        "published": st.column_config.DatetimeColumn(t("ui.table.published"), format="DD MMM HH:mm"),
        "headline": st.column_config.TextColumn(t("ui.table.headline"), width="large"),
        "domain": st.column_config.TextColumn(t("ui.domain")),
        "country": st.column_config.TextColumn(t("ui.table.country")),
        "source": st.column_config.TextColumn(t("ui.table.source")),
        "tone": st.column_config.NumberColumn(t("ui.table.tone"), help=t("ui.card.tone_help"), format="%+.1f"),
        "link": st.column_config.LinkColumn(t("ui.table.link"), display_text=r"https?://(?:www\.)?([^/]+)"),
    })


# ----------------------------------------------------------------------------- agent traces
def ltr_box() -> Any:
    """A container that always reads left to right (English data such as agent answers), even on an Arabic page.

    prefs.rtl_css() gives every container whose key starts with "ltr_" `direction: ltr`. Keys must be unique per run.
    """
    st.session_state["_ltr_n"] = st.session_state.get("_ltr_n", 0) + 1
    return st.container(key=f"ltr_{st.session_state['_ltr_n']}")


def cost_card(trace: Any) -> None:
    """One compact line: turns used of the budget, tool calls, tokens in and out, seconds. Agents cost per token."""
    if not getattr(trace, "turns", 0):                # a trace from before the cost card existed
        return
    approx = "~" if trace.tokens_estimated else ""    # ~ = estimated offline, no ~ = counted by the API
    parts = [f"{t('ui.trace.cost.turns')}: {t('ui.trace.cost.turns_value', used=trace.turns, budget=trace.max_turns)}",
             f"{t('ui.trace.cost.tool_calls')}: {trace.tool_calls}",
             f"{t('ui.trace.cost.tokens_in')}: {approx}{trace.input_tokens:,}",
             f"{t('ui.trace.cost.tokens_out')}: {approx}{trace.output_tokens:,}",
             f"{t('ui.trace.cost.elapsed')}: {t('ui.trace.cost.elapsed_value', s=f'{trace.elapsed_s:.2f}')}"]
    note = t("ui.trace.cost.estimated") if trace.tokens_estimated else t("ui.trace.cost.counted")
    st.caption(":material/payments: " + " · ".join(parts), help=note)


def show_trace(trace: Any) -> None:
    """Show an agent run with nothing hidden: answer, every tool call with its risk level, the SQL and the sources."""
    with ltr_box():                                   # the agents answer in English: read left to right, also on Arabic pages
        st.markdown(trace.answer or f"_{t('ui.trace.no_answer')}_")
    findings = getattr(trace, "guardrail_findings", []) or []
    if findings:                                       # what the output guardrail removed (codes are code: not translated)
        st.caption(f":material/shield: {t('ui.trace.guardrail', codes=', '.join(f'`{c}`' for c in findings))}")
    cost_card(trace)
    citations = list(dict.fromkeys(getattr(trace, "citations", []) or []))   # de-duplicate, keep order
    if citations:
        with st.expander(t("common.words.sources", n=len(citations))):
            for url in citations[:30]:
                st.markdown(f"- [{md_escape(url[:110])}]({url})" if safe_url(url) else f"- {md_escape(url)}")
    tools = [s for s in trace.steps if s.get("kind") == "tool"]
    with st.expander(t("ui.trace.title", n=len(tools), llm=trace.llm)):
        st.caption(t("ui.trace.risks"))
        for i, s in enumerate(trace.steps, 1):
            if s.get("kind") == "model":
                calls = ", ".join(s.get("calls") or []) or t("ui.trace.final_answer")
                st.markdown(f"**{i}. {t('ui.trace.model')}** {md_escape(t('ui.trace.decides', calls=calls))}")
            elif s.get("kind") == "tool":
                risk = str(s.get("risk", "?"))
                st.markdown(f"**{i}. {t('ui.trace.tool')}** `{s.get('name')}` :{RISK_COLORS.get(risk, 'gray')}-badge[{risk}] "
                            f":gray-badge[{s.get('status', '')}]")
                st.code(json.dumps(s.get("input", {}), ensure_ascii=False, default=str)[:800], language="json")
        for q in getattr(trace, "sql", []) or []:
            st.code(q, language="sql")


# ----------------------------------------------------------------------------- diagrams
# Mermaid turns a few lines of text into a diagram (flowcharts, sequence, ER and state diagrams). The text lives in
# the code, so a diagram is reviewed and diffed like code. Streamlit has no Mermaid widget, so we load mermaid.js
# from a CDN inside a small HTML frame (st.iframe). Offline (no CDN), the frame shows the source text instead.
# The frame cannot see the page's theme, so we pick one of two colour sets in Python (prefs.is_dark()).
MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs"
_MERMAID_COMMON = {"fontFamily": "Helvetica, Arial", "fontSize": "14px", "lineColor": ITI_RED,
                   "primaryBorderColor": ITI_RED, "actorBorder": ITI_RED, "noteBorderColor": "#f2a600"}
MERMAID_THEME = {                      # light page: white background, ITI red lines and borders, light red boxes
    **_MERMAID_COMMON, "background": "#ffffff", "primaryColor": "#fdf0f0", "primaryTextColor": "#1f1f1f",
    "secondaryColor": "#f5f7fa", "tertiaryColor": "#ffffff", "actorBkg": "#fdf0f0", "signalColor": "#333333",
    "textColor": "#1f1f1f", "noteBkgColor": "#fff8e1", "noteTextColor": "#1f1f1f",
}
MERMAID_THEME_DARK = {                 # dark page: dark boxes with light text, same red lines (readable on both)
    **_MERMAID_COMMON, "darkMode": True, "background": "#0e1117", "primaryColor": "#3a1d20", "primaryTextColor": "#f2f2f2",
    "secondaryColor": "#262730", "tertiaryColor": "#1a1c24", "actorBkg": "#3a1d20", "signalColor": "#e6e6e6",
    "textColor": "#e6e6e6", "noteBkgColor": "#3d3420", "noteTextColor": "#f2f2f2", "edgeLabelBackground": "#262730",
    "lineColor": "#ff6b6b",            # a lighter red: the brand red is too dark for thin lines on black
}


def mermaid(code: str, height: int = 360, source: bool = True) -> None:
    """Draw a Mermaid diagram, with an expander that shows its source (students learn the syntax from it)."""
    dark = prefs.is_dark()
    variables = MERMAID_THEME_DARK if dark else MERMAID_THEME
    natural = {"useMaxWidth": False}                   # natural size; the CSS below shrinks it to fit the frame
    config = json.dumps({"startOnLoad": False, "theme": "base", "themeVariables": variables, "securityLevel": "strict",
                         "flowchart": natural, "sequence": natural, "er": natural, "state": natural})
    fallback_color = "#cccccc" if dark else "#555555"   # the plain-text fallback, readable on its own background
    rtl_style = ""
    if i18n.is_rtl():
        # Arabic reads right to left, so left-to-right flowcharts are mirrored (LR -> RL), and every label takes the
        # direction of its own first letter (an Arabic label right to left, an English one left to right).
        code = re.sub(r"^(\s*(?:flowchart|graph)\s+)LR\b", r"\1RL", code, count=1, flags=re.M)
        rtl_style = ".nodeLabel, .edgeLabel, .label, text { unicode-bidi: plaintext; }"   # a plain string: single braces
    page = f"""
<style>body {{ margin: 0; background: {variables['background']}; }}
#box svg {{ max-width: 100%; max-height: {height - 16}px; height: auto; }} {rtl_style}</style>
<div id="box" style="display:flex;justify-content:center"><pre class="mermaid">{html.escape(code)}</pre></div>
<pre id="fallback" style="display:none;font-size:12px;color:{fallback_color};white-space:pre-wrap">{html.escape(code)}</pre>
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
        with st.expander(t("common.words.diagram_source")):
            st.code(code.strip(), language="text")
