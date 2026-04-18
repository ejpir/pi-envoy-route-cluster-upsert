import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from lib.enums import MatchKindEnum, OverlapDispositionEnum, OverlapReasonEnum
from lib.models import RouteBlueprint
from lib.overlap_policy import ExistingRouteIndex, assess_route_blueprint


class TestOverlapPolicyModule(unittest.TestCase):
    def _blueprint(self, match_kind: MatchKindEnum, match_value: str) -> RouteBlueprint:
        return RouteBlueprint(
            match_kind=match_kind,
            match_value=match_value,
            cluster_name="demo_cluster",
            host_rewrite_literal="backend.example",
            prefix_rewrite=None,
            regex_pattern=None,
            regex_substitution=None,
            timeout="60s",
            env_tag="eng,dev,tst",
            add_filter=False,
        )

    def test_prefix_under_existing_parent_prefix_is_safe(self):
        index = ExistingRouteIndex(
            prefixes={"/app"},
            paths=set(),
            safe_regexes=set(),
            prefix_to_clusters={"/app": {"existing_cluster"}},
            path_to_clusters={},
            safe_regex_to_clusters={},
        )

        assessment = assess_route_blueprint(
            self._blueprint(MatchKindEnum.PREFIX, "/app/demo"),
            index,
        )

        self.assertEqual(assessment.disposition, OverlapDispositionEnum.SAFE)
        self.assertFalse(assessment.exists)
        self.assertEqual(assessment.existing_clusters, set())
        self.assertEqual(assessment.overlaps, [])
        self.assertEqual(assessment.safe_overlaps, ["prefix:/app"])
        self.assertEqual(assessment.safe[0].reason, OverlapReasonEnum.PARENT_PREFIX_ALREADY_EXISTS)

    def test_broader_prefix_over_existing_child_prefix_is_blocking(self):
        index = ExistingRouteIndex(
            prefixes={"/app/demo"},
            paths=set(),
            safe_regexes=set(),
            prefix_to_clusters={"/app/demo": {"existing_cluster"}},
            path_to_clusters={},
            safe_regex_to_clusters={},
        )

        assessment = assess_route_blueprint(
            self._blueprint(MatchKindEnum.PREFIX, "/app"),
            index,
        )

        self.assertEqual(assessment.disposition, OverlapDispositionEnum.BLOCKING)
        self.assertFalse(assessment.exists)
        self.assertEqual(assessment.overlaps, ["prefix:/app/demo"])
        self.assertEqual(assessment.safe_overlaps, [])
        self.assertEqual(assessment.blocking[0].reason, OverlapReasonEnum.CHILD_PREFIX_ALREADY_EXISTS)

    def test_safe_regex_against_existing_path_is_blocking(self):
        index = ExistingRouteIndex(
            prefixes=set(),
            paths={"/app/demo"},
            safe_regexes=set(),
            prefix_to_clusters={},
            path_to_clusters={"/app/demo": {"existing_cluster"}},
            safe_regex_to_clusters={},
        )

        assessment = assess_route_blueprint(
            self._blueprint(MatchKindEnum.SAFE_REGEX, r"^/app/demo(?:/.*)?$"),
            index,
        )

        self.assertEqual(assessment.disposition, OverlapDispositionEnum.BLOCKING)
        self.assertFalse(assessment.exists)
        self.assertEqual(assessment.overlaps, ["path:/app/demo"])
        self.assertEqual(assessment.safe_overlaps, [])
        self.assertEqual(assessment.blocking[0].reason, OverlapReasonEnum.SAFE_REGEX_WOULD_SHADOW_PATH)

    def test_exact_match_returns_exists_disposition(self):
        index = ExistingRouteIndex(
            prefixes={"/app/demo"},
            paths=set(),
            safe_regexes=set(),
            prefix_to_clusters={"/app/demo": {"existing_cluster"}},
            path_to_clusters={},
            safe_regex_to_clusters={},
        )

        assessment = assess_route_blueprint(self._blueprint(MatchKindEnum.PREFIX, "/app/demo"), index)

        self.assertEqual(assessment.disposition, OverlapDispositionEnum.EXISTS)
        self.assertTrue(assessment.exists)
        self.assertEqual(assessment.existing_clusters, {"existing_cluster"})
        self.assertEqual(assessment.overlaps, [])
        self.assertEqual(assessment.safe_overlaps, [])

    def test_index_exposes_parent_child_and_context_family_queries(self):
        index = ExistingRouteIndex(
            prefixes={"/app", "/app/demo"},
            paths={"/app/demo/file.js"},
            safe_regexes={r"^/app/demo(?:/.*)?$"},
            prefix_to_clusters={"/app": {"parent_cluster"}, "/app/demo": {"child_cluster"}},
            path_to_clusters={"/app/demo/file.js": {"path_cluster"}},
            safe_regex_to_clusters={r"^/app/demo(?:/.*)?$": {"regex_cluster"}},
        )

        self.assertEqual([record.value for record in index.parent_prefix_records("/app/demo/file.js")], ["/app", "/app/demo"])
        self.assertEqual([record.value for record in index.child_prefix_records("/app")], ["/app/demo"])
        self.assertEqual([record.value for record in index.descendant_path_records("/app")], ["/app/demo/file.js"])
        self.assertEqual([record.value for record in index.regex_records_for_literal_prefix("/app/demo")], [r"^/app/demo(?:/.*)?$"])
        self.assertEqual(
            sorted((record.kind.value, record.value) for record in index.context_family_records("/app/demo")),
            [("prefix", "/app/demo"), ("safe_regex", r"^/app/demo(?:/.*)?$")],
        )

    def test_register_tracks_new_route_and_clusters(self):
        index = ExistingRouteIndex(
            prefixes=set(),
            paths=set(),
            safe_regexes=set(),
            prefix_to_clusters={},
            path_to_clusters={},
            safe_regex_to_clusters={},
        )
        blueprint = self._blueprint(MatchKindEnum.PREFIX, "/app/demo")

        index.register(blueprint)

        self.assertTrue(index.contains_exact(MatchKindEnum.PREFIX, "/app/demo"))
        self.assertEqual(index.existing_clusters(MatchKindEnum.PREFIX, "/app/demo"), {"demo_cluster"})


if __name__ == "__main__":
    unittest.main()
