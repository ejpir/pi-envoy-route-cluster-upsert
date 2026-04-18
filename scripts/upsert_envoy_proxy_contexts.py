#!/usr/bin/env python3
"""Upsert routes/clusters in envoy/docker/envoy.yaml.template."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lib.constants import (
    DEFAULT_CLUSTER_ANCHOR_BQ,
    DEFAULT_CLUSTER_ANCHOR_HTTP,
    DEFAULT_CLUSTER_ANCHOR_S3,
    DEFAULT_ENV_TAG,
    DEFAULT_ENV_TAG_VALIDATOR,
    DEFAULT_ROUTE_ANCHOR_BQ,
    DEFAULT_ROUTE_ANCHOR_HTTP,
    DEFAULT_ROUTE_ANCHOR_S3,
    DEFAULT_TEMPLATE,
    DEFAULT_VALUES_FILE,
    DEFAULT_VIRTUAL_HOST_REGEX,
    JSON_OUTPUT_SCHEMA_VERSION,
    WARNING_POLICY_FAIL,
    WARNING_POLICY_WARN,
)
from lib.doctor import run_doctor
from lib.enums import CoreStatusEnum, NextStepEnum
from lib.input_parser import (
    extract_placeholders_from_template,
    extract_placeholders_from_values,
    parse_request_file,
    parse_request_text,
    validate_env_tag,
)
from lib.planner import build_plan, resolve_request
from lib.reporting import build_json_error_payload, build_plan_report, check_passed, print_plan, print_planned_additions
from lib.template_ops import (
    apply_plan_to_text,
    build_unified_diff,
    extract_existing_clusters,
    extract_existing_routes,
    load_yaml,
    require_single_target_virtual_host,
    write_text_atomic,
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upsert Envoy routes/clusters from proxy-context requests")
    request_group = parser.add_mutually_exclusive_group(required=False)
    request_group.add_argument("--request-file", type=Path, help="Request file (.txt/.yaml). Use '-' to read from stdin.")
    request_group.add_argument("--request-text", help="Inline request text from chat (simple text or structured YAML/JSON)")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE, help=f"Path to envoy template (default: {DEFAULT_TEMPLATE})")
    parser.add_argument("--values-file", type=Path, default=DEFAULT_VALUES_FILE, help=f"Helm values file used to validate/normalize placeholders (default: {DEFAULT_VALUES_FILE})")
    parser.add_argument("--env-tag", default=DEFAULT_ENV_TAG, help=f"Default env_tag for generated routes (default: {DEFAULT_ENV_TAG})")
    parser.add_argument("--strict-placeholders", action="store_true", help="Fail when unknown placeholders are used")
    parser.add_argument("--json", action="store_true", help="Emit JSON output (machine-friendly)")
    parser.add_argument("--diff", action="store_true", help="Include unified diff output for planned/apply changes")
    parser.add_argument("--route-anchor-bq", default=DEFAULT_ROUTE_ANCHOR_BQ)
    parser.add_argument("--route-anchor-s3", default=DEFAULT_ROUTE_ANCHOR_S3)
    parser.add_argument("--route-anchor-http", default=DEFAULT_ROUTE_ANCHOR_HTTP)
    parser.add_argument("--cluster-anchor-bq", default=DEFAULT_CLUSTER_ANCHOR_BQ)
    parser.add_argument("--cluster-anchor-s3", default=DEFAULT_CLUSTER_ANCHOR_S3)
    parser.add_argument("--cluster-anchor-http", default=DEFAULT_CLUSTER_ANCHOR_HTTP)
    parser.add_argument("--virtual-host-regex", default=DEFAULT_VIRTUAL_HOST_REGEX, help=f"Regex for the target virtual host to modify (default: {DEFAULT_VIRTUAL_HOST_REGEX})")
    parser.add_argument("--env-tag-validator", type=Path, default=DEFAULT_ENV_TAG_VALIDATOR, help=f"Optional post-apply validator script (default: {DEFAULT_ENV_TAG_VALIDATOR})")
    action_group = parser.add_mutually_exclusive_group()
    action_group.add_argument("--apply", action="store_true", help="Write changes to template (default: dry-run)")
    action_group.add_argument("--check-only", action="store_true", help="Verify that requests are already present and fail if changes are required")
    action_group.add_argument("--preview", action="store_true", help="Print only YAML additions (compact dry-run preview)")
    action_group.add_argument("--doctor", action="store_true", help="Run preflight checks for virtual-host targeting, anchors, and env_tag validation")
    warning_policy_group = parser.add_mutually_exclusive_group()
    warning_policy_group.add_argument("--fail-on-warnings", dest="warning_policy", action="store_const", const=WARNING_POLICY_FAIL, help="Treat warnings as check failures (default)")
    warning_policy_group.add_argument("--warn-only", dest="warning_policy", action="store_const", const=WARNING_POLICY_WARN, help="Do not fail checks solely due to warnings")
    parser.set_defaults(warning_policy=WARNING_POLICY_FAIL)
    args = parser.parse_args(argv)
    if not args.doctor and args.request_file is None and args.request_text is None:
        parser.error("one of --request-file or --request-text is required unless --doctor is used")
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        default_env_tag = validate_env_tag(args.env_tag)
        template_path: Path = args.template
        if not template_path.exists():
            raise FileNotFoundError(f"Template file not found: {template_path}")
        route_anchor_by_flavor = {"bq": args.route_anchor_bq, "s3": args.route_anchor_s3, "http": args.route_anchor_http}
        cluster_anchor_by_flavor = {"bq": args.cluster_anchor_bq, "s3": args.cluster_anchor_s3, "http": args.cluster_anchor_http}

        if args.doctor:
            payload = run_doctor(template_path=template_path, values_file=args.values_file, virtual_host_regex=args.virtual_host_regex, route_anchor_by_flavor=route_anchor_by_flavor, cluster_anchor_by_flavor=cluster_anchor_by_flavor, validator_path=args.env_tag_validator)
            if args.json:
                print(json.dumps(payload, indent=2))
            else:
                print(f"Doctor target virtual host: {payload['target_virtual_host']}")
                print(payload["message"])
                for finding in payload["findings"]:
                    status = "OK" if finding.get("ok") else "FAIL"
                    detail = finding.get("message", "")
                    print(f"- {status:4s} {finding['kind']}: {detail}".rstrip())
            return 0 if payload["status"] == CoreStatusEnum.DOCTOR_OK else 1

        template_text = template_path.read_text(encoding="utf-8")
        config = load_yaml(template_path)
        target_virtual_host = require_single_target_virtual_host(config, args.virtual_host_regex)
        allowed_placeholders = extract_placeholders_from_template(template_text)
        allowed_placeholders |= extract_placeholders_from_values(args.values_file)
        requests = parse_request_text(args.request_text) if args.request_text is not None else parse_request_file(args.request_file)
        resolved_requests = [resolve_request(entry=req, default_env_tag=default_env_tag, allowed_placeholders=allowed_placeholders, strict_placeholders=args.strict_placeholders) for req in requests]
        existing_prefixes, existing_paths, existing_safe_regexes, prefix_to_clusters, path_to_clusters, safe_regex_to_clusters = extract_existing_routes(config, target_virtual_host)
        existing_cluster_names = extract_existing_clusters(config)
        plan = build_plan(resolved_requests, existing_prefixes, existing_paths, existing_safe_regexes, prefix_to_clusters, path_to_clusters, safe_regex_to_clusters, existing_cluster_names)
        plan_report = build_plan_report(plan)
        plan_report["schema_version"] = JSON_OUTPUT_SCHEMA_VERSION
        plan_report["warning_policy"] = args.warning_policy
        plan_report["virtual_host_regex"] = args.virtual_host_regex
        plan_report["target_virtual_host"] = target_virtual_host
        updated_text = apply_plan_to_text(template_text, plan, route_anchor_by_flavor, cluster_anchor_by_flavor, target_virtual_host)
        changes_required = updated_text != template_text
        diff_text = build_unified_diff(template_text, updated_text, str(template_path)) if args.diff and changes_required else ""
        plan_summary = plan_report["summary"]
        passed = check_passed(plan_summary, args.warning_policy)
        applyable_changes = plan_summary["add_routes"] > 0 or plan_summary["add_clusters"] > 0
        if passed and plan_summary["warnings"] > 0 and args.warning_policy == WARNING_POLICY_WARN:
            check_message = "CHECK PASSED with warnings (warning policy: warn-only)."
        elif passed:
            check_message = "CHECK PASSED: requested routes and clusters already exist. No further action required."
        elif applyable_changes:
            check_message = "CHECK FAILED: requested routes/clusters require changes or contain warnings."
        else:
            check_message = "CHECK FAILED: overlaps/warnings require manual review before apply."
        check_next_step = NextStepEnum.APPLY if applyable_changes else NextStepEnum.NONE

        if args.preview:
            if args.json:
                plan_report.update({"check_only": True, "status": CoreStatusEnum.PASSED if passed else CoreStatusEnum.FAILED, "changes_required": not passed, "next_step": NextStepEnum.NONE if passed else check_next_step, "message": check_message})
                if args.diff:
                    plan_report["diff"] = diff_text
                print(json.dumps(plan_report, indent=2))
                return 0 if passed else 2
            print_planned_additions(plan)
            if args.diff:
                print("\nUnified diff:")
                print(diff_text if diff_text else "(no textual changes)")
            print(f"\n{check_message}")
            return 0 if passed else 2

        if not args.json:
            print_plan(plan)
            if args.diff:
                print("\nUnified diff:")
                print(diff_text if diff_text else "(no textual changes)")

        if args.check_only:
            if args.json:
                plan_report.update({"check_only": True, "status": CoreStatusEnum.PASSED if passed else CoreStatusEnum.FAILED, "changes_required": not passed, "next_step": NextStepEnum.NONE if passed else check_next_step, "message": check_message})
                if args.diff:
                    plan_report["diff"] = diff_text
                print(json.dumps(plan_report, indent=2))
            else:
                print(f"\n{check_message}")
            return 0 if passed else 2

        if changes_required and args.apply:
            write_text_atomic(template_path, updated_text, args.env_tag_validator)

        if args.json:
            plan_report["status"] = (CoreStatusEnum.APPLIED if changes_required else CoreStatusEnum.NO_CHANGE) if args.apply else (CoreStatusEnum.PLANNED if changes_required else CoreStatusEnum.NO_CHANGE)
            plan_report["changes_required"] = changes_required
            plan_report["next_step"] = NextStepEnum.APPLY if (not args.apply and changes_required) else NextStepEnum.NONE
            if args.apply:
                plan_report["message"] = f"Applied changes to {template_path}" if changes_required else "No changes required."
                plan_report["applied"] = bool(changes_required)
            else:
                plan_report["message"] = "Dry-run only. Re-run with --apply to write changes." if changes_required else "No changes required. No further action required."
            if args.diff:
                plan_report["diff"] = diff_text
            print(json.dumps(plan_report, indent=2))
            return 0

        if not changes_required:
            print("\nNo changes required. No further action required.")
            return 0
        print(f"\nApplied changes to {template_path}" if args.apply else "\nDry-run only. Re-run with --apply to write changes.")
        return 0
    except Exception as exc:  # pragma: no cover
        if getattr(args, "json", False):
            print(json.dumps(build_json_error_payload(exc), indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
