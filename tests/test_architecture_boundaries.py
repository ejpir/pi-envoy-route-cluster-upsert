import sys
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


class TestArchitectureBoundaries(unittest.TestCase):
    def test_run_workflow_entrypoint_is_thin(self):
        text = (SCRIPTS_DIR / "run_workflow.py").read_text(encoding="utf-8")
        self.assertIn("from lib.workflow_cli import parse_workflow_args", text)
        self.assertIn("from lib.workflow_runtime import print_human, run_workflow, write_json_atomic", text)
        self.assertNotIn("subprocess.run", text)
        self.assertNotIn("tempfile.TemporaryDirectory", text)
        self.assertLessEqual(len(text.splitlines()), 40)

    def test_workflow_runtime_owns_orchestration(self):
        text = (SCRIPTS_DIR / "lib" / "workflow_runtime.py").read_text(encoding="utf-8")
        self.assertIn("def run_workflow(args: argparse.Namespace)", text)
        self.assertIn("subprocess.run", text)
        self.assertIn("TemporaryDirectory", text)

    def test_core_entrypoint_imports_library_modules(self):
        text = (SCRIPTS_DIR / "upsert_envoy_proxy_contexts.py").read_text(encoding="utf-8")
        for module in ["lib.doctor", "lib.input_parser", "lib.planner", "lib.reporting", "lib.template_ops"]:
            self.assertIn(module, text)

    def test_planner_delegates_overlap_logic_to_policy_module(self):
        text = (SCRIPTS_DIR / "lib" / "planner.py").read_text(encoding="utf-8")
        self.assertIn("from .overlap_policy import ExistingRouteIndex, assess_route_blueprint", text)
        self.assertNotIn("def _find_prefix_overlaps", text)
        self.assertNotIn("def _find_path_overlaps", text)
        self.assertNotIn("def _find_safe_regex_overlaps", text)


if __name__ == "__main__":
    unittest.main()
