"""GDELT Pulse, the laptop demo. One entry point for everything.

    python iti-gdelt-pulse/run.py                 build if needed, then open the News Hub app (Streamlit)
    python iti-gdelt-pulse/run.py build           (re)build bronze -> silver -> gold and run every data contract check
    python iti-gdelt-pulse/run.py build --online 8   also pull the latest 8 x 15-minute files from GDELT
    python iti-gdelt-pulse/run.py ask "Which MENA countries had the most events?"   [--live]
    python iti-gdelt-pulse/run.py brief           the briefing supervisor writes today's briefing   [--live]
    python iti-gdelt-pulse/run.py chaos corrupt_zip   break a file on purpose (see pulse/chaos.py)
    python iti-gdelt-pulse/run.py triage          the pipeline-ops agent diagnoses and asks to fix   [--live]
    python iti-gdelt-pulse/run.py evals           offline behavioural evals of the agents (5-agents/evals/cases.yaml)
    python iti-gdelt-pulse/run.py chaos clear     remove all faults
    python iti-gdelt-pulse/run.py semantics       regenerate 3-semantics/generated/ (OWL, Unity pages, metric views)
    python iti-gdelt-pulse/run.py contracts       list every data contract check (id, severity, description)
    python iti-gdelt-pulse/run.py sample-focus    maintainers: download the ai_data edition's on-topic sample
    python iti-gdelt-pulse/run.py sources [kind] [--days 7]   fetch blogs, Hacker News, arXiv, HF papers, GDELT DOC
                                                 (3-semantics/sources.yaml) into data/sample_sources/, then run build

--live uses Claude (needs `ant auth login` or ANTHROPIC_API_KEY, costs money). Without it, a scripted
offline planner plays the model, for free.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))               # so `import pulse` works from any folder

from pulse.apps import local  # noqa: E402
from pulse.core.config import ONLINE_DIR  # noqa: E402
from pulse.ops import chaos  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402


def print_trace(trace) -> None:  # type: ignore[no-untyped-def]
    """Show the agent's steps in the terminal: every tool call, its risk level and status."""
    print(f"\n[{trace.agent}] {trace.llm}")
    for s in trace.steps:
        if s["kind"] == "tool":
            print(f"  -> {s['name']} ({s['risk']}, {s['status']}) {json.dumps(s['input'])[:140]}")
    print("\n" + trace.answer + "\n")


def terminal_approval(tool: str, args: dict) -> bool:
    """Human-in-the-loop in the terminal. Anything but 'y' means no."""
    try:
        answer = input(f"\nAPPROVAL NEEDED: {tool}({json.dumps(args)}). Run it? [y/N] ")
    except EOFError:                 # no keyboard (e.g. piped run): the safe default is "no"
        answer = "n"
    return answer.strip().lower() == "y"


def main() -> None:
    p = argparse.ArgumentParser(description="GDELT Pulse laptop demo")
    p.add_argument("command", nargs="?", default="app",
                   choices=["app", "build", "ask", "brief", "chaos", "triage", "evals", "semantics", "contracts",
                            "sample", "sample-focus", "history", "sources"])
    p.add_argument("arg", nargs="?", help="question for ask, fault name (or 'clear') for chaos, kind for sources")
    p.add_argument("--live", action="store_true", help="use Claude instead of the offline planner (costs money)")
    p.add_argument("--online", type=int, default=0, metavar="N", help="with build: fetch the latest N GDELT files first")
    p.add_argument("--yes", action="store_true", help="with triage: approve the re-load without asking")
    p.add_argument("--days", type=int, default=0, metavar="N", help="with sources: the last N days instead of the sample window")
    a = p.parse_args()

    if a.command == "app":
        local.ensure_warehouse()
        # cwd=HERE so Streamlit finds .streamlit/config.toml (the ITI theme)
        subprocess.run([sys.executable, "-m", "streamlit", "run", str(HERE / "6-apps" / "newsroom" / "app.py")],
                       check=False, cwd=HERE)

    elif a.command == "build":
        if a.online:
            from pulse.core.gdelt import recent_timestamps
            from pulse.pipelines.fetch import download_slot

            for ts in recent_timestamps(a.online):          # the whole world, both feeds, nothing thinned
                got = download_slot(ts, ONLINE_DIR)
                print(f"  {ts:%Y-%m-%d %H:%M}: {', '.join(p.name for p in got) or 'not published yet'}")
        result = pipeline.build()
        q = result["quality"]
        print(json.dumps({"files": result["files"], "rows": result["rows"], "checks_passed": f"{q['passed']}/{q['total']}",
                          "failing": [e["id"] for e in q["errors"] + q["warnings"]]}, indent=2))

    elif a.command == "ask":
        print_trace(local.ask("analyst", a.arg or "Which MENA countries had the most events?", a.live))

    elif a.command == "brief":
        print_trace(local.ask("briefing", "Write today's news radar for the Middle East & North Africa and the world.", a.live))

    elif a.command == "chaos":
        if a.arg in (None, "clear"):
            print("removed faults:", chaos.clear())
        else:
            name = chaos.inject(a.arg)
            print(f"broke {name} with {a.arg}: {chaos.FAULTS[a.arg]}")
        result = pipeline.build()
        print("checks failing now:", [e["id"] for e in result["quality"]["errors"] + result["quality"]["warnings"]])

    elif a.command == "triage":
        approve = (lambda tool, args: True) if a.yes else terminal_approval
        print_trace(local.ask("pipeline-ops", "Data quality checks are failing. Diagnose and fix.", a.live, approve))

    elif a.command == "evals":                      # offline behavioural evals: 5-agents/evals/cases.yaml
        from pulse.agents.evals import main as run_evals

        sys.exit(run_evals([a.arg] if a.arg else []))      # optional id prefix, e.g. run.py evals ops-

    elif a.command == "semantics":
        subprocess.run([sys.executable, str(HERE / "3-semantics" / "build.py")], check=True)

    elif a.command == "contracts":
        from pulse.contracts.quality import load_checks

        checks = load_checks()
        for c in checks:
            print(f"  {c.severity:5}  {c.id:55}  {c.description}")
        print(f"\n{len(checks)} checks from {len({c.contract for c in checks})} contracts in 2-contracts/")

    elif a.command == "sample":                     # maintainers only: rebuild the committed sample
        import datetime as dt

        from pulse.core.config import SAMPLE_DIR
        from pulse.pipelines.fetch import build_sample

        build_sample(dt.datetime(2026, 12, 24), days=7, step_hours=6, out_dir=SAMPLE_DIR, keep_one_in=2)

    elif a.command == "sample-focus":               # maintainers only: the default edition's own sample (gkg, on topic)
        import datetime as dt

        from pulse.core import editions
        from pulse.pipelines.fetch import build_focus_sample

        edition = editions.get()
        folder = editions.sample_dir(edition)
        if edition.sample is None or folder is None:
            sys.exit(f"edition {edition.name} has no sample in 3-semantics/editions.yaml")
        got = build_focus_sample(dt.datetime(2026, 12, 24), days=7, out_dir=folder, step_minutes=edition.sample.step_minutes)
        print(f"{len(got)} files written to {folder}")

    elif a.command == "sources":                    # maintainers: the domain sources (needs internet, free, no keys)
        from pulse.pipelines import sources

        kinds = (a.arg,) if a.arg else sources.KINDS
        if not set(kinds) <= set(sources.KINDS):
            sys.exit(f"unknown kind {a.arg!r}; choose from {', '.join(sources.KINDS)}")
        print(json.dumps(sources.run(kinds, days=a.days or None), indent=2))
        print("now run: python run.py build")

    elif a.command == "history":                    # maintainers only: six months of daily topic counts (~2 GB download)
        import datetime as dt

        from pulse.pipelines.history import make_history

        print(json.dumps(make_history(dt.date(2026, 6, 27), dt.date(2026, 12, 23)), indent=2))


if __name__ == "__main__":
    main()
