#!/usr/bin/env python3
"""Workflow runner for envoy-route-cluster-upsert."""

from __future__ import annotations

import json
from pathlib import Path

from lib.workflow_cli import parse_workflow_args
from lib.workflow_runtime import print_human, run_workflow, write_json_atomic

DEFAULT_UPSERT_SCRIPT = Path(__file__).resolve().with_name("upsert_envoy_proxy_contexts.py")


def main(argv: list[str]) -> int:
    args = parse_workflow_args(argv, DEFAULT_UPSERT_SCRIPT)
    exit_code, output = run_workflow(args)
    if args.state_file:
        write_json_atomic(args.state_file, output)
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        print_human(output)
    return exit_code


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
