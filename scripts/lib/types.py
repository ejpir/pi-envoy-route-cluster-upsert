from __future__ import annotations

from typing import Literal, TypeAlias

from .enums import MatchKindEnum, ResolvedFlavorEnum, ResolvedMatchModeEnum

Flavor: TypeAlias = Literal["auto", "bq", "s3", "http"]
ResolvedFlavor: TypeAlias = ResolvedFlavorEnum
MatchMode: TypeAlias = Literal["auto", "prefix", "path", "path+prefix", "safe_regex_spa"]
ResolvedMatchMode: TypeAlias = ResolvedMatchModeEnum
MatchKind: TypeAlias = MatchKindEnum
RouteStatus: TypeAlias = Literal["skip_exists", "skip_overlap", "apply", "skip"]
ClusterStatus: TypeAlias = Literal["skip_exists", "apply", "skip"]
WarningCode: TypeAlias = Literal[
    "existing_route_different_cluster",
    "existing_route_match_style_differs",
    "missing_cluster_host",
    "unknown_placeholder_normalized",
    "unknown_placeholder_kept",
    "warning",
]
CoreStatus: TypeAlias = Literal["passed", "failed", "planned", "applied", "no_change", "error", "doctor_ok", "doctor_failed"]
NextStep: TypeAlias = Literal["apply", "none"]
