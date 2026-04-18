from __future__ import annotations

from enum import StrEnum


class CoreStatusEnum(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    PLANNED = "planned"
    APPLIED = "applied"
    NO_CHANGE = "no_change"
    ERROR = "error"
    DOCTOR_OK = "doctor_ok"
    DOCTOR_FAILED = "doctor_failed"


class NextStepEnum(StrEnum):
    APPLY = "apply"
    NONE = "none"


class WorkflowStatusEnum(StrEnum):
    PASSED = "passed"
    APPLIED = "applied"
    WAITING_APPROVAL = "waiting_approval"
    ERROR = "error"
    RUNNING = "running"


class WorkflowErrorKind(StrEnum):
    CHECK_ERROR = "check_error"
    MANUAL_REVIEW_REQUIRED = "manual_review_required"
    APPROVAL_REJECTED = "approval_rejected"
    APPLY_ERROR = "apply_error"
    INVALID_TRANSITION = "invalid_transition"
    RUNTIME_ERROR = "runtime_error"


class ResolvedFlavorEnum(StrEnum):
    BQ = "bq"
    S3 = "s3"
    HTTP = "http"


class ResolvedMatchModeEnum(StrEnum):
    PREFIX = "prefix"
    PATH = "path"
    PATH_PREFIX = "path+prefix"
    SAFE_REGEX_SPA = "safe_regex_spa"


class MatchKindEnum(StrEnum):
    PREFIX = "prefix"
    PATH = "path"
    SAFE_REGEX = "safe_regex"


class OverlapDispositionEnum(StrEnum):
    EXISTS = "exists"
    BLOCKING = "blocking"
    SAFE = "safe"
    NONE = "none"


class OverlapReasonEnum(StrEnum):
    EXACT_DUPLICATE = "exact_duplicate"
    CHILD_PREFIX_ALREADY_EXISTS = "child_prefix_already_exists"
    PARENT_PREFIX_ALREADY_EXISTS = "parent_prefix_already_exists"
    PATH_UNDER_PREFIX = "path_under_prefix"
    PREFIX_WOULD_SHADOW_PATH = "prefix_would_shadow_path"
    SAFE_REGEX_SAME_LITERAL_PREFIX = "safe_regex_same_literal_prefix"
    SAFE_REGEX_WOULD_SHADOW_PREFIX = "safe_regex_would_shadow_prefix"
    SAFE_REGEX_WOULD_SHADOW_PATH = "safe_regex_would_shadow_path"
    SAFE_REGEX_NESTED_UNDER_EXISTING = "safe_regex_nested_under_existing"
