"""Academy 7, quiz and discussion: self-check quizzes per topic, discussion questions, exercises, glossary, reading.

All content comes from 6-apps/newsroom/academy_content.yaml. Answers are checked in the browser session only:
nothing is stored, because Streamlit Community Cloud has no lasting disk. Comments go to GitHub instead.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import academy

academy.header("Quiz & discussion", "Self-check",
               "Test yourself, discuss with your colleagues, then try an exercise on your own copy of the repository.")

data = academy.content()
REPO = "https://github.com/mahmoudshaaban/iti-gdelt-pulse"

quiz_tab, talk_tab, ex_tab, gloss_tab, read_tab = st.tabs(["Quizzes", "Discussion & comments", "Exercises", "Glossary",
                                                           "Further reading"])

# ----------------------------------------------------------------------------- quizzes
with quiz_tab:
    topics = list(data["quizzes"])
    topic = st.segmented_control("Topic", topics, default=topics[0], key="acad_quiz_topic") or topics[0]
    questions = data["quizzes"][topic]
    score = academy.quiz(topic, questions)                 # draws the questions, returns how many are right so far
    st.progress(score / len(questions), text=f"{score} of {len(questions)} correct in {topic}")
    if score == len(questions):
        st.success("All correct. Try the exercises tab, or explain one answer to a colleague.", icon=":material/emoji_events:")
    st.caption("Answers stay in your browser session; nothing is recorded.")

# ----------------------------------------------------------------------------- discussion
with talk_tab:
    st.markdown("Pick one question for a 5-minute discussion in pairs. There is no single right answer: defend yours "
                "with a file from this repository.")
    for i, q in enumerate(data["discussion"], 1):
        st.markdown(f"**{i}.** {q}")
    st.divider()
    st.markdown("#### Leave a comment or a question")
    st.info("This app has **no comment storage**: Streamlit Community Cloud's disk is wiped whenever the app restarts, "
            "and a shared demo should not collect personal data. Comments live on GitHub instead, where everyone can read "
            "and answer them (a free GitHub account is needed).", icon=":material/info:")
    left, right = st.columns(2)
    left.link_button("Open a question or comment (GitHub Issues)", f"{REPO}/issues/new?title=Question:%20",
                     width="stretch", icon=":material/forum:")
    right.link_button("Browse existing questions", f"{REPO}/issues", width="stretch",
                      icon=":material/search:")
    st.caption("If the repository owner turns on GitHub Discussions, those work too: " + f"{REPO}/discussions")

# ----------------------------------------------------------------------------- exercises
with ex_tab:
    levels = ["beginner", "intermediate", "advanced"]
    chosen = st.pills("Level", levels, selection_mode="multi", default=levels, key="acad_ex_levels") or levels
    for ex in data["exercises"]:
        if ex["level"] not in chosen:
            continue
        with st.expander(f"{ex['title']}  ·  {ex['level']}"):
            for n, step in enumerate(ex["steps"], 1):
                st.checkbox(f"{n}. {step}", key=f"acad_ex_{ex['title']}_{n}")
    academy.note("Exercises change files, so do them on your laptop (python run.py), not on the shared link.")

# ----------------------------------------------------------------------------- glossary
with gloss_tab:
    glossary = pd.DataFrame(data["glossary"])
    search = st.text_input("Search the glossary", "", key="acad_gloss_search", placeholder="e.g. bridge, idempotent, OWL")
    if search.strip():
        hit = (glossary.term.str.contains(search.strip(), case=False, regex=False)
               | glossary.meaning.str.contains(search.strip(), case=False, regex=False))
        glossary = glossary[hit]
    st.caption(f"{len(glossary)} of {len(data['glossary'])} terms")
    glossary = glossary.assign(where=[academy.gh(w) for w in glossary["where"]])
    st.dataframe(glossary.sort_values("term"), hide_index=True, width="stretch", height=520, column_config={
        "meaning": st.column_config.TextColumn(width="large"),
        "where": st.column_config.LinkColumn("see it in the repo", display_text=r"iti-gdelt-pulse/blob/main/(.*)"),
    })

# ----------------------------------------------------------------------------- reading
with read_tab:
    for item in data["reading"]:
        st.markdown(f"- [{item['title']}]({item['url']}): {item['why']}")
    st.markdown(f"- [This repository on GitHub]({REPO}): every file the Academy quotes")
