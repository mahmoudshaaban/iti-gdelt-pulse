# The same project through the BMAD Method lens

> [BMAD Method](https://docs.bmad-method.org/) runs spec-driven development as an agile team of AI
> **personas**. Each persona owns one kind of artifact and hands it to the next. Here is GDELT Pulse
> as BMAD would have built it, mapped to the files in this repository.

## Four phases, six personas

| BMAD phase | Persona | Question they ask | BMAD artifact | In GDELT Pulse |
|---|---|---|---|---|
| **1. Clarify** | **Mary**, business analyst | What problem, for whom, and is it worth solving? | Project brief, research | [spec.md](spec.md) sections 1-3 (problem, users, stories); the GKG decision in section 7 |
| **2. Plan & Design** | **John**, product manager | What must the product do, and how do we know it does? | PRD (requirements + acceptance) | [spec.md](spec.md) sections 4-6 (FR, NFR, out of scope) |
| | **Sally**, UX designer | How will people actually use it? | UX spec, wireframes | the News Hub design: filters for domain, region, country, source, keyword; radar; health (`6-apps/newsroom/`) |
| | **Winston**, architect | How is it built, and what are the risks? | Architecture doc, decision records | [plan.md](plan.md) (diagram, decisions D1-D14, risks); [../2-contracts/](../2-contracts/README.md); [../3-semantics/](../3-semantics/README.md) |
| **3. Slice** | **Sofia**, product owner | What is the next small piece, and is it ready? | Epics and stories with acceptance criteria | [tasks.md](tasks.md): one phase = one epic, one task = one story with its FR IDs |
| **4. Build & Verify** | **Amelia**, developer | Does the code meet the story? | Code, tests, story notes | `src/pulse/`, `4-pipelines/`, `5-agents/`; verified by contract checks, the chaos lab and [traceability.md](traceability.md) |

## One requirement through the BMAD team

**FR-07, news domains**, as it would travel through the personas:

1. **Mary** finds that editors filter news by topic, and that GDELT Events cannot tell a technology story
   from an economy story. Her brief says: "we need topics, and the GKG feed has themes".
2. **John** writes FR-07 with a testable acceptance: seven domains, many per article, one primary, a warning
   above 40% Unclassified.
3. **Sally** decides the domain filter is the first control on the News Hub, with a count per domain.
4. **Winston** chooses a YAML mapping (themes -> domains) and bridge tables (decisions D4, D5), and records the
   risk "broad themes" (the ICT theme bundle).
5. **Sofia** slices it into stories: semantic file, silver unnesting, gold bridge, contract checks, filter.
6. **Amelia** implements each story and proves it: `gold.dim_domain.matches_semantics`,
   `gold.bridge_article_domain.domain_known`, `gold.fct_articles.domain_coverage`.

## Spec Kit or BMAD?

Both make the **specification** the source of truth and let AI agents plan and build from it; they differ in
shape. [GitHub Spec Kit](https://github.com/github/spec-kit) is a lightweight command flow
(`/speckit-constitution` -> `/speckit-specify` -> `/speckit-plan` -> `/speckit-tasks` -> `/speckit-implement`)
that leaves a small set of files per feature, so it suits a single developer or a small team adding features
to one product. BMAD Method models a whole agile team of personas with hand-offs, reviews and richer artifacts
(brief, PRD, UX spec, architecture, stories), so it suits larger efforts where several roles must agree before
code is written. This repository uses Spec Kit file names and shows the BMAD roles on top: the artifacts are
the same, only the ceremony differs.
