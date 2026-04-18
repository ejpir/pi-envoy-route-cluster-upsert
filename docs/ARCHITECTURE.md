# Architecture

## Overview

The skill is split into thin CLI entrypoints and reusable library modules.

### Entry points

- `scripts/upsert_envoy_proxy_contexts.py`
  - core CLI for planning, previewing, checking, applying, and doctor mode
- `scripts/run_workflow.py`
  - workflow wrapper that enforces the approval state machine

### Library modules

- `scripts/lib/constants.py`
  - defaults and shared constants
- `scripts/lib/enums.py`
  - workflow/core `StrEnum` values
- `scripts/lib/types.py`
  - domain `Literal` aliases
- `scripts/lib/typing_helpers.py`
  - JSON helper aliases/type guards
- `scripts/lib/models.py`
  - dataclasses for requests, plans, reports, workflow output
- `scripts/lib/input_parser.py`
  - text/YAML request parsing and placeholder normalization
- `scripts/lib/planner.py`
  - request resolution, flavor/match inference, and plan assembly
- `scripts/lib/overlap_policy.py`
  - route existence/overlap policy, structured overlap assessments, and trie-backed in-memory route indexing
- `scripts/lib/template_ops.py`
  - template scanning, route/cluster rendering, scoped insertion, atomic writes
- `scripts/lib/reporting.py`
  - summaries, structured warnings, JSON/error payloads
- `scripts/lib/doctor.py`
  - preflight validation checks
- `scripts/lib/workflow_cli.py`
  - workflow CLI argument parsing
- `scripts/lib/workflow_runtime.py`
  - workflow orchestration runtime
- `scripts/workflow_state_machine.py`
  - transition table and result classification

## Dependency direction

Keep dependencies flowing inward:

- entrypoints may import `lib/*`
- workflow runtime may import the state machine
- planner/reporting/template modules should not import CLI modules

## Design rules

- keep `run_workflow.py` thin
- keep `upsert_envoy_proxy_contexts.py` orchestration-only
- prefer dataclasses for structured payloads
- keep overlap reasoning in `overlap_policy.py`; planner should consume structured assessments and translate them to report output
- prefer smart in-memory indexes (exact maps, prefix/path tries, regex literal-prefix buckets) over external databases for route candidate discovery
- prefer enums/literals over free-form status strings
- add unit tests for each new library module
- add integration tests only for end-to-end behavior

## Validation

Recommended checks:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 -m unittest discover "$SKILL_ROOT/tests" -p "test_*.py"
"$SKILL_ROOT/scripts/quality_gate.sh"
```

Static analysis is intended to run from the local typecheck virtualenv:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 -m venv "$SKILL_ROOT/.typecheck-venv"
"$SKILL_ROOT/.typecheck-venv/bin/pip" install mypy pyright
```

Run checks with:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
"$SKILL_ROOT/.typecheck-venv/bin/pyright" \
  -p "$SKILL_ROOT/pyrightconfig.json"

"$SKILL_ROOT/.typecheck-venv/bin/mypy" \
  --config-file "$SKILL_ROOT/mypy.ini" \
  "$SKILL_ROOT/scripts" \
  "$SKILL_ROOT/tests"
```
