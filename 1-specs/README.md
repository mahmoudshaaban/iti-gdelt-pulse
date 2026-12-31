# 1-specs: WHY and WHAT, before HOW

> Lesson: **requirements engineering** for the agent era. The specification, not the prompt, is the
> source of truth. People and AI coding agents read the spec, plan, slice the plan into tasks, and build.
> Every requirement has an ID, an acceptance test, and a trace to the code that meets it.

## Read this folder in 5 minutes

| Order | File | Spec Kit command | Answers | Read for |
|---|---|---|---|---|
| 1 | [constitution.md](constitution.md) | `/speckit-constitution` | Which rules never change? | 1 min: the 10 principles |
| 2 | [spec.md](spec.md) | `/speckit-specify` | What do we build, for whom, and how do we test it? | 2 min: problem, users, FR table |
| 3 | [plan.md](plan.md) | `/speckit-plan` | How is it built, and why this way? | 1 min: diagram and decisions |
| 4 | [tasks.md](tasks.md) | `/speckit-tasks` | What are the small steps, and which are done? | 30 s: phases and checkboxes |
| 5 | [traceability.md](traceability.md) | (the review step) | Where is each requirement in the code, and what proves it? | 30 s: pick one row and follow it |
| + | [bmad-mapping.md](bmad-mapping.md) | BMAD Method | The same project seen as an agile team of AI personas | optional |

The flow in one line: **constitution -> spec -> plan -> tasks -> code -> checks**, and the trace goes back the
other way: every check proves a requirement, every requirement explains some code.

## Why data engineers should care

A good data spec already has a familiar shape. In this project:

| Spec idea | Data engineering artifact |
|---|---|
| Acceptance test | a data contract check (`2-contracts/*.yaml`, `python run.py contracts`) |
| Shared vocabulary | the semantic layer (`3-semantics/`) |
| Non-functional requirement | build time, row caps, read-only agents, offline mode |
| Agent behaviour rule | tool risk levels and human approval (`src/pulse/agents/harness.py`) |

## Evolve the spec with Spec Kit: add a "Sports" domain

Install once: `uv tool install specify-cli --from git+https://github.com/github/spec-kit.git`, then
`specify init --here` in a project (see the [Spec Kit repository](https://github.com/github/spec-kit) for
the current command). In your AI coding tool, the slash commands below drive each step. You can also do every
step by hand; the files are plain markdown.

| Step | Command | What you write | Result in this repo |
|---|---|---|---|
| 1. Specify | `/speckit-specify Editors want sports news as its own domain` | A new row in [spec.md](spec.md): **FR-19** "Classify articles about sport into a *Sports* domain." Acceptance: "`gold.dim_domain` has Sports; at least one sample article is bridged to Sports; Unclassified share does not rise." | a requirement with a test |
| 2. Plan | `/speckit-plan` | A decision in [plan.md](plan.md): "D15: Sports uses specific `TAX_FNCACT_*` athlete and coach themes; avoid `%SPORT%`, which matches `WB_135_TRANSPORT`." | a decision with its risk |
| 3. Tasks | `/speckit-tasks` | In [tasks.md](tasks.md): "T57 [FR-19] add Sports to `3-semantics/domains.yaml`", "T58 [FR-19] add a contract check", "T59 [FR-19] spot-check 10 articles". | small steps, each with its ID |
| 4. Implement | `/speckit-implement` | The `Sports:` block in `3-semantics/domains.yaml` (example in [../3-semantics/README.md](../3-semantics/README.md)); a `quality:` item in `2-contracts/gold.articles.yaml` such as `SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END AS bad FROM gold.bridge_article_domain WHERE domain = 'Sports'` | code and a check |
| 5. Verify | `python run.py build` | `gold.dim_domain.matches_semantics` and the new check pass; the News Hub shows a Sports filter without any app change | proof |
| 6. Trace | edit [traceability.md](traceability.md) | FR-19 -> `domains.yaml` -> the new check -> the domain filter | the loop is closed |

Notice what you did **not** touch: no pipeline SQL and no query code (only two cosmetic lines: a chart colour in
`6-apps/newsroom/ui.py` and the domain list in the `search_news` tool description, see TECHNICAL.md 5.2). The meaning lives in `3-semantics/`, so a
new domain is a data change with a contract, not a code change. That is constitution rule 2 at work.

## Honesty note

Parts of GDELT Pulse were built before these files were written, then the specs were rewritten from the code
and kept in step with it. [tasks.md](tasks.md) marks what exists and what is still open.
