import sys
import textwrap
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from lib.input_parser import looks_structured_input, normalize_placeholders, parse_request_text


class TestInputParserModule(unittest.TestCase):
    def test_looks_structured_input_accepts_single_object_yaml(self):
        raw = textwrap.dedent(
            """
            context: /app/demo
            flavor: s3
            forward_host: bucket.s3.eu-west-1.amazonaws.com
            s3_prefix_rewrite: /demo
            """
        ).strip()
        self.assertTrue(looks_structured_input(Path("chat-input.txt"), raw))

    def test_parse_request_text_deduplicates_identical_structured_requests(self):
        raw = textwrap.dedent(
            """
            requests:
              - context: /bq-demo
                flavor: bq
                forward_host: backend.example
              - context: /bq-demo
                flavor: bq
                forward_host: backend.example
            """
        ).strip()
        requests = parse_request_text(raw)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].context, "/bq-demo")

    def test_parse_request_text_accepts_freeform_mail_request(self):
        raw = textwrap.dedent(
            """
            please use the upsert skill

            Request Type:
            Type: Adding a new route

            Routing Details:
            Public Path (base path): /app/mijnnn-accountbeheer
            Forwarded Path: /${otap_stage_lowercase}/callops/bloomreach

            Application Details:
            Application Host Endpoint: https://ew1-${otap_stage_dt_ap}-fe-artifacts-bloomreach.s3.eu-west-1.amazonaws.com
            Application Port: 443
            Protocol: HTTPS

            Environment(s):
            Environment(s) needed: dev,tst,acc,prd
            """
        ).strip()
        requests = parse_request_text(raw)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].context, "/app/mijnnn-accountbeheer")
        self.assertEqual(requests[0].flavor, "s3")
        self.assertEqual(requests[0].match_mode, "path+prefix")
        self.assertEqual(requests[0].forward_host, "ew1-${otap_stage_dt_ap}-fe-artifacts-bloomreach.s3.eu-west-1.amazonaws.com")
        self.assertEqual(requests[0].s3_prefix_rewrite, "/${otap_stage_lowercase}/callops/bloomreach")
        self.assertEqual(requests[0].env_tag, "dev,tst,acc,prd")
        self.assertIsNotNone(requests[0].normalization)
        self.assertEqual(requests[0].normalization["input_type"], "freeform_mail")
        self.assertEqual(requests[0].normalization["archetype"], "s3_path_prefix")

    def test_parse_request_text_accepts_freeform_mail_request_as_safe_regex(self):
        raw = textwrap.dedent(
            """
            please use the upsert skill

            Routing Details:
            Public Path (base path): /app/mijnnn-accountbeheer
            Forwarded Path: /${otap_stage_lowercase}/callops/bloomreach

            Application Details:
            Application Host Endpoint: https://ew1-${otap_stage_dt_ap}-fe-artifacts-bloomreach.s3.eu-west-1.amazonaws.com
            Protocol: HTTPS

            Environment(s) needed: dev,tst,acc,prd
            Auto-append index.html: Yes

            Both trailing path segments and query parameters must be forwarded
            to the S3 origin.
            """
        ).strip()
        requests = parse_request_text(raw)
        self.assertEqual(requests[0].match_mode, "safe_regex_spa")
        self.assertEqual(requests[0].normalization["archetype"], "s3_spa_safe_regex")
        self.assertIn("forward_host points to S3", requests[0].normalization["reasons"])
        self.assertTrue(requests[0].normalization["evidence"]["preserve_query_parameters"])

    def test_parse_request_text_freeform_s3_requires_forwarded_path(self):
        raw = textwrap.dedent(
            """
            Routing Details:
            Public Path (base path): /app/mijnnn-accountbeheer

            Application Details:
            Application Host Endpoint: https://ew1-${otap_stage_dt_ap}-fe-artifacts-bloomreach.s3.eu-west-1.amazonaws.com
            """
        ).strip()
        with self.assertRaisesRegex(ValueError, "forwarded path"):
            parse_request_text(raw)

    def test_normalize_placeholders_warns_when_normalizing_unknown_token(self):
        warnings: list[str] = []
        normalized = normalize_placeholders("host-${otap.stage.letter}", {"known_token"}, warnings, strict=False)
        self.assertEqual(normalized, "host-${otap_stage_letter}")
        self.assertEqual(len(warnings), 1)
        self.assertIn("normalized", warnings[0])


if __name__ == "__main__":
    unittest.main()
