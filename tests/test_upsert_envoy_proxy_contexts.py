import json
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any

import yaml


SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "upsert_envoy_proxy_contexts.py"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


Payload = dict[str, Any]


def _json_payload(output: str) -> Payload:
    payload = json.loads(output)
    assert isinstance(payload, dict)
    return payload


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
      clusters:
        - name: bq-az-zpz.seni-zs_cluster
          connect_timeout: 5s
          type: STRICT_DNS
          lb_policy: ROUND_ROBIN
          load_assignment:
            cluster_name: bq-az-zpz.seni-zs_cluster
            endpoints:
              - lb_endpoints:
                  - endpoint:
                      address:
                        socket_address:
                          address: backend-anchor.example
                          port_value: 443
          transport_socket:
            name: envoy.transport_sockets.tls
            typed_config:
              "@type": type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext
          circuit_breakers:
            thresholds:
              - priority: DEFAULT
                max_connections: 1024
                max_pending_requests: 1024
                max_requests: 1024
                max_retries: 3
          upstream_connection_options:
            tcp_keepalive:
              keepalive_time: 300
              keepalive_interval: 30
              keepalive_probes: 3
          common_http_protocol_options:
            idle_timeout: 300s

        - name: bq-existing_cluster
          connect_timeout: 5s
          type: STRICT_DNS
          lb_policy: ROUND_ROBIN
          load_assignment:
            cluster_name: bq-existing_cluster
            endpoints:
              - lb_endpoints:
                  - endpoint:
                      address:
                        socket_address:
                          address: backend-existing.example
                          port_value: 443
          transport_socket:
            name: envoy.transport_sockets.tls
            typed_config:
              "@type": type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext
          circuit_breakers:
            thresholds:
              - priority: DEFAULT
                max_connections: 1024
                max_pending_requests: 1024
                max_requests: 1024
                max_retries: 3
          upstream_connection_options:
            tcp_keepalive:
              keepalive_time: 300
              keepalive_interval: 30
              keepalive_probes: 3
          common_http_protocol_options:
            idle_timeout: 300s
    """
).strip()


def run_script(request_text: str, *extra_args: str, template_text: str = BASE_TEMPLATE) -> tuple[subprocess.CompletedProcess[str], Payload]:
    with tempfile.TemporaryDirectory() as tmpdir:
        template = Path(tmpdir) / "envoy.yaml.template"
        request = Path(tmpdir) / "requests.txt"
        template.write_text(template_text)
        request.write_text(request_text)

        cmd = [
            sys.executable,
            str(SCRIPT_PATH),
            "--request-file",
            str(request),
            "--template",
            str(template),
            "--json",
        ] + list(extra_args)
        result = subprocess.run(cmd, capture_output=True, text=True)

        payload = _json_payload(result.stdout)
        return result, payload


def run_script_with_template(request_text: str, *extra_args: str, template_text: str = BASE_TEMPLATE) -> tuple[subprocess.CompletedProcess[str], Payload, str]:
    with tempfile.TemporaryDirectory() as tmpdir:
        template = Path(tmpdir) / "envoy.yaml.template"
        request = Path(tmpdir) / "requests.txt"
        template.write_text(template_text)
        request.write_text(request_text)

        cmd = [
            sys.executable,
            str(SCRIPT_PATH),
            "--request-file",
            str(request),
            "--template",
            str(template),
            "--json",
        ] + list(extra_args)
        result = subprocess.run(cmd, capture_output=True, text=True)

        payload = _json_payload(result.stdout)
        updated_template = template.read_text(encoding="utf-8")
        return result, payload, updated_template


def run_script_no_json(request_text: str, *extra_args: str, template_text: str = BASE_TEMPLATE) -> tuple[subprocess.CompletedProcess[str], str]:
    with tempfile.TemporaryDirectory() as tmpdir:
        template = Path(tmpdir) / "envoy.yaml.template"
        request = Path(tmpdir) / "requests.txt"
        template.write_text(template_text)
        request.write_text(request_text)

        cmd = [
            sys.executable,
            str(SCRIPT_PATH),
            "--request-file",
            str(request),
            "--template",
            str(template),
        ] + list(extra_args)
        result = subprocess.run(cmd, capture_output=True, text=True)

        return result, result.stdout


class TestUpsertProxyContextJsonOutput(unittest.TestCase):
    """Regression tests for --json output and check-only behavior."""

    def _assert_summary_schema(self, payload):
        self.assertIsInstance(payload, dict)
        self.assertIn("summary", payload)
        self.assertIn("items", payload)
        self.assertIn("status", payload)
        self.assertIn("changes_required", payload)
        self.assertIn("message", payload)
        self.assertIn("schema_version", payload)
        self.assertEqual(payload["schema_version"], "upsert-output-v1")
        self.assertIn("next_step", payload)
        self.assertIsInstance(payload["summary"], dict)
        self.assertIsInstance(payload["items"], list)

        summary = payload["summary"]
        self.assertIn("add_routes", summary)
        self.assertIn("add_clusters", summary)
        self.assertIn("skipped_route_exists", summary)
        self.assertIn("skipped_route_overlap", summary)
        self.assertIn("warnings", summary)

    def test_check_only_passes_when_already_present(self):
        result, payload = run_script(
            "- proxy context: bq-existing with forward host: backend-existing.example\n",
            "--check-only",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertFalse(payload["changes_required"])
        self.assertTrue(payload.get("check_only", False))
        self.assertEqual(payload["next_step"], "none")
        self.assertEqual(payload["summary"]["add_routes"], 0)
        self.assertEqual(payload["summary"]["add_clusters"], 0)
        self.assertEqual(payload["summary"]["skipped_route_exists"], 1)

        item = payload["items"][0]
        self.assertEqual(item["cluster_status"], "skip_exists")
        self.assertEqual(item["routes"][0]["status"], "skip_exists")

        self.assertEqual(payload["additions"]["routes"], [])
        self.assertEqual(payload["additions"]["clusters"], [])

        self._assert_summary_schema(payload)

    def test_check_only_fails_for_missing_context(self):
        result, payload = run_script(
            "- proxy context: bq-new with forward host: backend-new.example\n",
            "--check-only",
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertTrue(payload["changes_required"])
        self.assertEqual(payload["next_step"], "apply")
        self.assertTrue(payload["check_only"])
        self.assertEqual(payload["summary"]["add_routes"], 1)
        self.assertEqual(payload["summary"]["add_clusters"], 1)

        item = payload["items"][0]
        self.assertEqual(item["cluster_status"], "apply")
        self.assertEqual(item["routes"][0]["status"], "apply")
        self.assertEqual(len(payload["additions"]["routes"]), 1)
        self.assertEqual(len(payload["additions"]["clusters"]), 1)
        self.assertIn("- match: { prefix: \"/bq-new\" }", payload["additions"]["routes"][0]["yaml"])
        self.assertIn("- name: bq-new_cluster", payload["additions"]["clusters"][0]["yaml"])

        self._assert_summary_schema(payload)

    def test_check_only_flags_overlap_as_failed(self):
        conflict_template = textwrap.dedent(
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
            """
        ).strip()

        result, payload = run_script(
            "- proxy context: /va with forward host: backend-bq.example\n",
            "--check-only",
            template_text=conflict_template,
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertTrue(payload["summary"]["skipped_route_overlap"] > 0)

        route = payload["items"][0]["routes"][0]
        self.assertEqual(route["status"], "skip_overlap")
        self.assertEqual(route["assessment"]["disposition"], "blocking")
        self.assertTrue(route["assessment"]["blocking"])

        self._assert_summary_schema(payload)

    def test_check_only_auto_mode_recognizes_existing_route_with_different_match_style(self):
        template_text = textwrap.dedent(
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
                                  domains: [test.local]
                                  routes:
                                    - match: { prefix: "/app/demo" }
                                      route:
                                        cluster: demo_cluster
                                        host_rewrite_literal: backend.example
                                        timeout: 60s
              clusters:
                - name: demo_cluster
                  connect_timeout: 5s
                  type: STRICT_DNS
                  lb_policy: ROUND_ROBIN
                  load_assignment:
                    cluster_name: demo_cluster
                    endpoints:
                      - lb_endpoints:
                          - endpoint:
                              address:
                                socket_address:
                                  address: backend.example
                                  port_value: 443
            """
        ).strip()
        result, payload = run_script(
            "- proxy context: /app/demo with forward host: backend.example\n",
            "--check-only",
            "--warn-only",
            template_text=template_text,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertFalse(payload["changes_required"])
        self.assertIn("different match style than inferred auto mode", payload["items"][0]["warnings"][0])
        self.assertIn("/app/demo (inferred path, found existing prefix: /app/demo)", payload["items"][0]["warnings"][0])
        self.assertEqual(payload["items"][0]["routes"][0]["assessment"]["disposition"], "exists")

    def test_check_only_auto_mode_recognizes_existing_path_for_inferred_path_prefix(self):
        template_text = textwrap.dedent(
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
                                  domains: [test.local]
                                  routes:
                                    - match: { path: "/app/demo.js" }
                                      route:
                                        cluster: demo_cluster
                                        host_rewrite_literal: backend.example
                                        timeout: 60s
              clusters:
                - name: demo_cluster
                  connect_timeout: 5s
                  type: STRICT_DNS
                  lb_policy: ROUND_ROBIN
                  load_assignment:
                    cluster_name: demo_cluster
                    endpoints:
                      - lb_endpoints:
                          - endpoint:
                              address:
                                socket_address:
                                  address: backend.example
                                  port_value: 443
            """
        ).strip()
        result, payload = run_script(
            "- proxy context: /app/demo.js with forward host: backend.example\n",
            "--check-only",
            "--warn-only",
            template_text=template_text,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertFalse(payload["changes_required"])
        self.assertIn("different match style than inferred auto mode", payload["items"][0]["warnings"][0])
        self.assertIn("/app/demo.js (inferred prefix, found existing path: /app/demo.js)", payload["items"][0]["warnings"][0])
        self.assertTrue(all(route["assessment"]["disposition"] == "exists" for route in payload["items"][0]["routes"]))

    def test_check_only_allows_more_specific_routes_to_be_placed_above_existing_prefix(self):
        safe_template = textwrap.dedent(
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
                                    - match: { prefix: "/va" }
                                      route:
                                        cluster: cms_adviseur_service
                                        host_rewrite_literal: existing.example
                                        timeout: 60s
            """
        ).strip()

        request = textwrap.dedent(
            """
            requests:
              - context: /va/Beheren-mijn.nn-accounts.htm
                flavor: s3
                match: path+prefix
                forward_host: ew1-dt-fe-artifacts.s3.eu-west-1.amazonaws.com
                s3_prefix_rewrite: /dev/callops
            """
        ).strip()

        result, payload, template = run_script_with_template(
            request,
            "--apply",
            template_text=safe_template,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "applied")
        self.assertEqual(payload["summary"]["skipped_route_overlap"], 0)
        self.assertEqual(payload["summary"]["add_routes"], 2)

        path_pos = template.find('match: { path: "/va/Beheren-mijn.nn-accounts.htm" }')
        prefix_pos = template.find('match: { prefix: "/va/Beheren-mijn.nn-accounts.htm" }')
        va_base_pos = template.find('match: { prefix: "/va" }')
        self.assertTrue(path_pos != -1 and prefix_pos != -1)
        self.assertTrue(path_pos < va_base_pos)
        self.assertTrue(prefix_pos < va_base_pos)

        self._assert_summary_schema(payload)

    def test_json_dry_run_reports_planned_status(self):
        result, payload = run_script(
            "- proxy context: bq-new with forward host: backend-new.example\n",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "planned")
        self.assertTrue(payload["changes_required"])
        self.assertEqual(payload["next_step"], "apply")
        self.assertEqual(payload["summary"]["add_routes"], 1)
        self.assertIn("Dry-run only", payload["message"])

        self._assert_summary_schema(payload)

    def test_preview_outputs_only_additions(self):
        result, output = run_script_no_json(
            "- proxy context: bq-preview with forward host: backend-preview.example\n",
            "--preview",
        )

        self.assertEqual(result.returncode, 2)
        self.assertIn("Planned additions (yaml):", output)
        self.assertIn("- context: /bq-preview [bq] prefix /bq-preview", output)
        self.assertIn('- match: { prefix: "/bq-preview" }', output)
        self.assertIn("- cluster: bq-preview_cluster (host: backend-preview.example)", output)
        self.assertNotIn("Plan:", output)

    def test_json_preview_reports_check_status_when_changes_required(self):
        result, payload = run_script(
            "- proxy context: bq-preview-json with forward host: backend-preview-json.example\n",
            "--preview",
            "--json",
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertTrue(payload["changes_required"])
        self.assertEqual(payload["next_step"], "apply")
        self.assertIn("check_only", payload)
        self.assertTrue(payload["check_only"])
        self.assertEqual(len(payload["additions"]["routes"]), 1)
        self.assertEqual(len(payload["additions"]["clusters"]), 1)

        self._assert_summary_schema(payload)

    def test_json_preview_reports_check_status_when_no_changes_required(self):
        result, payload = run_script(
            "- proxy context: bq-existing with forward host: backend-existing.example\n",
            "--preview",
            "--json",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertFalse(payload["changes_required"])
        self.assertEqual(payload["next_step"], "none")
        self.assertEqual(payload["additions"]["routes"], [])
        self.assertEqual(payload["additions"]["clusters"], [])
        self._assert_summary_schema(payload)

    def test_check_only_safe_regex_mode_is_recognized_existing_routes(self):
        safe_regex_template = textwrap.dedent(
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
                                    - match:
                                        safe_regex:
                                          regex: '^/app/demo(?:/.*)?\\.[^/]+$'
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        regex_rewrite:
                                          pattern:
                                            regex: '^/app/demo(/.*)$'
                                          substitution: '/demo\\1'
                                        timeout: 60s
                                        env_tag: "eng,dev,tst"
                                    - match:
                                        safe_regex:
                                          regex: '^/app/demo(?:/[^/.][^/.]*)*/?$'
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        regex_rewrite:
                                          pattern:
                                            regex: '^/app/demo(.*?)/?$'
                                          substitution: '/demo\\1/index.html'
                                        timeout: 60s
                                        env_tag: "eng,dev,tst"
              clusters:
                - name: s3_cluster
            """
        ).strip()

        request = textwrap.dedent(
            """
            - context: /app/demo
              flavor: s3
              match: safe_regex
              forward_host: s3.amazonaws.com
              s3_prefix_rewrite: /demo
              env_tag: eng,dev,tst
            """
        ).strip()

        result, payload = run_script(
            request,
            "--check-only",
            template_text=safe_regex_template,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["summary"]["add_routes"], 0)
        self.assertEqual(payload["summary"]["skipped_route_exists"], 2)
        item = payload["items"][0]
        self.assertEqual(item["match_mode"], "safe_regex_spa")
        self.assertEqual(len(item["routes"]), 2)
        self.assertTrue(all(route["match_kind"] == "safe_regex" for route in item["routes"]))
        self._assert_summary_schema(payload)

    def test_check_only_auto_mode_recognizes_existing_safe_regex_spa_routes(self):
        safe_regex_template = textwrap.dedent(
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
                                    - match:
                                        safe_regex:
                                          regex: '^/app/demo(?:/.*)?\\.[^/]+$'
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        regex_rewrite:
                                          pattern:
                                            regex: '^/app/demo(/.*)$'
                                          substitution: '/demo\\1'
                                        timeout: 60s
                                        env_tag: "eng,dev,tst"
                                    - match:
                                        safe_regex:
                                          regex: '^/app/demo(?:/[^/.][^/.]*)*/?$'
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        regex_rewrite:
                                          pattern:
                                            regex: '^/app/demo(.*?)/?$'
                                          substitution: '/demo\\1/index.html'
                                        timeout: 60s
                                        env_tag: "eng,dev,tst"
              clusters:
                - name: s3_cluster
            """
        ).strip()

        request = textwrap.dedent(
            """
            - context: /app/demo
              flavor: s3
              forward_host: s3.amazonaws.com
              s3_prefix_rewrite: /demo
              env_tag: eng,dev,tst
            """
        ).strip()

        result, payload = run_script(
            request,
            "--check-only",
            "--warn-only",
            template_text=safe_regex_template,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["summary"]["add_routes"], 0)
        self.assertTrue(all(route["assessment"]["disposition"] == "exists" for route in payload["items"][0]["routes"]))
        self.assertIn("/app/demo (inferred path/prefix, found existing safe_regex: ^/app/demo(?:/.*)?\\.[^/]+$ | ^/app/demo(?:/[^/.][^/.]*)*/?$)", payload["items"][0]["warnings"][0])
        self._assert_summary_schema(payload)

    def test_safe_regex_mode_generates_regex_routes_in_additions(self):
        request = textwrap.dedent(
            """
            - context: /app/demo
              flavor: s3
              match: safe_regex
              forward_host: s3.amazonaws.com
              s3_prefix_rewrite: /demo
              env_tag: eng,dev,tst
            """
        ).strip()

        anchor_template = textwrap.dedent(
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
                                    - match: { prefix: "/app/form" }
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        prefix_rewrite: /demo
                                        timeout: 60s
              clusters:
                - name: s3_cluster
            """
        ).strip()

        result, payload = run_script(
            request,
            "--check-only",
            template_text=anchor_template,
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["summary"]["add_routes"], 2)
        self.assertEqual(payload["summary"]["add_clusters"], 0)
        self.assertEqual(len(payload["additions"]["routes"]), 2)
        self.assertTrue(all(route["match_kind"] == "safe_regex" for route in payload["additions"]["routes"]))
        self.assertIn("safe_regex", payload["additions"]["routes"][0]["yaml"])
        self.assertIn("regex_rewrite", payload["additions"]["routes"][0]["yaml"])

        for addition in payload["additions"]["routes"]:
            lines = textwrap.dedent(addition["yaml"]).splitlines()
            route_block = "\n".join([lines[0]] + [f"  {line}" for line in lines[1:]])
            route_doc = yaml.safe_load("routes:\n" + textwrap.indent(route_block, "  "))
            self.assertIn("routes", route_doc)
            self.assertIsInstance(route_doc["routes"], list)
            self.assertEqual(len(route_doc["routes"]), 1)
            self.assertIn("match", route_doc["routes"][0])
            self.assertIsInstance(route_doc["routes"][0]["match"], dict)
            self.assertIn("safe_regex", route_doc["routes"][0]["match"])
            self.assertIn("route", route_doc["routes"][0]["match"])
            self.assertIsInstance(route_doc["routes"][0]["match"]["route"], dict)
            self.assertIn("cluster", route_doc["routes"][0]["match"]["route"])

        self._assert_summary_schema(payload)

    def test_json_apply_reports_no_change_for_existing_routes(self):
        result, payload = run_script(
            "- proxy context: bq-existing with forward host: backend-existing.example\n",
            "--apply",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "no_change")
        self.assertFalse(payload["changes_required"])
        self.assertEqual(payload["next_step"], "none")
        self.assertFalse(payload.get("applied", True))

        self._assert_summary_schema(payload)

    def test_default_env_tag_when_not_supplied(self):
        result, payload, template_text = run_script_with_template(
            "- proxy context: bq-default with forward host: backend-default.example\n",
            "--apply",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "applied")
        self.assertTrue(payload["changes_required"])
        self.assertEqual(payload["next_step"], "none")

        match = re.search(
            r'- match:\s*\{\s*prefix:\s*"/bq-default"\s*\}.*?\n\s*env_tag:\s*"([^"]+)"',
            template_text,
            re.S,
        )
        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.group(1), "eng,dev,tst")

        self._assert_summary_schema(payload)


class TestUpsertProxyContextQualityImprovements(unittest.TestCase):
    def test_request_text_supports_single_object_yaml(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            template = Path(tmpdir) / "envoy.yaml.template"
            template.write_text(BASE_TEMPLATE, encoding="utf-8")

            cmd = [
                sys.executable,
                str(SCRIPT_PATH),
                "--request-text",
                textwrap.dedent(
                    """
                    context: bq-inline-yaml
                    flavor: bq
                    forward_host: backend-inline-yaml.example
                    """
                ).strip(),
                "--template",
                str(template),
                "--check-only",
                "--json",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)
            payload = json.loads(result.stdout)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["target_virtual_host"], "dtap_test")
        self.assertEqual(payload["summary"]["add_routes"], 1)

    def test_doctor_validates_dtap_virtual_host_and_anchors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            template = Path(tmpdir) / "envoy.yaml.template"
            template.write_text(BASE_TEMPLATE, encoding="utf-8")

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "--template",
                    str(template),
                    "--route-anchor-s3",
                    "/bq-existing",
                    "--route-anchor-http",
                    "/bq-existing",
                    "--cluster-anchor-s3",
                    "bq-existing_cluster",
                    "--cluster-anchor-http",
                    "bq-existing_cluster",
                    "--doctor",
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            payload = json.loads(result.stdout)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "doctor_ok")
        self.assertEqual(payload["target_virtual_host"], "dtap_test")
        self.assertTrue(any(f["kind"] == "route_anchor" and f["ok"] for f in payload["findings"]))

    def test_conflicting_duplicates_fail_with_structured_json_error(self):
        request = textwrap.dedent(
            """
            requests:
              - context: /bq-dup
                flavor: bq
                match: prefix
                forward_host: backend-a.example
              - context: /bq-dup
                flavor: bq
                match: prefix
                forward_host: backend-b.example
            """
        ).strip()

        result, payload = run_script(request, "--check-only")

        self.assertEqual(result.returncode, 1)
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error_schema_version"], "upsert-error-v1")
        self.assertEqual(payload["error"]["code"], "validation_error")
        self.assertIn("Conflicting duplicate request", payload["message"])

    def test_warning_records_include_structured_codes(self):
        request = textwrap.dedent(
            """
            requests:
              - context: /bq-existing
                flavor: bq
                match: prefix
                forward_host: backend-existing.example
                cluster_name: custom-existing-cluster
            """
        ).strip()

        result, payload = run_script(request, "--check-only")

        self.assertEqual(result.returncode, 2)
        self.assertTrue(payload["warnings"])
        self.assertEqual(payload["warnings"][0]["code"], "existing_route_different_cluster")
        self.assertEqual(payload["items"][0]["warnings_detail"][0]["code"], "existing_route_different_cluster")

    def test_warn_only_allows_check_to_pass_with_warnings(self):
        request = textwrap.dedent(
            """
            requests:
              - context: /bq-existing
                flavor: bq
                match: prefix
                forward_host: backend-existing.example
                cluster_name: custom-existing-cluster
            """
        ).strip()

        result_fail, payload_fail = run_script(request, "--check-only")
        self.assertEqual(result_fail.returncode, 2)
        self.assertEqual(payload_fail["status"], "failed")
        self.assertGreater(payload_fail["summary"]["warnings"], 0)

        result_warn, payload_warn = run_script(request, "--check-only", "--warn-only")
        self.assertEqual(result_warn.returncode, 0)
        self.assertEqual(payload_warn["status"], "passed")
        self.assertEqual(payload_warn["warning_policy"], "warn")
        self.assertIn("warnings", payload_warn["message"].lower())

    def test_safe_regex_broader_than_existing_path_is_blocked(self):
        template = textwrap.dedent(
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
                                    - match: { path: "/app/demo/sub" }
                                      route:
                                        cluster: cms_demo_cluster
                                        host_rewrite_literal: existing.example
                                        timeout: 60s
                                    - match: { prefix: "/app/form" }
                                      route:
                                        cluster: s3_cluster
                                        host_rewrite_literal: s3.amazonaws.com
                                        timeout: 60s
              clusters:
                - name: s3_cluster
            """
        ).strip()

        request = textwrap.dedent(
            """
            requests:
              - context: /app/demo
                flavor: s3
                match: safe_regex
                forward_host: s3.amazonaws.com
                s3_prefix_rewrite: /demo
            """
        ).strip()

        result, payload = run_script(request, "--check-only", template_text=template)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "failed")
        self.assertGreater(payload["summary"]["skipped_route_overlap"], 0)
        self.assertEqual(payload["next_step"], "none")
        self.assertTrue(all(route["status"] == "skip_overlap" for route in payload["items"][0]["routes"]))

    def test_safe_regex_more_specific_than_existing_prefix_is_inserted_above(self):
        template = textwrap.dedent(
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
                                    - match: { prefix: "/app" }
                                      route:
                                        cluster: app_cluster
                                        host_rewrite_literal: app.example
                                        timeout: 60s
              clusters:
                - name: s3_cluster
            """
        ).strip()

        request = textwrap.dedent(
            """
            requests:
              - context: /app/demo
                flavor: s3
                match: safe_regex
                forward_host: s3.amazonaws.com
                s3_prefix_rewrite: /demo
            """
        ).strip()

        result, payload, updated_template = run_script_with_template(request, "--apply", template_text=template)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "applied")
        self.assertEqual(payload["summary"]["add_routes"], 2)

        app_prefix_pos = updated_template.find('match: { prefix: "/app" }')
        regex_pos = updated_template.find("safe_regex:")
        self.assertTrue(regex_pos != -1)
        self.assertTrue(regex_pos < app_prefix_pos)
        yaml.safe_load(updated_template)

    def test_json_diff_is_emitted_when_requested(self):
        result, payload = run_script(
            "- proxy context: bq-diff with forward host: backend-diff.example\n",
            "--diff",
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "planned")
        self.assertIn("diff", payload)
        self.assertIn("---", payload["diff"])
        self.assertIn('/bq-diff', payload["diff"])

    def _assert_golden_apply_snapshot(self, case_name: str):
        template_before = (GOLDEN_DIR / f"{case_name}.template.before.yaml").read_text(encoding="utf-8")
        request_text = (GOLDEN_DIR / f"{case_name}.request.txt").read_text(encoding="utf-8")
        expected_after = (GOLDEN_DIR / f"{case_name}.template.after.yaml").read_text(encoding="utf-8")

        result, payload, updated_template = run_script_with_template(
            request_text,
            "--apply",
            template_text=template_before,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["status"], "applied")
        self.assertEqual(updated_template, expected_after)

    def test_golden_apply_snapshot_matches_expected_template_bq(self):
        self._assert_golden_apply_snapshot("bq_new")

    def test_golden_apply_snapshot_matches_expected_template_http(self):
        self._assert_golden_apply_snapshot("http_new")

    def test_golden_apply_snapshot_matches_expected_template_s3(self):
        self._assert_golden_apply_snapshot("s3_new")

    def test_parser_fuzz_like_invalid_lines_return_validation_errors(self):
        invalid_inputs = [
            "- proxy context with no host",
            "just-some-random-text",
            "bq-no-host-only",
            "- proxy context: $bad with forward host: backend.example",
        ]

        for entry in invalid_inputs:
            with self.subTest(entry=entry):
                result, payload = run_script(entry + "\n", "--check-only")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(payload["status"], "error")
                self.assertEqual(payload["error"]["code"], "validation_error")


if __name__ == "__main__":
    unittest.main()
