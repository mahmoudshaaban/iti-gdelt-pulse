"""Reader preferences, always at the top of the page: language (English, Arabic, German) and theme (Light, Dark, System).

Both choices live in the URL (?lang=ar&theme=dark), so they survive page changes, reloads and shared links.

Theme, step by step:
1. Streamlit itself remembers the theme in the browser (localStorage key "stActiveTheme-<page path>-v2",
   value "Light", "Dark" or "System"). Its own settings menu writes the same key.
2. When the reader picks a theme here, a tiny script writes that key for every page and reloads the page.
3. After the reload Streamlit starts in the chosen theme. Python cannot switch the theme of a running page,
   which is why the reload is needed (it takes about a second and keeps the URL, so filters stay).

Language: see i18n.py. Arabic is written right-to-left, so rtl_css() flips the page direction, while charts,
maps, tables and code stay left-to-right (numbers and SQL read left-to-right in every language).
The switcher offers the edition's `languages` (3-semantics/editions.yaml); any other language still works by URL
(?lang=de), and then it is shown in the switcher too, so the reader can see and leave it.

Edition: ?edition=world opens the hidden world version; edition() remembers it for the session and bar() writes it
back into the URL after a page change, like the language. There is no edition switcher on screen.
"""
from __future__ import annotations

import json

import streamlit as st

import i18n
import queries
from i18n import t
from pulse.core import editions

THEMES = ["System", "Light", "Dark"]              # the values Streamlit itself stores; "System" = follow the computer
THEME_ICONS = {"System": ":material/contrast:", "Light": ":material/light_mode:", "Dark": ":material/dark_mode:"}


# ----------------------------------------------------------------------------- what is active now
def edition() -> editions.Edition:
    """The edition of this session. A valid ?edition= in the URL is remembered, so it survives page changes."""
    asked = st.query_params.get("edition")
    if asked in editions.names():
        st.session_state["_edition"] = asked
    return queries.edition()


def languages() -> list[str]:
    """Languages in the switcher: the edition's, plus the current one if it was opened by URL (e.g. ?lang=de)."""
    shown = edition().languages
    return [code for code in i18n.LANGS if code in shown or code == i18n.lang()]


def theme_choice() -> str:
    """The reader's choice from the URL (or this session, after a page change): System (default), Light or Dark."""
    value = str(st.query_params.get("theme") or st.session_state.get("_theme") or "system").capitalize()
    return value if value in THEMES else "System"


def is_dark() -> bool:
    """True when the page is drawn dark right now (also when System follows a dark computer).

    Use it only where colours cannot follow the theme by themselves, such as the base map of pydeck.
    For HTML, prefer `color: inherit` and transparent greys (rgba) that work on both backgrounds.
    """
    try:
        return st.context.theme.type == "dark"
    except AttributeError:                       # very old Streamlit or a test runner without a browser
        return theme_choice() == "Dark"


def map_style() -> str:
    """The carto base map that matches the theme (free, no API key)."""
    return "dark" if is_dark() else "light"


# ----------------------------------------------------------------------------- the switch (browser side)
def _apply_theme(choice: str) -> None:
    """Write Streamlit's own theme key for every page of this app, then reload so Streamlit starts in that theme."""
    script = f"""
<script>
  (() => {{
    const choice = {json.dumps(choice)};                       // "Light", "Dark" or "System"
    const store = window.localStorage;
    const key = (path) => `stActiveTheme-${{path}}-v2`;        // the key Streamlit reads at start-up
    // Overwrite every theme key Streamlit has written before (one per page path) ...
    for (let i = 0; i < store.length; i++) {{
      const k = store.key(i);
      if (k && k.startsWith("stActiveTheme-") && k.endsWith("-v2")) store.setItem(k, JSON.stringify(choice));
    }}
    // ... and the key of this page and of the app root, in case the reader has never opened the settings menu.
    store.setItem(key(window.location.pathname), JSON.stringify(choice));
    store.setItem(key(window.location.pathname.replace(/[^/]*$/, "")), JSON.stringify(choice));
    window.location.reload();
  }})();
</script>"""
    st.html(script, unsafe_allow_javascript=True)     # our own fixed script, never user input


def _on_theme_change() -> None:
    choice = st.session_state.get("_theme") or "System"
    st.query_params["theme"] = choice.lower()
    st.session_state["_theme_pending"] = choice      # applied on this run, after the bar is drawn


def _on_lang_change() -> None:
    i18n.set_lang(st.session_state.get("_lang") or i18n.DEFAULT)


# ----------------------------------------------------------------------------- the bar at the top of every page
def bar() -> None:
    """Language and theme pickers, top right of every page. Called once from app.py, above the page."""
    st.session_state.setdefault("_lang", i18n.lang())
    st.session_state.setdefault("_theme", theme_choice())
    if st.session_state["_lang"] is None:            # segmented controls can be clicked "off": keep the last value
        st.session_state["_lang"] = i18n.lang()
    if st.session_state["_theme"] is None:
        st.session_state["_theme"] = theme_choice()
    # Streamlit empties the URL parameters on a page change: put the choices back, so a reload or a shared link keeps them.
    st.query_params["lang"] = st.session_state["_lang"]
    if st.session_state["_theme"] != "System":
        st.query_params["theme"] = st.session_state["_theme"].lower()
    if st.session_state.get("level"):
        st.query_params["level"] = st.session_state["level"]        # the Academy reading level (learning.LEVEL_KEY)
    if st.session_state.get("_edition"):
        st.query_params["edition"] = st.session_state["_edition"]   # the hidden world version stays hidden but kept
    import progress  # lazy: progress imports prefs
    progress.sync_url()                                              # the Academy ticks (?p=) survive News pages too

    lang_col, theme_col = st.columns([5, 3], vertical_alignment="center")
    lang_col.segmented_control(t("common.prefs.language"), languages(), key="_lang", on_change=_on_lang_change,
                               format_func=lambda code: i18n.LANGS[code], label_visibility="collapsed")
    # Icons only (◐ ☀ ☾): short in every language, so the bar never wraps; the tooltip names the three choices.
    names = " · ".join(t(f"common.prefs.{v.lower()}") for v in THEMES)
    theme_col.segmented_control(t("common.prefs.theme"), THEMES, key="_theme", on_change=_on_theme_change,
                                format_func=THEME_ICONS.get, label_visibility="collapsed",
                                help=f"{names}. {t('common.prefs.theme_help')}")

    pending = st.session_state.pop("_theme_pending", None)
    if pending:
        _apply_theme(pending)
    elif not st.session_state.get("_theme_synced"):
        # First run of a session opened from a link such as ?theme=dark: if the browser shows the other theme,
        # switch once. The flag makes sure this happens at most once per session (no reload loop).
        st.session_state["_theme_synced"] = True
        wanted = theme_choice()
        shown = getattr(getattr(st.context, "theme", None), "type", None)   # None in tests (no browser)
        if wanted != "System" and shown and shown != wanted.lower():
            _apply_theme(wanted)


# ----------------------------------------------------------------------------- right-to-left for Arabic
FONT_STACK = "'Segoe UI', 'Noto Sans Arabic', 'Geeza Pro', Tahoma, 'Source Sans Pro', sans-serif"


def rtl_css() -> None:
    """Flip text to right-to-left for Arabic. Charts, maps, tables, code and the theme/language bar stay LTR."""
    if not i18n.is_rtl():
        return
    st.html(f"""
<style>
  /* the page and the sidebar read right-to-left */
  [data-testid="stMain"] .block-container, [data-testid="stSidebarContent"] {{
    direction: rtl; text-align: right; font-family: {FONT_STACK};
  }}
  /* things that must stay left-to-right in every language: charts, maps, tables, code, numbers in metrics */
  [data-testid="stVegaLiteChart"], [data-testid="stDeckGlJsonChart"], [data-testid="stDataFrame"],
  [data-testid="stTable"], [data-testid="stCode"], pre, code, .stCodeBlock, iframe, [data-testid="stMetricValue"] {{
    direction: ltr; text-align: left;
  }}
  /* English content inside an Arabic page (agent answers, briefings): containers keyed "ltr_..." (ui.ltr_box) */
  [class*="st-key-ltr_"] {{ direction: ltr; text-align: left; }}
  /* inline code inside an Arabic sentence: its own left-to-right island */
  [data-testid="stMarkdownContainer"] code {{ unicode-bidi: isolate; }}
  /* list bullets on the right-hand side */
  [data-testid="stMarkdownContainer"] ul, [data-testid="stMarkdownContainer"] ol {{ padding-right: 1.4em; padding-left: 0; }}
</style>""")
