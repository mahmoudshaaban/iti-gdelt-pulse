"""UI tests for the News Hub (6-apps/newsroom). Offline: the scripted planner plays the model, no API calls.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_app.py -q

Streamlit's AppTest runs the app in-process, like a headless browser: set a widget, run, read what is on screen.
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))                 # so `import pulse` works without a conftest

from streamlit.testing.v1 import AppTest  # noqa: E402

from pulse.apps import local  # noqa: E402
from pulse.core import editions  # noqa: E402
from pulse.core.config import WAREHOUSE  # noqa: E402
from pulse.ops import chaos  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402

APP = str(ROOT / "6-apps" / "newsroom" / "app.py")
PAGES = ["explore", "knowledge_graph", "lifecycle", "academy_roadmap", "academy_demos",
         "world_map", "trends", "outlook", "events_radar", "ask_analyst", "daily_briefing", "data_trust", "chaos_ops",
         "learn", "academy_start", "academy_foundations", "academy_ontology", "academy_contracts", "academy_agents",
         "academy_harness", "academy_specs", "academy_quiz"]


@pytest.fixture(scope="module", autouse=True)
def warehouse() -> None:
    local.ensure_warehouse()


@pytest.fixture(autouse=True)
def laptop_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs the laptop version unless it says otherwise (see test_public_demo_mode)."""
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    monkeypatch.delenv("PULSE_EDITION", raising=False)  # the default edition from 3-semantics/editions.yaml
    sys.modules.pop("ui", None)                       # ui.py reads the variable on import: import it fresh


def start(edition: str | None = None) -> AppTest:
    """Open the app in the default edition (ai_data), or in another one through the URL (?edition=world)."""
    at = AppTest.from_file(APP, default_timeout=120)
    if edition:
        at.query_params["edition"] = edition
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def stories(at: AppTest) -> int:
    """The story count in the feed's caption: '1,234 stories · newest first · ...'."""
    caption = next(c.value for c in at.caption if " stories · " in c.value)
    return int(caption.split(" stories")[0].replace(",", ""))


def button(at: AppTest, label: str):  # type: ignore[no-untyped-def]
    return next(b for b in at.button if b.label == label)


def test_app_opens_on_the_global_feed_with_live_mode_off() -> None:
    at = start()
    assert at.title[0].value == "Latest AI & data news"      # the default edition (3-semantics/editions.yaml)
    assert at.toggle(key="live").value is False          # never call the paid API by default
    assert at.selectbox(key="f_region").value == "World"  # global by default, not one region
    assert stories(at) > 0


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(page: str) -> None:
    at = start("world" if page in editions.get().hide_pages else None)     # hidden pages live in the world edition
    at.switch_page(f"views/{page}.py").run()
    assert not at.exception, [e.value for e in at.exception]


def test_category_tabs_and_subcategory_chips() -> None:
    at = start()
    world = stories(at)
    at.segmented_control(key="f_domain").set_value("Economy").run()
    economy = stories(at)
    assert 0 < economy < world
    assert "Prices & inflation" in at.pills(key="f_sub").options[2]   # chips appear only under a category
    at.pills(key="f_sub").set_value("Prices & inflation").run()
    assert not at.exception
    assert 0 < stories(at) < economy
    at.selectbox(key="f_region").set_value("Europe & Central Asia").run()
    assert not at.exception
    button(at, "Reset").click().run()
    assert stories(at) == world


def test_search_uses_parameters() -> None:
    at = start()
    world = stories(at)
    at.text_input(key="f_query").set_value("china").run()
    assert 0 < stories(at) < world
    at.text_input(key="f_query").set_value("x'); DROP TABLE gold.fct_articles; --").run()   # just text, finds nothing
    assert not at.exception
    assert any("No articles match" in i.value for i in at.info)


def test_click_sets_filters() -> None:
    # A click on a chart or a "trending" button leaves a pending note and reruns; the bar applies it before drawing.
    at = start()
    at.session_state["_pending"] = {"f_domain": "Health", "f_sub": "Diseases & outbreaks"}
    at.run()
    assert not at.exception
    assert at.segmented_control(key="f_domain").value == "Health"
    assert at.pills(key="f_sub").value == "Diseases & outbreaks"


def test_feed_shows_one_card_per_story_with_links() -> None:
    at = start()
    cards = [m.value for m in at.markdown if "target='_blank'" in m.value and "pulse-hero" not in m.value]
    assert len(cards) == 30                              # the first page of the feed (the top story box is extra)
    assert all("href='http" in c for c in cards)         # only http(s) links are clickable


def test_trends_headline_periods_and_movers() -> None:
    """Trends says the "so what" in one sentence, works for every period, and a mover opens the feed on that topic."""
    at = start()
    at.switch_page("views/trends.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("fastest-rising" in m.value or "leads the news" in m.value for m in at.markdown)
    for period in ("7d", "30d", "6m"):
        at.session_state["trend_period"] = period
        at.run()
        assert not at.exception, (period, [e.value for e in at.exception])
    movers = [b for b in at.button if (b.key or "").startswith("mv-")]
    assert movers, "expected at least one mover button"
    movers[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["f_domain"] != "All"         # the feed opened filtered on the clicked topic


def test_outlook_forecast_or_friendly_wait() -> None:
    """With enough history: rising / cooling cards. Without: a friendly explanation and the playground, never a crash."""
    at = start()
    at.switch_page("views/outlook.py").run()
    assert not at.exception, [e.value for e in at.exception]
    waiting = any("waiting for more history" in i.value for i in at.info)
    cards = any(h.value in ("Expected to rise", "Expected to cool") for h in at.subheader)   # forecast cards
    assert waiting or cards
    for pattern in ("growing", "spike", "fading"):           # the playground runs the real Holt code on toy data
        at.session_state["outlook_toy"] = pattern
        at.run()
        assert not at.exception, (pattern, [e.value for e in at.exception])
    assert any("def holt" in c.value for c in at.code)       # the method is shown, not just described


@pytest.mark.parametrize("lang", ["ar", "de"])
def test_trends_and_outlook_are_translated(lang: str) -> None:
    for page, english in (("trends", "Biggest movers"), ("outlook", "Honest limits")):
        at = AppTest.from_file(APP, default_timeout=120)
        at.session_state["_lang"] = lang                     # the language picker's key (prefs.py)
        at.run()
        at.switch_page(f"views/{page}.py").run()
        assert not at.exception, [e.value for e in at.exception]
        texts = [x.value for x in [*at.subheader, *at.markdown, *at.caption]] + [e.label for e in at.expander]
        assert english not in texts
        assert not any(x.startswith(f"{page}.") for x in texts)   # no unresolved key such as "trends.title"


def test_academy_step_selector_and_next() -> None:
    """The journey selector shows the chosen step; Next moves on. Excerpts are read live from the repo files."""
    at = start()
    at.switch_page("views/academy_start.py").run()
    at.session_state["academy_step"] = 5                     # 5 = Silver (the options are step numbers)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("ROW_NUMBER()" in c.value for c in at.code)          # the live excerpt from 20_silver.sql
    button(at, "Next").click().run()
    assert at.session_state["academy_step"] == 6               # 6 = Gold
    assert any("gold.bridge_article_domain" in c.value for c in at.code)   # the ontology applied in 30_gold.sql


def test_academy_quiz_gives_feedback() -> None:
    """The final exam gathers each topic page's quiz; a wrong answer explains and links back to the lesson."""
    import yaml

    first_q = yaml.safe_load((ROOT / "6-apps/newsroom/locales/en/academy_foundations.yaml").read_text("utf-8"))["quiz"][0]
    right = first_q["answer"]
    wrong = (right + 1) % len(first_q["options"])
    at = start()
    at.switch_page("views/academy_quiz.py").run()
    assert not at.exception, [e.value for e in at.exception]
    first = at.radio(key="quiz_academy_foundations_en_1")         # academy.quiz keys: quiz_<topic>_<lang>_<n>
    first.set_value(first.options[wrong]).run()
    assert any(e.value.startswith("Not quite.") for e in at.error)
    first.set_value(first.options[right]).run()
    assert any(s.value.startswith("Correct.") for s in at.success)


def test_academy_sql_guard_playground() -> None:
    at = start()
    at.switch_page("views/academy_agents.py").run()
    example = at.selectbox(key="acad_guard_example")
    drop = next(o for o in example.options if o.startswith("guard-drop"))
    example.set_value(drop).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(e.value.startswith("Refused:") for e in at.error)    # the real guard_sql refused DROP TABLE


def dq_failing() -> int:
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    try:
        return con.execute("SELECT COUNT(*) FROM meta.dq_results WHERE NOT passed").fetchone()[0]  # type: ignore[index]
    finally:
        con.close()


def test_chaos_ops_approve_flow() -> None:
    try:
        at = start()
        at.switch_page("views/chaos_ops.py").run()
        at.selectbox(key="chaos_fault").set_value("corrupt_zip").run()
        button(at, "Inject fault + rebuild").click().run()
        assert dq_failing() > 0                          # the contract caught the broken file

        button(at, "Run pipeline-ops agent").click().run()
        approve = [b for b in at.button if b.label == "Approve"]
        assert approve, "the agent should park its EXTERNAL re-load and wait for a human"
        approve[0].click().run()
        assert not at.exception, [e.value for e in at.exception]
        assert dq_failing() == 0                         # approved re-load restored every check
    finally:
        chaos.clear()
        pipeline.build()


def test_public_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared link: no live Claude toggle, and visitors cannot break the shared data."""
    monkeypatch.setenv("PULSE_PUBLIC_DEMO", "1")
    sys.modules.pop("ui", None)
    at = start()
    assert not [t for t in at.toggle if t.key == "live"]          # the paid mode is not even offered
    at.switch_page("views/chaos_ops.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert button(at, "Inject fault + rebuild").disabled
    assert button(at, "Clear all faults").disabled
