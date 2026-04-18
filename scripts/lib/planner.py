from __future__ import annotations

import re

from .enums import MatchKindEnum, OverlapDispositionEnum, ResolvedFlavorEnum, ResolvedMatchModeEnum
from .input_parser import (
    normalize_cluster_name,
    normalize_context,
    normalize_flavor,
    normalize_match_mode,
    normalize_placeholders,
    validate_env_tag,
)
from .models import MatchAssessment, PlanItem, RequestEntry, ResolvedRequest, RouteBlueprint, RouteDecision
from .overlap_policy import ExistingRouteIndex, assess_route_blueprint
from .types import MatchKind, ResolvedFlavor, ResolvedMatchMode


def infer_flavor(entry: RequestEntry, context_path: str) -> ResolvedFlavor:
    explicit = normalize_flavor(entry.flavor)
    if explicit != "auto":
        return ResolvedFlavorEnum(explicit)
    context_no_slash = context_path.lstrip("/")
    if context_no_slash.startswith("bq-"):
        return ResolvedFlavorEnum.BQ
    if entry.s3_prefix_rewrite or entry.s3_index_rewrite:
        return ResolvedFlavorEnum.S3
    host = (entry.forward_host or "").strip().lower()
    host_rewrite = (entry.host_rewrite_literal or "").strip().lower()
    if host.startswith("/"):
        return ResolvedFlavorEnum.S3
    if "s3." in host or "s3." in host_rewrite:
        return ResolvedFlavorEnum.S3
    return ResolvedFlavorEnum.HTTP


def infer_match_mode(entry: RequestEntry, flavor: ResolvedFlavor, context_path: str) -> ResolvedMatchMode:
    explicit = normalize_match_mode(entry.match_mode)
    if explicit != "auto":
        return ResolvedMatchModeEnum(explicit)
    if flavor == ResolvedFlavorEnum.BQ:
        return ResolvedMatchModeEnum.PREFIX
    if flavor == ResolvedFlavorEnum.S3:
        return ResolvedMatchModeEnum.PATH_PREFIX
    if re.search(r"\.[A-Za-z0-9]{1,8}$", context_path):
        return ResolvedMatchModeEnum.PATH_PREFIX
    if context_path.startswith("/app/"):
        return ResolvedMatchModeEnum.PATH
    return ResolvedMatchModeEnum.PREFIX


def _default_cluster_name(context_path: str) -> str:
    base = context_path.lstrip("/").replace("/", "-")
    base = re.sub(r"[^A-Za-z0-9._-]", "-", base)
    base = re.sub(r"-+", "-", base).strip("-")
    return base + "_cluster"


def _make_index_rewrite(base_rewrite: str) -> str:
    return base_rewrite + "index.html" if base_rewrite.endswith("/") else base_rewrite + "/index.html"


def _match_sequence(match_mode: ResolvedMatchMode) -> list[MatchKind]:
    if match_mode == ResolvedMatchModeEnum.PREFIX:
        return [MatchKindEnum.PREFIX]
    if match_mode == ResolvedMatchModeEnum.PATH:
        return [MatchKindEnum.PATH]
    if match_mode == ResolvedMatchModeEnum.PATH_PREFIX:
        return [MatchKindEnum.PATH, MatchKindEnum.PREFIX]
    raise ValueError(f"Unsupported match_mode: {match_mode}")


def resolve_request(entry: RequestEntry, default_env_tag: str, allowed_placeholders: set[str], strict_placeholders: bool) -> ResolvedRequest:
    warnings: list[str] = []
    context_path = normalize_context(entry.context)
    flavor = infer_flavor(entry, context_path)
    match_mode = infer_match_mode(entry, flavor, context_path)
    env_tag = validate_env_tag(entry.env_tag or default_env_tag)
    timeout = (entry.timeout or "60s").strip()
    forward_host = normalize_placeholders(entry.forward_host, allowed_placeholders, warnings, strict_placeholders)
    host_rewrite_literal_raw = entry.host_rewrite_literal or ""
    host_rewrite_literal = (
        normalize_placeholders(host_rewrite_literal_raw, allowed_placeholders, warnings, strict_placeholders)
        if host_rewrite_literal_raw else None
    )
    s3_prefix_rewrite = (
        normalize_placeholders(entry.s3_prefix_rewrite, allowed_placeholders, warnings, strict_placeholders)
        if entry.s3_prefix_rewrite else None
    )
    s3_index_rewrite = (
        normalize_placeholders(entry.s3_index_rewrite, allowed_placeholders, warnings, strict_placeholders)
        if entry.s3_index_rewrite else None
    )
    route_blueprints: list[RouteBlueprint] = []

    if flavor == ResolvedFlavorEnum.S3:
        cluster_name = normalize_cluster_name(entry.cluster_name or "s3_cluster")
        host_rewrite = host_rewrite_literal or "s3.eu-west-1.amazonaws.com"
        base_rewrite = s3_prefix_rewrite
        if not base_rewrite:
            if forward_host.startswith("/"):
                base_rewrite = forward_host
            else:
                raise ValueError(
                    f"Context {context_path}: s3 route requires s3_prefix_rewrite "
                    f"(or forward_host as path starting with '/')."
                )
        if not base_rewrite.startswith("/"):
            base_rewrite = "/" + base_rewrite
        index_rewrite = s3_index_rewrite or _make_index_rewrite(base_rewrite)
        add_filter = entry.add_filter if entry.add_filter is not None else False

        if match_mode == ResolvedMatchModeEnum.SAFE_REGEX_SPA:
            context_regex = context_path.replace(".", "\\.")
            file_match = f"^{context_regex}(?:/.*)?\\.[^/]+$"
            file_pattern = f"^{context_regex}(/.*)$"
            fallback_match = f"^{context_regex}(?:/[^/.][^/.]*)*/?$"
            fallback_pattern = f"^{context_regex}(.*?)/?$"
            route_blueprints.extend([
                RouteBlueprint(MatchKindEnum.SAFE_REGEX, file_match, cluster_name, host_rewrite, None, file_pattern, f"{base_rewrite}\\1", timeout, env_tag, add_filter),
                RouteBlueprint(MatchKindEnum.SAFE_REGEX, fallback_match, cluster_name, host_rewrite, None, fallback_pattern, f"{base_rewrite}\\1/index.html", timeout, env_tag, add_filter),
            ])
        else:
            for kind in _match_sequence(match_mode):
                rewrite = index_rewrite if kind == MatchKindEnum.PATH else base_rewrite
                route_blueprints.append(
                    RouteBlueprint(kind, context_path, cluster_name, host_rewrite, rewrite, None, None, timeout, env_tag, add_filter)
                )

        cluster_host: str | None
        if cluster_name == "s3_cluster":
            cluster_host = None
        else:
            if not forward_host or forward_host.startswith("/"):
                raise ValueError(f"Context {context_path}: custom s3 cluster '{cluster_name}' needs hostname forward_host")
            cluster_host = forward_host
        return ResolvedRequest(entry, context_path, flavor, match_mode, cluster_name, cluster_host, route_blueprints, warnings)

    if not forward_host:
        raise ValueError(f"Context {context_path}: forward_host is required")
    if forward_host.startswith("/"):
        raise ValueError(
            f"Context {context_path}: forward_host looks like path '{forward_host}'. Use flavor=s3 for path-based rewrites."
        )
    cluster_name = normalize_cluster_name(entry.cluster_name or _default_cluster_name(context_path))
    host_rewrite = host_rewrite_literal or forward_host
    add_filter = entry.add_filter if entry.add_filter is not None else (flavor == ResolvedFlavorEnum.BQ)
    for kind in _match_sequence(match_mode):
        route_blueprints.append(RouteBlueprint(kind, context_path, cluster_name, host_rewrite, None, None, None, timeout, env_tag, add_filter))
    return ResolvedRequest(entry, context_path, flavor, match_mode, cluster_name, forward_host, route_blueprints, warnings)


def _alternate_exact_match_kinds(resolved: ResolvedRequest, blueprint: RouteBlueprint, index: ExistingRouteIndex) -> set[MatchKindEnum]:
    if resolved.source.match_mode != "auto":
        return set()
    family_records = index.context_family_records(blueprint.match_value)
    alternate_kinds = {record.kind for record in family_records if record.kind != blueprint.match_kind}
    if blueprint.match_kind == MatchKindEnum.PATH:
        return {kind for kind in alternate_kinds if kind in {MatchKindEnum.PREFIX, MatchKindEnum.SAFE_REGEX}}
    if blueprint.match_kind == MatchKindEnum.PREFIX:
        return {kind for kind in alternate_kinds if kind in {MatchKindEnum.PATH, MatchKindEnum.SAFE_REGEX}}
    return set()


def _alternate_exact_match_assessment(
    resolved: ResolvedRequest,
    blueprint: RouteBlueprint,
    index: ExistingRouteIndex,
) -> tuple[MatchAssessment | None, dict[MatchKindEnum, set[str]]]:
    alternate_kinds = _alternate_exact_match_kinds(resolved, blueprint, index)
    family_records = index.context_family_records(blueprint.match_value)
    matching_records = [record for record in family_records if record.kind in alternate_kinds]
    existing_clusters = {record.cluster for record in matching_records if record.cluster is not None}
    existing_values_by_kind: dict[MatchKindEnum, set[str]] = {}
    for record in matching_records:
        existing_values_by_kind.setdefault(record.kind, set()).add(record.value)
    if not existing_clusters:
        return None, existing_values_by_kind
    return MatchAssessment(disposition=OverlapDispositionEnum.EXISTS, existing_clusters=existing_clusters), existing_values_by_kind


def build_plan(
    resolved_requests: list[ResolvedRequest],
    existing_prefixes: set[str],
    existing_paths: set[str],
    existing_safe_regexes: set[str],
    prefix_to_clusters: dict[str, set[str]],
    path_to_clusters: dict[str, set[str]],
    safe_regex_to_clusters: dict[str, set[str]],
    existing_cluster_names: set[str],
) -> list[PlanItem]:
    index = ExistingRouteIndex(
        prefixes=set(existing_prefixes),
        paths=set(existing_paths),
        safe_regexes=set(existing_safe_regexes),
        prefix_to_clusters={k: set(v) for k, v in prefix_to_clusters.items()},
        path_to_clusters={k: set(v) for k, v in path_to_clusters.items()},
        safe_regex_to_clusters={k: set(v) for k, v in safe_regex_to_clusters.items()},
    )
    local_cluster_names = set(existing_cluster_names)
    plan: list[PlanItem] = []
    for resolved in resolved_requests:
        decisions: list[RouteDecision] = []
        warnings = list(resolved.warnings)
        match_mode_mismatch_details: dict[str, tuple[set[MatchKindEnum], dict[MatchKindEnum, set[str]]]] = {}
        for blueprint in resolved.route_blueprints:
            assessment = assess_route_blueprint(blueprint, index)
            alternate_assessment, existing_values_by_kind = _alternate_exact_match_assessment(resolved, blueprint, index)
            if alternate_assessment is not None and not assessment.exists:
                assessment = alternate_assessment
                inferred_kinds, existing_details = match_mode_mismatch_details.setdefault(blueprint.match_value, (set(), {}))
                inferred_kinds.add(blueprint.match_kind)
                for existing_kind, existing_values in existing_values_by_kind.items():
                    existing_details.setdefault(existing_kind, set()).update(existing_values)
            decisions.append(RouteDecision(blueprint=blueprint, assessment=assessment))
        if match_mode_mismatch_details:
            detail_parts: list[str] = []
            for match_value in sorted(match_mode_mismatch_details):
                inferred_kinds, existing_details = match_mode_mismatch_details[match_value]
                inferred_text = "/".join(kind.value for kind in sorted(inferred_kinds, key=lambda kind: kind.value))
                existing_text = "/".join(kind.value for kind in sorted(existing_details, key=lambda kind: kind.value))
                existing_value_parts = [
                    " | ".join(sorted(values))
                    for kind, values in sorted(existing_details.items(), key=lambda item: item[0].value)
                    if values
                ]
                if existing_value_parts:
                    detail_parts.append(
                        f"{match_value} (inferred {inferred_text}, found existing {existing_text}: {' | '.join(existing_value_parts)})"
                    )
                else:
                    detail_parts.append(f"{match_value} (inferred {inferred_text}, found existing {existing_text})")
            warnings.append(
                "Existing route(s) for this context use a different match style than inferred auto mode: "
                + "; ".join(detail_parts)
            )
        existing_route_clusters: set[str] = set()
        for d in decisions:
            if d.exists:
                existing_route_clusters.update(d.existing_clusters)
        cluster_exists = resolved.cluster_name in local_cluster_names
        add_cluster = False
        if not cluster_exists:
            if any(d.add for d in decisions):
                add_cluster = resolved.cluster_host is not None
            elif resolved.cluster_name in existing_route_clusters:
                add_cluster = resolved.cluster_host is not None
        if existing_route_clusters and resolved.cluster_name not in existing_route_clusters:
            warnings.append("Existing route(s) for this context point to different cluster(s): " + ", ".join(sorted(existing_route_clusters)))
        if (not cluster_exists) and (not add_cluster) and (resolved.cluster_host is None):
            warnings.append(f"Cluster '{resolved.cluster_name}' is missing but cannot be generated (no cluster host available)")
        item = PlanItem(resolved, decisions, cluster_exists, add_cluster, warnings)
        plan.append(item)
        for d in decisions:
            if not d.add:
                continue
            index.register(d.blueprint)
        if add_cluster:
            local_cluster_names.add(resolved.cluster_name)
    return plan
