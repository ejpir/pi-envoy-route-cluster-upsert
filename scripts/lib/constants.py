from pathlib import Path

VALID_ENV_TAG_TOKENS = {"all", "dev", "eng", "tst", "acc", "prd", "review", "none"}
VALID_FLAVORS = {"auto", "bq", "s3", "http"}
VALID_MATCH_MODES = {"auto", "prefix", "path", "path+prefix", "safe_regex_spa"}

DEFAULT_ENV_TAG = "eng,dev,tst"
DEFAULT_TEMPLATE = Path("envoy/docker/envoy.yaml.template")
DEFAULT_VALUES_FILE = Path("envoy/helm/values/envoy-dev.yaml")

DEFAULT_ROUTE_ANCHOR_BQ = "/bq-az-zpz"
DEFAULT_ROUTE_ANCHOR_S3 = "/app/form"
DEFAULT_ROUTE_ANCHOR_HTTP = "/app/form"

DEFAULT_CLUSTER_ANCHOR_BQ = "bq-az-zpz.seni-zs_cluster"
DEFAULT_CLUSTER_ANCHOR_HTTP = "envoy_admin"
DEFAULT_CLUSTER_ANCHOR_S3 = "s3_cluster"
DEFAULT_VIRTUAL_HOST_REGEX = "^dtap_"
DEFAULT_ENV_TAG_VALIDATOR = Path("envoy/docker/validate-env-tags-regex.py")

JSON_OUTPUT_SCHEMA_VERSION = "upsert-output-v1"
JSON_ERROR_SCHEMA_VERSION = "upsert-error-v1"

WARNING_POLICY_FAIL = "fail"
WARNING_POLICY_WARN = "warn"

ROUTE_INDENT = " " * 22
CLUSTER_INDENT = " " * 4
