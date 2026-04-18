import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from lib.enums import MatchKindEnum, OverlapDispositionEnum, ResolvedFlavorEnum, ResolvedMatchModeEnum
from lib.models import MatchAssessment, PlanItem, RequestEntry, ResolvedRequest, RouteBlueprint, RouteDecision
from lib.reporting import build_plan_report, summarize_plan, warning_detail


class TestReportingModule(unittest.TestCase):
    def _make_plan_item(self) -> PlanItem:
        blueprint = RouteBlueprint(
            match_kind=MatchKindEnum.PREFIX,
            match_value="/bq-demo",
            cluster_name="bq-demo_cluster",
            host_rewrite_literal="backend.example",
            prefix_rewrite=None,
            regex_pattern=None,
            regex_substitution=None,
            timeout="60s",
            env_tag="eng,dev,tst",
            add_filter=True,
        )
        resolved = ResolvedRequest(
            source=RequestEntry(context="/bq-demo", forward_host="backend.example", flavor="bq", match_mode="prefix"),
            context_path="/bq-demo",
            flavor=ResolvedFlavorEnum.BQ,
            match_mode=ResolvedMatchModeEnum.PREFIX,
            cluster_name="bq-demo_cluster",
            cluster_host="backend.example",
            route_blueprints=[blueprint],
        )
        return PlanItem(
            resolved=resolved,
            route_decisions=[
                RouteDecision(
                    blueprint=blueprint,
                    assessment=MatchAssessment(
                        disposition=OverlapDispositionEnum.NONE,
                        existing_clusters=set(),
                    ),
                )
            ],
            cluster_exists=False,
            add_cluster=True,
            warnings=["Existing route(s) for this context point to different cluster(s): old_cluster"],
        )

    def test_warning_detail_assigns_specific_code(self):
        detail = warning_detail("Existing route(s) for this context point to different cluster(s): old_cluster", context="/bq-demo")
        self.assertEqual(detail.code, "existing_route_different_cluster")
        self.assertEqual(detail.context, "/bq-demo")

    def test_warning_detail_parses_match_style_mismatch_details(self):
        detail = warning_detail(
            "Existing route(s) for this context use a different match style than inferred auto mode: /app/demo (inferred path, found existing prefix: /app/demo)",
            context="/app/demo",
        )
        self.assertEqual(detail.code, "existing_route_match_style_differs")
        assert detail.details is not None
        self.assertEqual(detail.details["mismatches"][0]["match_value"], "/app/demo")
        self.assertEqual(detail.details["mismatches"][0]["inferred"], "path")
        self.assertEqual(detail.details["mismatches"][0]["existing"], "prefix")
        self.assertEqual(detail.details["mismatches"][0]["existing_values"], ["/app/demo"])

    def test_summarize_plan_returns_typed_summary(self):
        summary = summarize_plan([self._make_plan_item()])
        self.assertEqual(summary.add_routes, 1)
        self.assertEqual(summary.add_clusters, 1)
        self.assertEqual(summary.warnings, 1)

    def test_build_plan_report_contains_structured_warning_details(self):
        report = build_plan_report([self._make_plan_item()])
        self.assertEqual(report["summary"]["add_routes"], 1)
        self.assertEqual(report["warnings"][0]["code"], "existing_route_different_cluster")
        self.assertEqual(report["items"][0]["warnings_detail"][0]["code"], "existing_route_different_cluster")
        self.assertEqual(report["items"][0]["routes"][0]["assessment"]["disposition"], "none")
        self.assertEqual(report["items"][0]["routes"][0]["assessment"]["blocking"], [])

    def test_build_plan_report_includes_structured_match_style_warning_details(self):
        item = self._make_plan_item()
        item.warnings = [
            "Existing route(s) for this context use a different match style than inferred auto mode: /app/demo (inferred path, found existing prefix: /app/demo)"
        ]
        report = build_plan_report([item])
        warning = report["warnings"][0]
        self.assertEqual(warning["code"], "existing_route_match_style_differs")
        self.assertEqual(warning["details"]["mismatches"][0]["match_value"], "/app/demo")
        self.assertEqual(report["items"][0]["warnings_detail"][0]["details"]["mismatches"][0]["existing"], "prefix")
        self.assertEqual(report["items"][0]["warnings_detail"][0]["details"]["mismatches"][0]["existing_values"], ["/app/demo"])


if __name__ == "__main__":
    unittest.main()
