import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from lib.enums import ResolvedFlavorEnum
from lib.models import RequestEntry
from lib.planner import build_plan, infer_flavor, infer_match_mode, resolve_request


class TestPlannerModule(unittest.TestCase):
    def test_infer_flavor_prefers_bq_prefix(self):
        entry = RequestEntry(context="bq-demo", forward_host="backend.example")
        self.assertEqual(infer_flavor(entry, "/bq-demo"), "bq")

    def test_infer_match_mode_for_app_http_defaults_to_path(self):
        entry = RequestEntry(context="/app/demo", forward_host="backend.example", flavor="http")
        self.assertEqual(infer_match_mode(entry, ResolvedFlavorEnum.HTTP, "/app/demo"), "path")

    def test_build_plan_auto_mode_treats_existing_prefix_as_existing_when_it_infers_path(self):
        resolved = resolve_request(
            RequestEntry(context="/app/demo", forward_host="backend.example", flavor="http", match_mode="auto"),
            default_env_tag="eng,dev,tst",
            allowed_placeholders=set(),
            strict_placeholders=False,
        )
        plan = build_plan(
            [resolved],
            existing_prefixes={"/app/demo"},
            existing_paths=set(),
            existing_safe_regexes=set(),
            prefix_to_clusters={"/app/demo": {"demo_cluster"}},
            path_to_clusters={},
            safe_regex_to_clusters={},
            existing_cluster_names={"demo_cluster"},
        )
        self.assertEqual(len(plan), 1)
        self.assertTrue(plan[0].route_decisions[0].exists)
        self.assertFalse(plan[0].route_decisions[0].add)
        self.assertIn("different match style than inferred auto mode", plan[0].warnings[0])
        self.assertIn("/app/demo (inferred path, found existing prefix: /app/demo)", plan[0].warnings[0])

    def test_build_plan_auto_mode_treats_existing_path_as_existing_when_it_infers_path_prefix(self):
        resolved = resolve_request(
            RequestEntry(context="/app/demo.js", forward_host="backend.example", flavor="http", match_mode="auto"),
            default_env_tag="eng,dev,tst",
            allowed_placeholders=set(),
            strict_placeholders=False,
        )
        plan = build_plan(
            [resolved],
            existing_prefixes=set(),
            existing_paths={"/app/demo.js"},
            existing_safe_regexes=set(),
            prefix_to_clusters={},
            path_to_clusters={"/app/demo.js": {"demo_cluster"}},
            safe_regex_to_clusters={},
            existing_cluster_names={"demo_cluster"},
        )
        self.assertEqual(len(plan), 1)
        self.assertTrue(all(decision.exists for decision in plan[0].route_decisions))
        self.assertFalse(any(decision.add for decision in plan[0].route_decisions))
        self.assertIn("different match style than inferred auto mode", plan[0].warnings[0])
        self.assertIn("/app/demo.js (inferred prefix, found existing path: /app/demo.js)", plan[0].warnings[0])

    def test_build_plan_auto_mode_treats_existing_safe_regex_spa_as_existing_when_it_infers_path_prefix(self):
        resolved = resolve_request(
            RequestEntry(context="/app/demo", forward_host="s3.amazonaws.com", flavor="s3", match_mode="auto", s3_prefix_rewrite="/demo"),
            default_env_tag="eng,dev,tst",
            allowed_placeholders=set(),
            strict_placeholders=False,
        )
        plan = build_plan(
            [resolved],
            existing_prefixes=set(),
            existing_paths=set(),
            existing_safe_regexes={
                r"^/app/demo(?:/.*)?\.[^/]+$",
                r"^/app/demo(?:/[^/.][^/.]*)*/?$",
            },
            prefix_to_clusters={},
            path_to_clusters={},
            safe_regex_to_clusters={
                r"^/app/demo(?:/.*)?\.[^/]+$": {"s3_cluster"},
                r"^/app/demo(?:/[^/.][^/.]*)*/?$": {"s3_cluster"},
            },
            existing_cluster_names={"s3_cluster"},
        )
        self.assertEqual(len(plan), 1)
        self.assertTrue(all(decision.exists for decision in plan[0].route_decisions))
        self.assertFalse(any(decision.add for decision in plan[0].route_decisions))
        self.assertIn("different match style than inferred auto mode", plan[0].warnings[0])
        self.assertIn("/app/demo (inferred path/prefix, found existing safe_regex: ^/app/demo(?:/.*)?\\.[^/]+$ | ^/app/demo(?:/[^/.][^/.]*)*/?$)", plan[0].warnings[0])

    def test_build_plan_marks_more_specific_prefix_as_safe_add(self):
        resolved = resolve_request(
            RequestEntry(context="/app/demo", forward_host="backend.example", flavor="http", match_mode="prefix"),
            default_env_tag="eng,dev,tst",
            allowed_placeholders=set(),
            strict_placeholders=False,
        )
        plan = build_plan(
            [resolved],
            existing_prefixes={"/app"},
            existing_paths=set(),
            existing_safe_regexes=set(),
            prefix_to_clusters={"/app": {"app_cluster"}},
            path_to_clusters={},
            safe_regex_to_clusters={},
            existing_cluster_names=set(),
        )
        self.assertEqual(len(plan), 1)
        self.assertTrue(plan[0].route_decisions[0].add)
        self.assertEqual(plan[0].route_decisions[0].safe_overlaps, ["prefix:/app"])


if __name__ == "__main__":
    unittest.main()
