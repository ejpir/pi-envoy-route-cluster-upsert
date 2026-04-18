from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .enums import (
    CoreStatusEnum,
    NextStepEnum,
    OverlapDispositionEnum,
    OverlapReasonEnum,
    WorkflowErrorKind,
    WorkflowStatusEnum,
)
from .types import ClusterStatus, Flavor, MatchKind, MatchMode, ResolvedFlavor, ResolvedMatchMode, RouteStatus, WarningCode


@dataclass
class RequestEntry:
    context: str
    forward_host: str = ""
    flavor: Flavor = "auto"
    match_mode: MatchMode = "auto"
    env_tag: str | None = None
    add_filter: bool | None = None
    cluster_name: str | None = None
    timeout: str = "60s"
    host_rewrite_literal: str | None = None
    s3_prefix_rewrite: str | None = None
    s3_index_rewrite: str | None = None
    normalization: dict[str, Any] | None = None


@dataclass
class RouteBlueprint:
    match_kind: MatchKind
    match_value: str
    cluster_name: str
    host_rewrite_literal: str | None
    prefix_rewrite: str | None
    regex_pattern: str | None
    regex_substitution: str | None
    timeout: str
    env_tag: str
    add_filter: bool


@dataclass
class ResolvedRequest:
    source: RequestEntry
    context_path: str
    flavor: ResolvedFlavor
    match_mode: ResolvedMatchMode
    cluster_name: str
    cluster_host: str | None
    route_blueprints: list[RouteBlueprint]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class OverlapRef:
    kind: MatchKind
    value: str
    reason: OverlapReasonEnum
    blocking: bool

    def render(self) -> str:
        return f"{self.kind}:{self.value}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MatchAssessment:
    disposition: OverlapDispositionEnum
    existing_clusters: set[str]
    blocking: tuple[OverlapRef, ...] = ()
    safe: tuple[OverlapRef, ...] = ()

    @property
    def exists(self) -> bool:
        return self.disposition == OverlapDispositionEnum.EXISTS

    @property
    def overlaps(self) -> list[str]:
        return [ref.render() for ref in self.blocking]

    @property
    def safe_overlaps(self) -> list[str]:
        return [ref.render() for ref in self.safe]

    @property
    def can_add(self) -> bool:
        return self.disposition in {OverlapDispositionEnum.NONE, OverlapDispositionEnum.SAFE}

    def to_dict(self) -> dict[str, Any]:
        return {
            "disposition": self.disposition,
            "existing_clusters": sorted(self.existing_clusters),
            "blocking": [ref.to_dict() for ref in self.blocking],
            "safe": [ref.to_dict() for ref in self.safe],
        }


@dataclass
class RouteDecision:
    blueprint: RouteBlueprint
    assessment: MatchAssessment

    @property
    def exists(self) -> bool:
        return self.assessment.exists

    @property
    def overlaps(self) -> list[str]:
        return self.assessment.overlaps

    @property
    def safe_overlaps(self) -> list[str]:
        return self.assessment.safe_overlaps

    @property
    def existing_clusters(self) -> set[str]:
        return self.assessment.existing_clusters

    @property
    def add(self) -> bool:
        return self.assessment.can_add


@dataclass
class PlanItem:
    resolved: ResolvedRequest
    route_decisions: list[RouteDecision]
    cluster_exists: bool
    add_cluster: bool
    warnings: list[str] = field(default_factory=list)

    @property
    def add_routes(self) -> list[RouteDecision]:
        return [d for d in self.route_decisions if d.add]

    @property
    def overlap_routes(self) -> list[RouteDecision]:
        return [d for d in self.route_decisions if (not d.exists) and bool(d.overlaps)]

    @property
    def existing_route_clusters(self) -> set[str]:
        clusters: set[str] = set()
        for d in self.route_decisions:
            if d.exists:
                clusters.update(d.existing_clusters)
        return clusters


@dataclass
class PlanSummary:
    add_routes: int
    add_clusters: int
    skipped_route_exists: int
    skipped_route_overlap: int
    warnings: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass
class WarningDetail:
    code: WarningCode
    message: str
    context: str | None = None
    details: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data["context"] is None:
            data.pop("context")
        if data["details"] is None:
            data.pop("details")
        return data


@dataclass
class RouteReportRecord:
    match_kind: MatchKind
    match_value: str
    cluster: str
    status: RouteStatus
    add: bool
    assessment: MatchAssessment

    def to_dict(self) -> dict[str, Any]:
        return {
            "match_kind": self.match_kind,
            "match_value": self.match_value,
            "cluster": self.cluster,
            "status": self.status,
            "add": self.add,
            "assessment": self.assessment.to_dict(),
        }


@dataclass
class PlanItemReport:
    context: str
    flavor: ResolvedFlavor
    match_mode: ResolvedMatchMode
    cluster: str
    cluster_status: ClusterStatus
    cluster_host: str | None
    routes: list[RouteReportRecord]
    warnings: list[str]
    warnings_detail: list[WarningDetail]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["routes"] = [route.to_dict() for route in self.routes]
        data["warnings_detail"] = [detail.to_dict() for detail in self.warnings_detail]
        return data


@dataclass
class RouteAddition:
    context: str
    flavor: ResolvedFlavor
    match_kind: MatchKind
    match_value: str
    cluster: str
    env_tag: str
    yaml: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ClusterAddition:
    name: str
    host: str
    yaml: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlanAdditions:
    routes: list[RouteAddition]
    clusters: list[ClusterAddition]

    def to_dict(self) -> dict[str, Any]:
        return {
            "routes": [route.to_dict() for route in self.routes],
            "clusters": [cluster.to_dict() for cluster in self.clusters],
        }


@dataclass
class PlanReport:
    summary: PlanSummary
    items: list[PlanItemReport]
    additions: PlanAdditions
    warnings: list[WarningDetail]
    normalization: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = {
            "summary": self.summary.to_dict(),
            "items": [item.to_dict() for item in self.items],
            "additions": self.additions.to_dict(),
            "warnings": [warning.to_dict() for warning in self.warnings],
        }
        if self.normalization:
            data["normalization"] = self.normalization
        return data


@dataclass
class JsonErrorPayload:
    status: CoreStatusEnum
    schema_version: str
    error_schema_version: str
    message: str
    changes_required: bool
    next_step: NextStepEnum
    error: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CommandEnvelope:
    return_code: int
    payload: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TransitionOutput:
    from_state: str
    event: str
    to_state: str
    actions: list[str]
    details: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data["details"] is None:
            data.pop("details")
        return data


@dataclass
class WorkflowOutput:
    schema_version: str
    state: str
    status: WorkflowStatusEnum
    template: str
    template_hash: str | None
    request_hash: str | None
    approved: bool
    virtual_host_regex: str
    target_virtual_host: str | None
    transitions: list[TransitionOutput]
    changes_required: bool
    next_step: NextStepEnum
    message: str
    summary: dict[str, Any] | None = None
    warnings: list[dict[str, Any]] | None = None
    additions: dict[str, Any] | None = None
    normalization: list[dict[str, Any]] | None = None
    check: CommandEnvelope | None = None
    apply: CommandEnvelope | None = None
    error_kind: WorkflowErrorKind | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["transitions"] = [t.to_dict() for t in self.transitions]
        if self.check is not None:
            data["check"] = self.check.to_dict()
        if self.apply is not None:
            data["apply"] = self.apply.to_dict()
        return data
