import importlib.util
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any


SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
WORKFLOW_MODULE_PATH = SCRIPTS_DIR / "workflow_state_machine.py"
WORKFLOW_RUNNER_PATH = SCRIPTS_DIR / "run_workflow.py"


Payload = dict[str, Any]


def _json_payload(output: str) -> Payload:
    payload = json.loads(output)
    assert isinstance(payload, dict)
    return payload


def _load_workflow_module():
    module_name = "workflow_state_machine_for_tests"
    spec = importlib.util.spec_from_file_location(module_name, WORKFLOW_MODULE_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


BASE_TEMPLATE = textwrap.dedent(
    """
    static_resources:
      listeners:
        - address:
            socket_address:
              address: 0.0.0.0
              port_value: 8443
          filter_chains:
            - filters:
                - typed_config:
                    route_config:
                      virtual_hosts:
                        - name: dtap_test
                          domains:
                            - test.local
                          routes:
                            - match: { prefix: "/bq-az-zpz" }
                              route:
                                cluster: bq-az-zpz.seni-zs_cluster
                                host_rewrite_literal: backend-anchor.example
                                timeout: 60s
                            - match: { prefix: "/bq-existing" }
                              route:
                                cluster: bq-existing_cluster
                                host_rewrite_literal: backend-existing.example
                                timeout: 60s
                            - match: { prefix: "/app/form" }
                              route:
                                cluster: s3_cluster
                                host_rewrite_literal: s3.amazonaws.com
                                timeout: 60s
      clusters:
        - name: bq-az-zpz.seni-zs_cluster
        - name: bq-existing_cluster
        - name: s3_cluster
        - name: envoy_admin
    """
).strip()


def run_workflow(request_text: str, *extra_args: str, template_text: str = BASE_TEMPLATE) -> tuple[subprocess.CompletedProcess[str], Payload, str]:
    with tempfile.TemporaryDirectory() as tmpdir:
        template = Path(tmpdir) / "envoy.yaml.template"
        request = Path(tmpdir) / "requests.txt"
        template.write_text(template_text, encoding="utf-8")
        request.write_text(request_text, encoding="utf-8")

        cmd = [
            sys.executable,
            str(WORKFLOW_RUNNER_PATH),
            "--request-file",
            str(request),
            "--template",
            str(template),
            "--json",
        ] + list(extra_args)
        result = subprocess.run(cmd, capture_output=True, text=True)
        payload = _json_payload(result.stdout)
        return result, payload, template.read_text(encoding="utf-8")


class TestWorkflowStateMachineCore(unittest.TestCase):
    def setUp(self):
        self.mod = _load_workflow_module()

    def test_transition_matrix_contains_expected_valid_transitions(self):
        valid = {
            (self.mod.WorkflowState.INPUT_CAPTURE, self.mod.WorkflowEvent.REQUEST_CAPTURED): self.mod.WorkflowState.CHECK_OR_PLAN,
            (self.mod.WorkflowState.CHECK_OR_PLAN, self.mod.WorkflowEvent.CHECK_PASSED): self.mod.WorkflowState.DONE_NO_CHANGE,
            (self.mod.WorkflowState.CHECK_OR_PLAN, self.mod.WorkflowEvent.CHECK_REQUIRES_APPLY): self.mod.WorkflowState.WAITING_APPROVAL,
            (self.mod.WorkflowState.CHECK_OR_PLAN, self.mod.WorkflowEvent.CHECK_FAILED_MANUAL): self.mod.WorkflowState.ERROR,
            (self.mod.WorkflowState.CHECK_OR_PLAN, self.mod.WorkflowEvent.CHECK_ERROR): self.mod.WorkflowState.ERROR,
            (self.mod.WorkflowState.WAITING_APPROVAL, self.mod.WorkflowEvent.APPROVAL_DEFERRED): self.mod.WorkflowState.WAITING_APPROVAL,
            (self.mod.WorkflowState.WAITING_APPROVAL, self.mod.WorkflowEvent.APPROVAL_GRANTED): self.mod.WorkflowState.APPLY,
            (self.mod.WorkflowState.WAITING_APPROVAL, self.mod.WorkflowEvent.APPROVAL_REJECTED): self.mod.WorkflowState.ERROR,
            (self.mod.WorkflowState.APPLY, self.mod.WorkflowEvent.APPLY_SUCCEEDED): self.mod.WorkflowState.DONE_APPLIED,
            (self.mod.WorkflowState.APPLY, self.mod.WorkflowEvent.APPLY_FAILED): self.mod.WorkflowState.ERROR,
        }
        for (state, event), expected in valid.items():
            with self.subTest(state=state, event=event):
                record = self.mod.transition(state, event)
                self.assertEqual(record.to_state, expected)

    def test_happy_path_transitions(self):
        state = self.mod.WorkflowState.INPUT_CAPTURE

        r1 = self.mod.transition(state, self.mod.WorkflowEvent.REQUEST_CAPTURED)
        self.assertEqual(r1.to_state, self.mod.WorkflowState.CHECK_OR_PLAN)

        r2 = self.mod.transition(r1.to_state, self.mod.WorkflowEvent.CHECK_REQUIRES_APPLY)
        self.assertEqual(r2.to_state, self.mod.WorkflowState.WAITING_APPROVAL)

        r3 = self.mod.transition(r2.to_state, self.mod.WorkflowEvent.APPROVAL_GRANTED)
        self.assertEqual(r3.to_state, self.mod.WorkflowState.APPLY)

        r4 = self.mod.transition(r3.to_state, self.mod.WorkflowEvent.APPLY_SUCCEEDED)
        self.assertEqual(r4.to_state, self.mod.WorkflowState.DONE_APPLIED)

    def test_invalid_transition_raises(self):
        with self.assertRaises(self.mod.InvalidTransitionError):
            self.mod.transition(self.mod.WorkflowState.INPUT_CAPTURE, self.mod.WorkflowEvent.APPLY_SUCCEEDED)

    def test_check_result_classification_manual_failure(self):
        event = self.mod.classify_check_result(
            2,
            {
                "status": "failed",
                "changes_required": True,
                "next_step": "none",
            },
        )
        self.assertEqual(event, self.mod.WorkflowEvent.CHECK_FAILED_MANUAL)

    def test_classification_edge_cases(self):
        cases = [
            (self.mod.classify_check_result, (1, {"status": "error"}), self.mod.WorkflowEvent.CHECK_ERROR),
            (self.mod.classify_check_result, (0, {"status": "passed", "changes_required": False}), self.mod.WorkflowEvent.CHECK_PASSED),
            (self.mod.classify_check_result, (2, {"status": "failed", "changes_required": True, "next_step": "apply"}), self.mod.WorkflowEvent.CHECK_REQUIRES_APPLY),
            (self.mod.classify_apply_result, (0, {"status": "applied"}), self.mod.WorkflowEvent.APPLY_SUCCEEDED),
            (self.mod.classify_apply_result, (0, {"status": "no_change"}), self.mod.WorkflowEvent.APPLY_SUCCEEDED),
            (self.mod.classify_apply_result, (1, {"status": "error"}), self.mod.WorkflowEvent.APPLY_FAILED),
        ]
        for func, args, expected in cases:
            with self.subTest(func=func.__name__, args=args):
                self.assertEqual(func(*args), expected)


class TestWorkflowRunnerIntegration(unittest.TestCase):
    def test_done_no_change_when_check_passes(self):
        result, payload, _ = run_workflow(
            "- proxy context: bq-existing with forward host: backend-existing.example\n",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["state"], "DONE_NO_CHANGE")
        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["next_step"], "none")
        self.assertEqual(payload["check"]["payload"]["status"], "passed")

    def test_workflow_output_contract_contains_promoted_fields(self):
        result, payload, _ = run_workflow(
            "- proxy context: bq-workflow-contract with forward host: backend-workflow-contract.example\n",
        )

        self.assertEqual(result.returncode, 2)
        for field in ["state", "status", "transitions", "summary", "warnings", "additions", "request_hash", "template_hash", "target_virtual_host"]:
            self.assertIn(field, payload)
        self.assertEqual(payload["target_virtual_host"], "dtap_test")

    def test_waiting_approval_when_changes_required(self):
        result, payload, _ = run_workflow(
            "- proxy context: bq-workflow-new with forward host: backend-workflow-new.example\n",
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["state"], "WAITING_APPROVAL")
        self.assertEqual(payload["status"], "waiting_approval")
        self.assertEqual(payload["next_step"], "apply")
        self.assertEqual(payload["check"]["payload"]["status"], "failed")
        self.assertIsNone(payload["apply"])

        events = [t["event"] for t in payload["transitions"]]
        self.assertIn("check_requires_apply", events)
        self.assertIn("approval_deferred", events)

    def test_workflow_output_includes_freeform_normalization_metadata(self):
        result, payload, _ = run_workflow(
            textwrap.dedent(
                """
                Routing Details:
                Public Path (base path): /app/demo
                Forwarded Path: /${otap_stage_lowercase}/demo

                Application Details:
                Application Host Endpoint: https://bucket.s3.eu-west-1.amazonaws.com
                Protocol: HTTPS

                Environment(s) needed: dev,tst,acc,prd
                Auto-append index.html: Yes
                Both trailing path segments and query parameters must be forwarded to the S3 origin.
                """
            ).strip()
            + "\n",
        )

        self.assertEqual(result.returncode, 2)
        self.assertIn("normalization", payload)
        self.assertEqual(payload["normalization"][0]["input_type"], "freeform_mail")
        self.assertEqual(payload["normalization"][0]["archetype"], "s3_spa_safe_regex")
        self.assertEqual(payload["check"]["payload"]["normalization"][0]["archetype"], "s3_spa_safe_regex")

    def test_approved_workflow_applies_changes(self):
        result, payload, updated_template = run_workflow(
            "- proxy context: bq-workflow-apply with forward host: backend-workflow-apply.example\n",
            "--approve",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["state"], "DONE_APPLIED")
        self.assertEqual(payload["status"], "applied")
        self.assertIsNotNone(payload["apply"])
        self.assertEqual(payload["apply"]["payload"]["status"], "applied")
        self.assertIn('/bq-workflow-apply', updated_template)

    def test_rejected_workflow_goes_to_error(self):
        result, payload, _ = run_workflow(
            "- proxy context: bq-workflow-reject with forward host: backend-workflow-reject.example\n",
            "--reject",
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["state"], "ERROR")
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error_kind"], "approval_rejected")

    def test_wrapper_surfaces_structured_json_error_for_missing_request_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            template = Path(tmpdir) / "envoy.yaml.template"
            template.write_text(BASE_TEMPLATE, encoding="utf-8")
            missing_request = Path(tmpdir) / "missing.txt"

            result = subprocess.run(
                [
                    sys.executable,
                    str(WORKFLOW_RUNNER_PATH),
                    "--request-file",
                    str(missing_request),
                    "--template",
                    str(template),
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            payload = json.loads(result.stdout)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(payload["state"], "ERROR")
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error_kind"], "runtime_error")
        self.assertIn("Request file not found", payload["transitions"][-1]["details"])

    def test_state_file_handshake_rejects_template_drift_on_approval(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            template = Path(tmpdir) / "envoy.yaml.template"
            request = Path(tmpdir) / "requests.txt"
            state_file = Path(tmpdir) / "workflow-state.json"
            template.write_text(BASE_TEMPLATE, encoding="utf-8")
            request.write_text("- proxy context: bq-workflow-plan with forward host: backend-workflow-plan.example\n", encoding="utf-8")

            first = subprocess.run(
                [
                    sys.executable,
                    str(WORKFLOW_RUNNER_PATH),
                    "--request-file",
                    str(request),
                    "--template",
                    str(template),
                    "--state-file",
                    str(state_file),
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            first_payload = json.loads(first.stdout)
            self.assertEqual(first.returncode, 2)
            self.assertEqual(first_payload["state"], "WAITING_APPROVAL")

            template.write_text(BASE_TEMPLATE + "\n# drift\n", encoding="utf-8")

            second = subprocess.run(
                [
                    sys.executable,
                    str(WORKFLOW_RUNNER_PATH),
                    "--request-file",
                    str(request),
                    "--template",
                    str(template),
                    "--state-file",
                    str(state_file),
                    "--approve",
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            second_payload = json.loads(second.stdout)

        self.assertEqual(second.returncode, 1)
        self.assertEqual(second_payload["state"], "ERROR")
        self.assertEqual(second_payload["error_kind"], "runtime_error")
        self.assertIn("Template hash mismatch", second_payload["transitions"][-1]["details"])

    def test_overlap_manual_review_goes_to_error(self):
        overlap_template = textwrap.dedent(
            """
            static_resources:
              listeners:
                - address:
                    socket_address:
                      address: 0.0.0.0
                      port_value: 8443
                  filter_chains:
                    - filters:
                        - typed_config:
                            route_config:
                              virtual_hosts:
                                - name: dtap_test
                                  domains:
                                    - test.local
                                  routes:
                                    - match: { prefix: "/va/detail" }
                                      route:
                                        cluster: va_cluster
                                        host_rewrite_literal: existing.example
                                        timeout: 60s
              clusters:
                - name: va_cluster
            """
        ).strip()

        result, payload, _ = run_workflow(
            "- proxy context: /va with forward host: backend-broader.example\n",
            template_text=overlap_template,
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["state"], "ERROR")
        self.assertEqual(payload["error_kind"], "manual_review_required")
        self.assertEqual(payload["check"]["payload"]["status"], "failed")
        self.assertEqual(payload["check"]["payload"]["next_step"], "none")


if __name__ == "__main__":
    unittest.main()
