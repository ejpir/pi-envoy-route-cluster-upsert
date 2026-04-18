from __future__ import annotations

import re
from typing import Any, cast

import yaml

from .constants import JSON_ERROR_SCHEMA_VERSION, JSON_OUTPUT_SCHEMA_VERSION, WARNING_POLICY_WARN
from .enums import CoreStatusEnum, NextStepEnum
from .models import (
    ClusterAddition,
    JsonErrorPayload,
    PlanAdditions,
    PlanItem,
    PlanItemReport,
    PlanReport,
    PlanSummary,
    RouteAddition,
    RouteDecision,
    RouteReportRecord,
    WarningDetail,
)
from .statuses import (
    CLUSTER_STATUS_APPLY,
    CLUSTER_STATUS_SKIP,
    CLUSTER_STATUS_SKIP_EXISTS,
    ROUTE_STATUS_APPLY,
    ROUTE_STATUS_SKIP,
    ROUTE_STATUS_SKIP_EXISTS,
    ROUTE_STATUS_SKIP_OVERLAP,
    WARNING_CODE_EXISTING_ROUTE_DIFFERENT_CLUSTER,
    WARNING_CODE_EXISTING_ROUTE_MATCH_STYLE_DIFFERS,
    WARNING_CODE_GENERIC,
    WARNING_CODE_MISSING_CLUSTER_HOST,
    WARNING_CODE_UNKNOWN_PLACEHOLDER_KEPT,
    WARNING_CODE_UNKNOWN_PLACEHOLDER_NORMALIZED,
)
from .template_ops import build_cluster_block, build_route_block
from .types import ClusterStatus, RouteStatus, WarningCode


def route_decision_status(decision: RouteDecision) -> RouteStatus:
    if decision.exists:
        return cast(RouteStatus, ROUTE_STATUS_SKIP_EXISTS)
    if decision.overlaps:
        return cast(RouteStatus, ROUTE_STATUS_SKIP_OVERLAP)
    if decision.add:
        return cast(RouteStatus, ROUTE_STATUS_APPLY)
    return cast(RouteStatus, ROUTE_STATUS_SKIP)


def summarize_plan(plan: list[PlanItem]) -> PlanSummary:
    return PlanSummary(
        add_routes=sum(1 for item in plan for d in item.route_decisions if d.add),
        add_clusters=sum(1 for item in plan if item.add_cluster),
        skipped_route_exists=sum(1 for item in plan for d in item.route_decisions if d.exists),
        skipped_route_overlap=sum(1 for item in plan for d in item.route_decisions if (not d.exists and bool(d.overlaps))),
        warnings=sum(len(item.warnings) for item in plan),
    )


def _parse_match_style_mismatch_details(message: str) -> list[dict[str, Any]]:
    prefix = "Existing route(s) for this context use a different match style than inferred auto mode: "
    if not message.startswith(prefix):
        return []
    suffix = message[len(prefix):]
    details: list[dict[str, Any]] = []
    pattern = re.compile(
        r"(?P<match_value>.+?) \(inferred (?P<inferred>[^,]+), found existing (?P<existing>[^:)]+)(?:: (?P<existing_values>.*))?\)$"
    )
    for part in suffix.split("; "):
        match = pattern.match(part)
        if not match:
            continue
        existing_values_text = match.group("existing_values")
        details.append(
            {
                "match_value": match.group("match_value"),
                "inferred": match.group("inferred"),
                "existing": match.group("existing"),
                "existing_values": [] if not existing_values_text else [value for value in existing_values_text.split(" | ") if value],
            }
        )
    return details


def warning_detail(message: str, context: str | None = None) -> WarningDetail:
    if message.startswith("Existing route(s) for this context point to different cluster(s):"):
        return WarningDetail(code=cast(WarningCode, WARNING_CODE_EXISTING_ROUTE_DIFFERENT_CLUSTER), message=message, context=context)
    if message.startswith("Existing route(s) for this context use a different match style than inferred auto mode:"):
        return WarningDetail(
            code=cast(WarningCode, WARNING_CODE_EXISTING_ROUTE_MATCH_STYLE_DIFFERS),
            message=message,
            context=context,
            details={"mismatches": _parse_match_style_mismatch_details(message)},
        )
    if message.startswith("Cluster '") and "is missing but cannot be generated" in message:
        return WarningDetail(code=cast(WarningCode, WARNING_CODE_MISSING_CLUSTER_HOST), message=message, context=context)
    if message.startswith("Unknown placeholder '") and "normalized to" in message:
        return WarningDetail(code=cast(WarningCode, WARNING_CODE_UNKNOWN_PLACEHOLDER_NORMALIZED), message=message, context=context)
    if message.startswith("Unknown placeholder '") and "kept as-is" in message:
        return WarningDetail(code=cast(WarningCode, WARNING_CODE_UNKNOWN_PLACEHOLDER_KEPT), message=message, context=context)
    return WarningDetail(code=cast(WarningCode, WARNING_CODE_GENERIC), message=message, context=context)


def collect_plan_additions(plan: list[PlanItem]) -> PlanAdditions:
    route_additions: list[RouteAddition] = []
    cluster_additions: list[ClusterAddition] = []
    for item in plan:
        r = item.resolved
        for d in item.route_decisions:
            if d.add:
                route_additions.append(
                    RouteAddition(
                        context=r.context_path,
                        flavor=r.flavor,
                        match_kind=d.blueprint.match_kind,
                        match_value=d.blueprint.match_value,
                        cluster=d.blueprint.cluster_name,
                        env_tag=d.blueprint.env_tag,
                        yaml=build_route_block(d.blueprint),
                    )
                )
        if item.add_cluster and item.resolved.cluster_host:
            cluster_additions.append(
                ClusterAddition(
                    name=item.resolved.cluster_name,
                    host=item.resolved.cluster_host,
                    yaml=build_cluster_block(item.resolved.cluster_name, item.resolved.cluster_host),
                )
            )
    return PlanAdditions(routes=route_additions, clusters=cluster_additions)


def print_additions_section(additions: dict[str, list[dict[str, Any]]]) -> None:
    if additions["routes"]:
        print("Routes:")
        for route in additions["routes"]:
            print(f"- context: {route['context']} [{route['flavor']}] {route['match_kind']} {route['match_value']}")
            for line in route["yaml"].splitlines():
                print(line)
    if additions["clusters"]:
        print("\nClusters:")
        for cluster in additions["clusters"]:
            print(f"- cluster: {cluster['name']} (host: {cluster['host']})")
            for line in cluster["yaml"].splitlines():
                print(line)


def print_planned_additions(plan: list[PlanItem]) -> None:
    additions = collect_plan_additions(plan).to_dict()
    print("\nPlanned additions (yaml):")
    if additions["routes"] or additions["clusters"]:
        print_additions_section(additions)
    else:
        print("  (no additions)")


def build_plan_report(plan: list[PlanItem]) -> dict[str, Any]:
    items: list[PlanItemReport] = []
    warning_details: list[WarningDetail] = []
    normalization: list[dict[str, Any]] = []
    for item in plan:
        r = item.resolved
        route_records = [
            RouteReportRecord(
                match_kind=d.blueprint.match_kind,
                match_value=d.blueprint.match_value,
                cluster=d.blueprint.cluster_name,
                status=route_decision_status(d),
                add=d.add,
                assessment=d.assessment,
            )
            for d in item.route_decisions
        ]
        cluster_status = cast(ClusterStatus, CLUSTER_STATUS_SKIP_EXISTS if item.cluster_exists else (CLUSTER_STATUS_APPLY if item.add_cluster else CLUSTER_STATUS_SKIP))
        item_warning_details = [warning_detail(message, context=r.context_path) for message in item.warnings]
        warning_details.extend(item_warning_details)
        items.append(
            PlanItemReport(
                context=r.context_path,
                flavor=r.flavor,
                match_mode=r.match_mode,
                cluster=r.cluster_name,
                cluster_status=cluster_status,
                cluster_host=item.resolved.cluster_host,
                routes=route_records,
                warnings=item.warnings,
                warnings_detail=item_warning_details,
            )
        )
        if r.source.normalization:
            normalization.append(r.source.normalization)
    report = PlanReport(
        summary=summarize_plan(plan),
        items=items,
        additions=collect_plan_additions(plan),
        warnings=warning_details,
        normalization=normalization or None,
    )
    return report.to_dict()


def print_plan(plan: list[PlanItem]) -> dict[str, int]:
    print("\nPlan:")
    print("-" * 96)
    for item in plan:
        r = item.resolved
        label = f"{r.context_path} [{r.flavor}, {r.match_mode}]"
        for d in item.route_decisions:
            route_label = f"{d.blueprint.match_kind}:{d.blueprint.match_value} -> {d.blueprint.cluster_name}"
            status = "SKIP route (already exists)" if d.exists else ("SKIP route (overlap)" if d.overlaps else "APPLY route")
            print(f"{status:28s} {route_label:62s} | {label}")
            if d.overlaps:
                print(f"{'':28s} overlaps: {', '.join(d.overlaps)}")
        cluster_status = "SKIP cluster (already exists)" if item.cluster_exists else ("APPLY cluster" if item.add_cluster else "SKIP cluster")
        print(f"{cluster_status:28s} {r.cluster_name:62s} | {label}")
        for warning in item.warnings:
            print(f"{'WARN':28s} {warning}")
    print_planned_additions(plan)
    summary = summarize_plan(plan).to_dict()
    print("-" * 96)
    print(f"Summary: add_routes={summary['add_routes']}, add_clusters={summary['add_clusters']}, skipped_route_exists={summary['skipped_route_exists']}, skipped_route_overlap={summary['skipped_route_overlap']}, warnings={summary['warnings']}")
    return summary


def check_passed(plan_summary: dict[str, int], warning_policy: str) -> bool:
    warnings_ok = True if warning_policy == WARNING_POLICY_WARN else (plan_summary["warnings"] == 0)
    return plan_summary["add_routes"] == 0 and plan_summary["add_clusters"] == 0 and plan_summary["skipped_route_overlap"] == 0 and warnings_ok


def error_code_for_exception(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "file_not_found"
    if isinstance(exc, PermissionError):
        return "permission_denied"
    if isinstance(exc, ValueError):
        return "validation_error"
    if isinstance(exc, yaml.YAMLError):
        return "yaml_parse_error"
    if isinstance(exc, RuntimeError):
        return "runtime_error"
    return "internal_error"


def build_json_error_payload(exc: Exception) -> dict[str, Any]:
    payload = JsonErrorPayload(
        status=CoreStatusEnum.ERROR,
        schema_version=JSON_OUTPUT_SCHEMA_VERSION,
        error_schema_version=JSON_ERROR_SCHEMA_VERSION,
        message=str(exc),
        changes_required=False,
        next_step=NextStepEnum.NONE,
        error={
            "code": error_code_for_exception(exc),
            "type": type(exc).__name__,
            "message": str(exc),
        },
    )
    return payload.to_dict()
