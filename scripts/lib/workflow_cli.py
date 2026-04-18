from __future__ import annotations

import argparse
from pathlib import Path

from lib.constants import (
    DEFAULT_CLUSTER_ANCHOR_BQ,
    DEFAULT_CLUSTER_ANCHOR_HTTP,
    DEFAULT_CLUSTER_ANCHOR_S3,
    DEFAULT_ENV_TAG,
    DEFAULT_ROUTE_ANCHOR_BQ,
    DEFAULT_ROUTE_ANCHOR_HTTP,
    DEFAULT_ROUTE_ANCHOR_S3,
    DEFAULT_TEMPLATE,
    DEFAULT_VALUES_FILE,
    DEFAULT_VIRTUAL_HOST_REGEX,
)


def parse_workflow_args(argv: list[str], default_upsert_script: Path) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run envoy route/cluster upsert via state-machine workflow")
    request_group = parser.add_mutually_exclusive_group(required=True)
    request_group.add_argument("--request-file", type=Path, help="Request file (.txt/.yaml). Use '-' for stdin")
    request_group.add_argument("--request-text", help="Inline request text")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--values-file", type=Path, default=DEFAULT_VALUES_FILE)
    parser.add_argument("--env-tag", default=DEFAULT_ENV_TAG)
    parser.add_argument("--strict-placeholders", action="store_true")
    parser.add_argument("--route-anchor-bq", default=DEFAULT_ROUTE_ANCHOR_BQ)
    parser.add_argument("--route-anchor-s3", default=DEFAULT_ROUTE_ANCHOR_S3)
    parser.add_argument("--route-anchor-http", default=DEFAULT_ROUTE_ANCHOR_HTTP)
    parser.add_argument("--cluster-anchor-bq", default=DEFAULT_CLUSTER_ANCHOR_BQ)
    parser.add_argument("--cluster-anchor-s3", default=DEFAULT_CLUSTER_ANCHOR_S3)
    parser.add_argument("--cluster-anchor-http", default=DEFAULT_CLUSTER_ANCHOR_HTTP)
    parser.add_argument("--virtual-host-regex", default=DEFAULT_VIRTUAL_HOST_REGEX)
    parser.add_argument("--diff", action="store_true", help="Include unified diff in check/apply payloads")
    warning_policy_group = parser.add_mutually_exclusive_group()
    warning_policy_group.add_argument("--fail-on-warnings", dest="warning_policy", action="store_const", const="fail")
    warning_policy_group.add_argument("--warn-only", dest="warning_policy", action="store_const", const="warn")
    parser.set_defaults(warning_policy="fail")
    decision_group = parser.add_mutually_exclusive_group()
    decision_group.add_argument("--approve", action="store_true", help="Approve and execute apply after check")
    decision_group.add_argument("--reject", action="store_true", help="Explicitly reject apply when approval is needed")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--state-file", type=Path, help="Optional path to persist/read workflow plan state as JSON")
    parser.add_argument("--upsert-script", type=Path, default=default_upsert_script)
    return parser.parse_args(argv)
