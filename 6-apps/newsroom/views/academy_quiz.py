"""Academy 7, quiz and discussion: a final exam over every Academy topic, discussion questions, exercises,
a searchable glossary and a reading list.

Where the content lives (all translated: locales/<en|ar|de>/...):
- the quiz questions belong to the topic pages: academy_foundations.yaml -> `quiz`, academy_ontology.yaml -> `quiz`...
  This page only GATHERS them, so a question is written once, next to the lesson it tests.
- glossary, discussion questions, exercises, reading list and the topic mind map: academy_quiz.yaml.

Everything is connected: a wrong answer links to the section that explains it, every glossary term links to its
Academy section and to the repository file where you can see it, and the reading list is grouped by level.

The lesson of the page: checking yourself is part of learning. Answers are checked in the browser session only:
nothing is stored, because Streamlit Community Cloud has no lasting disk. Comments go to GitHub instead.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

import academy
import i18n
import learning
from i18n import lang, t, tl

REPO = "https://github.com/mahmoudshaaban/iti-gdelt-pulse"   # the public copy of this folder (issues = comments)
# The Academy topic pages, in reading order. Each one has a `quiz` list in its own locale file.
TOPICS = ["academy_foundations", "academy_ontology", "academy_contracts", "academy_agents", "academy_specs"]
LEVELS = list(learning.LEVELS)                                 # exercise levels: codes in YAML, labels translated


# ----------------------------------------------------------------------------- helpers
def valid(question: Any) -> bool:
    """True when a quiz entry has everything academy.quiz() needs and its answer index points at an option.

    The questions are written by other pages' authors and translators: a broken entry is skipped, never a crash.
    """
    if not isinstance(question, dict) or not {"question", "options", "answer", "explain"} <= question.keys():
        return False
    options, answer = question["options"], question["answer"]
    return isinstance(options, list) and isinstance(answer, int) and 0 <= answer < len(options)


def questions_of(topic: str) -> list[dict[str, Any]]:
    """The quiz of one topic page, in the reader's language (English fallback); [] when it has none yet.

    Most pages keep a plain list under `quiz`; a page may also nest it as `quiz.questions` (next to a quiz title).
    """
    questions = tl(f"{topic}.quiz") or tl(f"{topic}.quiz.questions")
    return [q for q in questions if valid(q)]


def picked(topic: str, i: int, question: dict[str, Any]) -> int | None:
    """Position of the option the reader picked for question i of a topic, None when not answered yet.

    academy.quiz() keys its radios 'quiz_<topic>_<lang>_<n>' (the language is part of the key, so switching
    language starts fresh radios with the new option texts).
    """
    choice = st.session_state.get(f"quiz_{topic}_{lang()}_{i}")
    options = list(question["options"])
    return options.index(choice) if choice in options else None


def reset(topics: list[str]) -> None:
    """Forget the picked answers of these topics (a button callback, so it runs before the radios are drawn)."""
    for key in [k for k in st.session_state if any(str(k).startswith(f"quiz_{topic}_") for topic in topics)]:
        del st.session_state[key]


def link_label(page: str, section: str) -> str:
    """'Data contracts › Checks': page name, then the section title when that section exists (yet)."""
    title = learning.section_title(page, section) if section else ""
    page_name = t(f"common.nav.{page}")
    # t() returns the key itself when the other page has not written that section: then show the page name only
    return f"{page_name} › {title}" if title and not title.startswith(f"{page}.") else page_name


def review_links(topic: str, questions: list[dict[str, Any]]) -> None:
    """Under a topic's questions: 'Review this' links to the sections that explain the questions answered wrong.

    A question may carry an optional `section` (a section id on its own topic page); without one, the link opens
    the topic page itself.
    """
    wrong = [q for i, q in enumerate(questions, 1) if picked(topic, i, q) not in (None, q["answer"])]
    sections = list(dict.fromkeys(str(q.get("section") or "") for q in wrong))   # unique, in question order
    if not sections:
        return
    st.caption(t("academy_quiz.exam.review_these"))
    for section in sections:
        learning.page_link(topic, link_label(topic, section), section=section or None, icon=":material/menu_book:")


# ----------------------------------------------------------------------------- page header and tabs
academy.header(t("academy_quiz.title"), t("academy_quiz.concept"), t("academy_quiz.lesson"))
learning.level_picker()                                        # "My level": kept in the URL for every Academy link
# A mind map of everything the exam covers; the buttons under it open the page (and section) behind each branch.
learning.diagram("academy_quiz", "topics", height=440)

exam_tab, talk_tab, ex_tab, gloss_tab, read_tab = st.tabs([
    t("academy_quiz.tabs.exam"), t("academy_quiz.tabs.discussion"), t("academy_quiz.tabs.exercises"),
    t("academy_quiz.tabs.glossary"), t("academy_quiz.tabs.reading")])

# ----------------------------------------------------------------------------- final exam
with exam_tab:
    quizzes = {topic: questions_of(topic) for topic in TOPICS}
    available = [topic for topic in TOPICS if quizzes[topic]]   # topic pages that have questions (yet)
    if not available:
        st.info(t("academy_quiz.exam.none"), icon=":material/hourglass_empty:")
    else:
        st.markdown(t("academy_quiz.exam.intro"))
        # The topic picker: all topics = the final exam; one topic = a short self-check after reading its page.
        chosen = st.pills(t("academy_quiz.exam.topics"), available, selection_mode="multi", default=available,
                          format_func=lambda topic: t(f"common.nav.{topic}"), key="acad_exam_topics") or available
        chosen = [topic for topic in available if topic in chosen]   # keep reading order, whatever the click order

        summary = st.container(border=True)                    # drawn now, filled after the questions (scores known)
        results = []                                           # one row per topic for the score summary
        for topic in chosen:
            st.subheader(t(f"common.nav.{topic}"))
            right = academy.quiz(topic, quizzes[topic])         # draws the questions, returns how many are right
            review_links(topic, quizzes[topic])                 # wrong answers lead back to the lesson
            done = sum(picked(topic, i, q) is not None for i, q in enumerate(quizzes[topic], 1))
            results.append({"topic": t(f"common.nav.{topic}"), "right": right, "answered": done,
                            "total": len(quizzes[topic])})

        with summary:
            right = sum(r["right"] for r in results)
            done = sum(r["answered"] for r in results)
            total = sum(r["total"] for r in results)
            st.markdown(f"#### {t('academy_quiz.exam.summary')}")
            a, b, c = st.columns(3)
            a.metric(t("academy_quiz.exam.correct"), f"{right} / {total}")
            b.metric(t("academy_quiz.exam.answered"), f"{done} / {total}")
            c.metric(t("academy_quiz.exam.percent"), f"{round(100 * right / total)}%")
            for r in results:                                  # one thin bar per topic, so weak spots stand out
                st.progress(r["right"] / r["total"],
                            text=t("academy_quiz.exam.topic_score", topic=r["topic"], right=r["right"], total=r["total"]))
            if total and right == total:
                st.success(t("academy_quiz.exam.all_correct"), icon=":material/emoji_events:")
            elif total and done == total:                       # finished, but some answers are wrong
                st.warning(t("academy_quiz.exam.review"), icon=":material/replay:")
            st.button(t("academy_quiz.exam.reset"), on_click=reset, args=(chosen,), icon=":material/restart_alt:",
                      key="acad_exam_reset")
        st.caption(t("academy_quiz.exam.privacy"))

# ----------------------------------------------------------------------------- discussion
with talk_tab:
    st.markdown(t("academy_quiz.discussion.intro"))
    for i, question in enumerate(tl("academy_quiz.discussion.questions"), 1):
        st.markdown(f"**{i}.** {question}")
    st.divider()
    st.markdown(f"#### {t('academy_quiz.discussion.comment_title')}")
    st.info(t("academy_quiz.discussion.no_storage"), icon=":material/info:")
    left, right_col = st.columns(2)
    left.link_button(t("academy_quiz.discussion.open_issue"), f"{REPO}/issues/new?title=Question:%20",
                     width="stretch", icon=":material/forum:")
    right_col.link_button(t("academy_quiz.discussion.browse"), f"{REPO}/issues", width="stretch",
                          icon=":material/search:")
    st.caption(t("academy_quiz.discussion.discussions_note", url=f"{REPO}/discussions"))

# ----------------------------------------------------------------------------- exercises
with ex_tab:
    # Starts with the reader's level only; the key follows the level, so a new choice resets the filter.
    chosen_levels = st.pills(t("academy_quiz.exercises.level"), LEVELS, selection_mode="multi",
                             default=[learning.chosen_level()], format_func=learning.level_label,
                             key=f"acad_ex_levels_{learning.chosen_level()}") or LEVELS
    for n_ex, ex in enumerate(tl("academy_quiz.exercises.items")):
        if ex.get("level") not in chosen_levels:
            continue
        with st.expander(f"{ex['title']}  ·  {learning.level_label(ex['level'])}"):
            for n, step in enumerate(ex.get("steps", []), 1):
                # Keys use the exercise's position, not its title: the title changes with the language.
                st.checkbox(f"{n}. {step}", key=f"acad_ex_{n_ex}_{n}")
    academy.note(t("academy_quiz.exercises.laptop"))

# ----------------------------------------------------------------------------- glossary
with gloss_tab:
    terms = [g for g in tl("academy_quiz.glossary.terms") if isinstance(g, dict) and g.get("term")]
    search = st.text_input(t("academy_quiz.glossary.search"), "", key="acad_gloss_search",
                           placeholder=t("academy_quiz.glossary.placeholder")).strip().casefold()
    # Match the reader's term, the English term or the meaning, so "Idempotency" also finds the Arabic entry.
    shown = [g for g in terms if not search
             or any(search in str(g.get(field, "")).casefold() for field in ("term", "en", "meaning"))]
    st.caption(t("academy_quiz.glossary.count", n=len(shown), total=len(terms)))
    for g in sorted(shown, key=lambda g: str(g["term"]).casefold()):
        with st.container(border=True):
            english = f" · *{g['en']}*" if lang() != "en" else ""      # in English the term already is the English term
            st.markdown(f"**{g['term']}**{english}  \n{g.get('meaning', '')}")
            left, right_col = st.columns(2)
            with left:                                         # the Academy section that explains the term
                learning.page_link(str(g.get("page", "academy_start")), link_label(str(g.get("page", "academy_start")),
                                   str(g.get("section") or "")), section=g.get("section") or None,
                                   icon=":material/school:")
            if g.get("where"):                                 # and the repository file where you can see it
                right_col.markdown(f":material/code: {academy.file_link(str(g['where']))}")

# ----------------------------------------------------------------------------- reading
with read_tab:
    st.markdown(t("academy_quiz.reading.intro"))
    items = [item for item in tl("academy_quiz.reading.items") if isinstance(item, dict) and item.get("url")]
    for level in learning.LEVELS:                              # grouped Beginner -> Intermediate -> Advanced
        group = [item for item in items if item.get("level") == level]
        if not group:
            continue
        st.markdown(learning.level_badge(level))
        st.markdown("\n".join(
            f"- {learning.KIND_ICONS.get(item.get('kind', ''), '🔗')} [{i18n.whole(item['title'])}]({item['url']})"
            f" · {t('academy_quiz.reading.kinds.' + str(item.get('kind', 'docs')))}: {item['why']}" for item in group))
    st.markdown(f"- 💻 [{t('academy_quiz.reading.repo_title')}]({REPO}): {t('academy_quiz.reading.repo_why')}")
