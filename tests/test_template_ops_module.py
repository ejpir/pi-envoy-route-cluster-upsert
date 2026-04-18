import sys
import textwrap
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from lib.template_ops import find_virtual_host_block, list_matching_virtual_hosts, require_single_target_virtual_host


class TestTemplateOpsModule(unittest.TestCase):
    def setUp(self):
        self.template_text = textwrap.dedent(
            """
            static_resources:
              listeners:
                - filter_chains:
                    - filters:
                        - typed_config:
                            route_config:
                              virtual_hosts:
                                - name: dtap_test
                                  domains: [test.local]
                                  routes:
                                    - match: { prefix: "/bq-az-zpz" }
                                      route: { cluster: bq-anchor }
                                - name: other
                                  domains: [other.local]
                                  routes:
                                    - match: { prefix: "/x" }
                                      route: { cluster: x }
            """
        ).strip()
        self.config = {
            "static_resources": {
                "listeners": [
                    {"filter_chains": [{"filters": [{"typed_config": {"route_config": {"virtual_hosts": [
                        {"name": "dtap_test", "routes": [{"match": {"prefix": "/bq-az-zpz"}, "route": {"cluster": "bq-anchor"}}]},
                        {"name": "other", "routes": [{"match": {"prefix": "/x"}, "route": {"cluster": "x"}}]},
                    ]}}}]}]}
                ]
            }
        }

    def test_list_matching_virtual_hosts_filters_by_regex(self):
        self.assertEqual(list_matching_virtual_hosts(self.config, r"^dtap_"), ["dtap_test"])

    def test_require_single_target_virtual_host_rejects_ambiguous_matches(self):
        with self.assertRaises(ValueError):
            require_single_target_virtual_host(self.config, r".")

    def test_find_virtual_host_block_returns_routes_slice(self):
        start, end = find_virtual_host_block(self.template_text, "dtap_test")
        block = self.template_text[start:end]
        self.assertIn('/bq-az-zpz', block)
        self.assertNotIn('other.local', block)


if __name__ == "__main__":
    unittest.main()
