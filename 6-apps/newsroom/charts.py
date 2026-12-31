"""Interactive charts for every page: one small wrapper around ECharts (streamlit-echarts, bundled, works offline).

Why ECharts: one library gives node graphs (knowledge graph, ontology, lineage), treemaps and sunbursts that drill
down and back up, Sankey flows, rich tooltips on hover, and a click that comes back to Python, so a page can drill
through to the stories behind a node.

    import charts
    clicked = charts.show(options, key="kg", height=560)     # options: a plain ECharts option dict
    if clicked:                                               # the clicked item's payload (see CLICK below), or None
        ...

Rules every page follows:
- options are plain dicts built from data; no JavaScript strings except the shared CLICK handler below;
- labels shown to the reader come from t() / tl() (translated); data values (headlines, outlet names) stay as they are;
- colours come from PALETTE and TONE so the whole site reads as one system, in light and dark mode.
"""
from __future__ import annotations

from typing import Any

from streamlit_echarts import st_echarts

import i18n
import prefs

ITI_RED = "#C3272E"
# Categorical colours for domains and node kinds: distinct in light and dark mode, red first (ITI brand).
PALETTE = ["#C3272E", "#2F6FDE", "#1E9E6A", "#E08A00", "#7B4BC4", "#0F9BB0", "#D6457A", "#6B7A8F", "#8FA31E",
           "#B5651D"]
TONE = {"negative": "#C3272E", "neutral": "#8A8F98", "positive": "#1E9E6A"}   # GDELT tone: below -1, -1..1, above 1

# On click, send back what the page needs to drill through: the item's name, its data payload and the series type.
CLICK = ("function(p){return {name: p.name, data: p.data || null, series: p.seriesType || null, "
         "dataType: p.dataType || null, treePath: (p.treePathInfo || []).map(function(x){return x.name;})};}")


def tone_color(tone: float | None) -> str:
    """Colour for an article or node by average tone (GDELT: negative < -1 < neutral < 1 < positive)."""
    if tone is None:
        return TONE["neutral"]
    return TONE["negative"] if tone < -1 else TONE["positive"] if tone > 1 else TONE["neutral"]


def base(**extra: Any) -> dict[str, Any]:
    """Options every chart shares: transparent background, theme-aware text, a readable tooltip, the palette."""
    dark = prefs.is_dark()
    text = "#E6E6E6" if dark else "#262730"
    options: dict[str, Any] = {
        "backgroundColor": "transparent",
        "color": PALETTE,
        "textStyle": {"color": text, "fontFamily": prefs.FONT_STACK},   # a canvas cannot draw "inherit"
        "tooltip": {"confine": True, "enterable": False, "extraCssText": "max-width:360px;white-space:normal;"
                    + ("direction:rtl;text-align:right;" if i18n.is_rtl() else "")},
        "animationDurationUpdate": 400,
    }
    options.update(extra)
    return options


def show(options: dict[str, Any], key: str, height: int = 480, clickable: bool = True) -> dict[str, Any] | None:
    """Draw an ECharts option dict. Returns the clicked item ({name, data, series, dataType, treePath}) or None."""
    events = {"click": CLICK} if clickable else None
    result = st_echarts(options, height=f"{height}px", key=key, events=events)
    event = (result or {}).get("chart_event") if isinstance(result, dict) else None
    return event if isinstance(event, dict) else None
