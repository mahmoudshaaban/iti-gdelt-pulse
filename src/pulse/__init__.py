"""GDELT Pulse: the Python code, one subpackage per numbered layer of the project.

    core/        shared: config, GDELT facts, warehouse interface
    contracts/   2-contracts  -> quality checks
    semantics/   3-semantics  -> ontology lookups
    pipelines/   4-pipelines  -> fetch, ingest, build
    agents/      5-agents     -> harness, agents and tools, planner, live Claude, evals
    apps/        6-apps       -> wiring for the terminal, the app and the evals
    platforms/   7-platforms  -> Databricks staging
    ops/         8-ops        -> chaos lab

The numbered folders hold what people read and change (specs, YAML, SQL, prompts, runbooks).
This package holds the code that runs them. Layer 1, `1-specs/`, is documents only.
"""
