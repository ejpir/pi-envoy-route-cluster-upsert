#!/usr/bin/env python3
"""State machine for envoy-route-cluster-upsert workflow orchestration.

This module models the chat-safe flow documented in SKILL.md:
INPUT_CAPTURE -> CHECK_OR_PLAN -> (DONE_NO_CHANGE | WAITING_APPROVAL | ERROR)
WAITING_APPROVAL -> APPLY (on approval) -> (DONE_APPLIED | ERROR)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from lib.enums import CoreStatusEnum, NextStepEnum


class WorkflowState(StrEnum):
    INPUT_CAPTURE = "INPUT_CAPTURE"
    CHECK_OR_PLAN = "CHECK_OR_PLAN"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    APPLY = "APPLY"
    DONE_NO_CHANGE = "DONE_NO_CHANGE"
    DONE_APPLIED = "DONE_APPLIED"
    ERROR = "ERROR"


class WorkflowEvent(StrEnum):
    REQUEST_CAPTURED = "request_captured"

    CHECK_PASSED = "check_passed"
    CHECK_REQUIRES_APPLY = "check_requires_apply"
    CHECK_FAILED_MANUAL = "check_failed_manual"
    CHECK_ERROR = "check_error"

    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DEFERRED = "approval_deferred"
    APPROVAL_REJECTED = "approval_rejected"

    APPLY_SUCCEEDED = "apply_succeeded"
    APPLY_FAILED = "apply_failed"


class WorkflowAction(StrEnum):
    RUN_CHECK = "run_check"
    ASK_APPROVAL = "ask_approval"
    RUN_APPLY = "run_apply"
    REPORT_DONE = "report_done"
    REPORT_ERROR = "report_error"
    WAIT_FOR_APPROVAL = "wait_for_approval"


class InvalidTransitionError(ValueError):
    """Raised when an event is not valid for the current state."""


@dataclass(frozen=True)
class TransitionRecord:
    from_state: WorkflowState
    event: WorkflowEvent
    to_state: WorkflowState
    actions: tuple[WorkflowAction, ...]


_TRANSITIONS: dict[tuple[WorkflowState, WorkflowEvent], tuple[WorkflowState, tuple[WorkflowAction, ...]]] = {
    (WorkflowState.INPUT_CAPTURE, WorkflowEvent.REQUEST_CAPTURED): (
        WorkflowState.CHECK_OR_PLAN,
        (WorkflowAction.RUN_CHECK,),
    ),

    (WorkflowState.CHECK_OR_PLAN, WorkflowEvent.CHECK_PASSED): (
        WorkflowState.DONE_NO_CHANGE,
        (WorkflowAction.REPORT_DONE,),
    ),
    (WorkflowState.CHECK_OR_PLAN, WorkflowEvent.CHECK_REQUIRES_APPLY): (
        WorkflowState.WAITING_APPROVAL,
        (WorkflowAction.ASK_APPROVAL,),
    ),
    (WorkflowState.CHECK_OR_PLAN, WorkflowEvent.CHECK_FAILED_MANUAL): (
        WorkflowState.ERROR,
        (WorkflowAction.REPORT_ERROR,),
    ),
    (WorkflowState.CHECK_OR_PLAN, WorkflowEvent.CHECK_ERROR): (
        WorkflowState.ERROR,
        (WorkflowAction.REPORT_ERROR,),
    ),

    (WorkflowState.WAITING_APPROVAL, WorkflowEvent.APPROVAL_DEFERRED): (
        WorkflowState.WAITING_APPROVAL,
        (WorkflowAction.WAIT_FOR_APPROVAL,),
    ),
    (WorkflowState.WAITING_APPROVAL, WorkflowEvent.APPROVAL_GRANTED): (
        WorkflowState.APPLY,
        (WorkflowAction.RUN_APPLY,),
    ),
    (WorkflowState.WAITING_APPROVAL, WorkflowEvent.APPROVAL_REJECTED): (
        WorkflowState.ERROR,
        (WorkflowAction.REPORT_ERROR,),
    ),

    (WorkflowState.APPLY, WorkflowEvent.APPLY_SUCCEEDED): (
        WorkflowState.DONE_APPLIED,
        (WorkflowAction.REPORT_DONE,),
    ),
    (WorkflowState.APPLY, WorkflowEvent.APPLY_FAILED): (
        WorkflowState.ERROR,
        (WorkflowAction.REPORT_ERROR,),
    ),
}


def transition(state: WorkflowState, event: WorkflowEvent) -> TransitionRecord:
    """Apply a single event transition."""
    key = (state, event)
    if key not in _TRANSITIONS:
        raise InvalidTransitionError(f"Invalid transition: state={state.value}, event={event.value}")

    to_state, actions = _TRANSITIONS[key]
    return TransitionRecord(from_state=state, event=event, to_state=to_state, actions=actions)


def classify_check_result(return_code: int, payload: dict[str, Any] | None) -> WorkflowEvent:
    """Classify check-only upsert result into a state-machine event."""
    payload = payload or {}
    status = str(payload.get("status") or "").lower()
    next_step = str(payload.get("next_step") or "").lower()
    changes_required = bool(payload.get("changes_required"))

    if status == CoreStatusEnum.ERROR or return_code == 1:
        return WorkflowEvent.CHECK_ERROR

    if status == CoreStatusEnum.PASSED and not changes_required:
        return WorkflowEvent.CHECK_PASSED

    if next_step == NextStepEnum.APPLY and changes_required:
        return WorkflowEvent.CHECK_REQUIRES_APPLY

    if status == CoreStatusEnum.FAILED and next_step == NextStepEnum.NONE:
        return WorkflowEvent.CHECK_FAILED_MANUAL

    if return_code == 0 and not changes_required:
        return WorkflowEvent.CHECK_PASSED
    if return_code == 2 and next_step == NextStepEnum.APPLY:
        return WorkflowEvent.CHECK_REQUIRES_APPLY
    if return_code == 2:
        return WorkflowEvent.CHECK_FAILED_MANUAL

    return WorkflowEvent.CHECK_ERROR


def classify_apply_result(return_code: int, payload: dict[str, Any] | None) -> WorkflowEvent:
    """Classify apply upsert result into a state-machine event."""
    payload = payload or {}
    status = str(payload.get("status") or "").lower()

    if status == CoreStatusEnum.ERROR or return_code != 0:
        return WorkflowEvent.APPLY_FAILED

    if status in {CoreStatusEnum.APPLIED, CoreStatusEnum.NO_CHANGE}:
        return WorkflowEvent.APPLY_SUCCEEDED

    # Be tolerant if the underlying tool returns a success code with another status.
    return WorkflowEvent.APPLY_SUCCEEDED
