from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

import yaml

from .constants import CLUSTER_INDENT, ROUTE_INDENT
from .enums import ResolvedFlavorEnum
from .models import PlanItem, RouteBlueprint, RouteDecision


def compile_virtual_host_pattern(virtual_host_regex: str) -> re.Pattern[str]:
    try:
        return re.compile(virtual_host_regex)
    except re.error as exc:
        raise ValueError(f"Invalid virtual-host regex '{virtual_host_regex}': {exc}") from exc


def list_matching_virtual_hosts(config: dict, virtual_host_regex: str) -> list[str]:
    pattern = compile_virtual_host_pattern(virtual_host_regex)
    matches: list[str] = []
    listeners = config.get("static_resources", {}).get("listeners", [])
    for listener in listeners:
        for filter_chain in listener.get("filter_chains", []):
            for network_filter in filter_chain.get("filters", []):
                typed_config = network_filter.get("typed_config", {})
                route_config = typed_config.get("route_config", {})
                for vhost in route_config.get("virtual_hosts", []):
                    name = vhost.get("name")
                    if isinstance(name, str) and pattern.search(name):
                        matches.append(name)
    return matches


def require_single_target_virtual_host(config: dict, virtual_host_regex: str) -> str:
    matches = list_matching_virtual_hosts(config, virtual_host_regex)
    if not matches:
        raise ValueError(
            f"No virtual hosts matched regex '{virtual_host_regex}'. Use --virtual-host-regex to target the intended dtap_ virtual host."
        )
    if len(matches) > 1:
        raise ValueError(
            f"Virtual-host regex '{virtual_host_regex}' matched multiple virtual hosts: {', '.join(matches)}. Use a more specific --virtual-host-regex."
        )
    return matches[0]


def _mapping_pairs(node: yaml.nodes.Node | None) -> list[tuple[yaml.nodes.Node, yaml.nodes.Node]]:
    if isinstance(node, yaml.nodes.MappingNode):
        return list(node.value)
    return []


def _mapping_get(node: yaml.nodes.Node | None, key: str) -> yaml.nodes.Node | None:
    for key_node, value_node in _mapping_pairs(node):
        if isinstance(key_node, yaml.nodes.ScalarNode) and key_node.value == key:
            return value_node
    return None


def _scalar_value(node: yaml.nodes.Node | None) -> str | None:
    if isinstance(node, yaml.nodes.ScalarNode):
        return node.value
    return None


def find_virtual_host_block(text: str, virtual_host_name: str) -> tuple[int, int]:
    root = yaml.compose(text)
    if root is None:
        raise ValueError("Template YAML is empty")
    static_resources = _mapping_get(root, "static_resources")
    listeners = _mapping_get(static_resources, "listeners")
    if not isinstance(listeners, yaml.nodes.SequenceNode):
        raise ValueError("Template does not contain static_resources.listeners")
    for listener in listeners.value:
        filter_chains = _mapping_get(listener, "filter_chains")
        if not isinstance(filter_chains, yaml.nodes.SequenceNode):
            continue
        for filter_chain in filter_chains.value:
            filters = _mapping_get(filter_chain, "filters")
            if not isinstance(filters, yaml.nodes.SequenceNode):
                continue
            for network_filter in filters.value:
                typed_config = _mapping_get(network_filter, "typed_config")
                route_config = _mapping_get(typed_config, "route_config")
                virtual_hosts = _mapping_get(route_config, "virtual_hosts")
                if not isinstance(virtual_hosts, yaml.nodes.SequenceNode):
                    continue
                for vhost in virtual_hosts.value:
                    name = _scalar_value(_mapping_get(vhost, "name"))
                    if name != virtual_host_name:
                        continue
                    routes = _mapping_get(vhost, "routes")
                    if not isinstance(routes, yaml.nodes.SequenceNode):
                        raise ValueError(f"Virtual host '{virtual_host_name}' does not contain a routes list")
                    start_index = text.rfind("\n", 0, routes.start_mark.index) + 1
                    return start_index, routes.end_mark.index
    raise ValueError(f"Could not locate routes block for virtual host '{virtual_host_name}'")


def load_yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuntimeError(f"Failed to parse YAML template: {exc}") from exc


def extract_existing_routes(config: dict, virtual_host_name: str) -> tuple[set[str], set[str], set[str], dict[str, set[str]], dict[str, set[str]], dict[str, set[str]]]:
    prefixes: set[str] = set()
    paths: set[str] = set()
    safe_regexes: set[str] = set()
    prefix_to_clusters: dict[str, set[str]] = {}
    path_to_clusters: dict[str, set[str]] = {}
    safe_regex_to_clusters: dict[str, set[str]] = {}
    listeners = config.get("static_resources", {}).get("listeners", [])
    for listener in listeners:
        for filter_chain in listener.get("filter_chains", []):
            for network_filter in filter_chain.get("filters", []):
                typed_config = network_filter.get("typed_config", {})
                route_config = typed_config.get("route_config", {})
                for vhost in route_config.get("virtual_hosts", []):
                    if vhost.get("name") != virtual_host_name:
                        continue
                    for route in vhost.get("routes", []):
                        match = route.get("match", {})
                        if not isinstance(match, dict):
                            continue
                        route_cluster: str | None = None
                        route_action = route.get("route", {})
                        if isinstance(route_action, dict):
                            c = route_action.get("cluster")
                            if isinstance(c, str):
                                route_cluster = c
                        prefix = match.get("prefix")
                        if isinstance(prefix, str):
                            prefixes.add(prefix)
                            if route_cluster:
                                prefix_to_clusters.setdefault(prefix, set()).add(route_cluster)
                        path = match.get("path")
                        if isinstance(path, str):
                            paths.add(path)
                            if route_cluster:
                                path_to_clusters.setdefault(path, set()).add(route_cluster)
                        safe_regex_match = match.get("safe_regex")
                        if isinstance(safe_regex_match, dict):
                            safe_regex = safe_regex_match.get("regex")
                            if isinstance(safe_regex, str):
                                safe_regexes.add(safe_regex)
                                if route_cluster:
                                    safe_regex_to_clusters.setdefault(safe_regex, set()).add(route_cluster)
    return prefixes, paths, safe_regexes, prefix_to_clusters, path_to_clusters, safe_regex_to_clusters


def extract_existing_clusters(config: dict) -> set[str]:
    names: set[str] = set()
    for cluster in config.get("static_resources", {}).get("clusters", []):
        name = cluster.get("name")
        if isinstance(name, str):
            names.add(name)
    return names


def yaml_single_quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_route_block(blueprint: RouteBlueprint) -> str:
    if blueprint.match_kind == "safe_regex":
        lines = [
            f"{ROUTE_INDENT}- match:",
            f"{ROUTE_INDENT}  safe_regex:",
            f"{ROUTE_INDENT}    regex: {yaml_single_quoted(blueprint.match_value)}",
            f"{ROUTE_INDENT}  route:",
            f"{ROUTE_INDENT}    cluster: {blueprint.cluster_name}",
        ]
        if blueprint.host_rewrite_literal:
            lines.append(f"{ROUTE_INDENT}    host_rewrite_literal: {blueprint.host_rewrite_literal}")
        if blueprint.regex_pattern is not None and blueprint.regex_substitution is not None:
            lines.extend([
                f"{ROUTE_INDENT}    regex_rewrite:",
                f"{ROUTE_INDENT}      pattern:",
                f"{ROUTE_INDENT}        regex: {yaml_single_quoted(blueprint.regex_pattern)}",
                f"{ROUTE_INDENT}      substitution: {yaml_single_quoted(blueprint.regex_substitution)}",
            ])
        lines.append(f"{ROUTE_INDENT}    timeout: {blueprint.timeout}")
    else:
        lines = [
            f'{ROUTE_INDENT}- match: {{ {blueprint.match_kind}: "{blueprint.match_value}" }}',
            f"{ROUTE_INDENT}  route:",
            f"{ROUTE_INDENT}    cluster: {blueprint.cluster_name}",
        ]
        if blueprint.host_rewrite_literal:
            lines.append(f"{ROUTE_INDENT}    host_rewrite_literal: {blueprint.host_rewrite_literal}")
        if blueprint.prefix_rewrite:
            lines.append(f"{ROUTE_INDENT}    prefix_rewrite: {blueprint.prefix_rewrite}")
        lines.append(f"{ROUTE_INDENT}    timeout: {blueprint.timeout}")
    if blueprint.add_filter:
        lines.extend([
            f"{ROUTE_INDENT}  typed_per_filter_config:",
            f"{ROUTE_INDENT}    cookie_session_isolation:",
            f'{ROUTE_INDENT}      "@type": "type.googleapis.com/envoy.extensions.filters.http.lua.v3.LuaPerRoute"',
            f"{ROUTE_INDENT}      source_code:",
            f'{ROUTE_INDENT}        filename: "/etc/envoy/lua/cookie-session-isolation.lua"',
        ])
    lines.append(f'{ROUTE_INDENT}  env_tag: "{blueprint.env_tag}"')
    return "\n".join(lines)


def reindent_route_block(route_block: str, route_indent: str) -> str:
    if route_indent == ROUTE_INDENT:
        return route_block
    adjusted_lines: list[str] = []
    for line in route_block.splitlines():
        if line.startswith(ROUTE_INDENT):
            adjusted_lines.append(route_indent + line[len(ROUTE_INDENT):])
        else:
            adjusted_lines.append(line)
    return "\n".join(adjusted_lines)


def build_cluster_block(cluster_name: str, host: str) -> str:
    lines = [
        f"{CLUSTER_INDENT}- name: {cluster_name}",
        f"{CLUSTER_INDENT}  connect_timeout: 5s",
        f"{CLUSTER_INDENT}  type: STRICT_DNS",
        f"{CLUSTER_INDENT}  lb_policy: ROUND_ROBIN",
        f"{CLUSTER_INDENT}  load_assignment:",
        f"{CLUSTER_INDENT}    cluster_name: {cluster_name}",
        f"{CLUSTER_INDENT}    endpoints:",
        f"{CLUSTER_INDENT}      - lb_endpoints:",
        f"{CLUSTER_INDENT}          - endpoint:",
        f"{CLUSTER_INDENT}              address:",
        f"{CLUSTER_INDENT}                socket_address:",
        f"{CLUSTER_INDENT}                  address: {host}",
        f"{CLUSTER_INDENT}                  port_value: 443",
        f"{CLUSTER_INDENT}  transport_socket:",
        f"{CLUSTER_INDENT}    name: envoy.transport_sockets.tls",
        f"{CLUSTER_INDENT}    typed_config:",
        f'{CLUSTER_INDENT}      "@type": type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext',
        f"{CLUSTER_INDENT}      sni: {host}",
        f"{CLUSTER_INDENT}  circuit_breakers:",
        f"{CLUSTER_INDENT}    thresholds:",
        f"{CLUSTER_INDENT}      - priority: DEFAULT",
        f"{CLUSTER_INDENT}        max_connections: 1024        # Limit total connections per Envoy pod",
        f"{CLUSTER_INDENT}        max_pending_requests: 1024   # Limit queued requests",
        f"{CLUSTER_INDENT}        max_requests: 1024           # Limit concurrent requests",
        f"{CLUSTER_INDENT}        max_retries: 3               # Limit retry attempts",
        f"{CLUSTER_INDENT}  upstream_connection_options:",
        f"{CLUSTER_INDENT}    tcp_keepalive:",
        f"{CLUSTER_INDENT}      keepalive_time: 300      # Start probing after 5 minutes idle",
        f"{CLUSTER_INDENT}      keepalive_interval: 30   # Probe every 30 seconds",
        f"{CLUSTER_INDENT}      keepalive_probes: 3      # Close after 3 failed probes",
        f"{CLUSTER_INDENT}  common_http_protocol_options:",
        f"{CLUSTER_INDENT}    idle_timeout: 300s  # Close idle connections after 5 minutes",
    ]
    return "\n".join(lines)


def _unquote_yaml_scalar(raw_value: str) -> str:
    value = raw_value.strip()
    if len(value) >= 2 and value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    return value


def _route_match_line_positions(text: str) -> dict[tuple[str, str], list[int]]:
    matches: dict[tuple[str, str], list[int]] = {}
    inline_match_re = re.compile(r'^(?P<indent>\s*)-\s*match:\s*\{\s*(?P<kind>prefix|path)\s*:\s*["\'](?P<value>.*?)["\']\s*\}\s*$', re.MULTILINE)
    for found in inline_match_re.finditer(text):
        key = (found.group("kind"), found.group("value"))
        matches.setdefault(key, []).append(found.start())
    lines = text.splitlines(keepends=True)
    offsets: list[int] = []
    cursor = 0
    for line in lines:
        offsets.append(cursor)
        cursor += len(line)
    for idx, line in enumerate(lines):
        if not re.match(r"^\s*-\s*match:\s*$", line):
            continue
        if idx + 2 >= len(lines):
            continue
        safe_regex_line = lines[idx + 1]
        regex_line = lines[idx + 2]
        if not re.match(r"^\s*safe_regex:\s*$", safe_regex_line):
            continue
        regex_match = re.match(r"^\s*regex:\s*(?P<value>.+?)\s*$", regex_line)
        if not regex_match:
            continue
        regex_value = _unquote_yaml_scalar(regex_match.group("value"))
        key = ("safe_regex", regex_value)
        matches.setdefault(key, []).append(offsets[idx])
    return matches


def _parse_overlap_marker(overlap: str) -> tuple[str, str] | None:
    if ":" not in overlap:
        return None
    kind, value = overlap.split(":", 1)
    if not value or kind not in {"prefix", "path", "safe_regex"}:
        return None
    return kind, value


def _route_indent_at_position(text: str, position: int) -> str:
    if position < 0:
        return ROUTE_INDENT
    line_start = text.rfind("\n", 0, position) + 1
    line_end = text.find("\n", position)
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end]
    match = re.match(r"^(\s*)-\s*match:\s*", line)
    return match.group(1) if match else ROUTE_INDENT


def find_insert_pos_before_safe_overlap(text: str, safe_overlaps: list[str]) -> tuple[int, str] | None:
    if not safe_overlaps:
        return None
    match_positions = _route_match_line_positions(text)
    candidate_positions: list[int] = []
    for overlap in safe_overlaps:
        parsed = _parse_overlap_marker(overlap)
        if not parsed:
            continue
        positions = match_positions.get(parsed, [])
        if positions:
            candidate_positions.append(min(positions))
    if not candidate_positions:
        return None
    position = min(candidate_positions)
    return position, _route_indent_at_position(text, position)


def find_insert_pos_after_route_anchor(text: str, anchor_prefix: str) -> tuple[int, str]:
    anchor_re = re.compile(rf'^(?P<indent>\s*)- match:\s*\{{\s*(?:prefix|path)\s*:\s*["\']{re.escape(anchor_prefix)}["\']\s*\}}\s*$', re.MULTILINE)
    match = anchor_re.search(text)
    if not match:
        raise ValueError(f"Could not find route anchor '{anchor_prefix}'. Use --route-anchor-* options with existing route matches.")
    indent = match.group("indent")
    next_route_re = re.compile(rf"^{re.escape(indent)}- match:\s*", re.MULTILINE)
    next_match = next_route_re.search(text, match.end())
    if next_match:
        position = next_match.start()
        return position, _route_indent_at_position(text, position)
    return len(text), indent


def find_insert_pos_before_cluster_anchor(text: str, anchor_cluster_name: str) -> int:
    anchor_re = re.compile(rf"^(?P<indent>\s*)- name:\s*{re.escape(anchor_cluster_name)}\s*$", re.MULTILINE)
    match = anchor_re.search(text)
    if not match:
        raise ValueError(f"Could not find cluster anchor '{anchor_cluster_name}'. Use --cluster-anchor-* options with existing cluster names.")
    return match.start()


def _insert_many(base_text: str, inserts: list[tuple[int, str, int]]) -> str:
    updated = base_text
    for pos, snippet, _ in sorted(inserts, key=lambda x: (x[0], x[2]), reverse=True):
        updated = updated[:pos] + snippet + updated[pos:]
    return updated


def apply_plan_to_text(template_text: str, plan: list[PlanItem], route_anchor_by_flavor: dict[str, str], cluster_anchor_by_flavor: dict[str, str], target_virtual_host: str) -> str:
    cluster_blocks_by_flavor: dict[ResolvedFlavorEnum, list[str]] = {
        ResolvedFlavorEnum.S3: [],
        ResolvedFlavorEnum.HTTP: [],
        ResolvedFlavorEnum.BQ: [],
    }
    inserts: list[tuple[int, str, int]] = []
    route_block_start, route_block_end = find_virtual_host_block(template_text, target_virtual_host)
    route_block_text = template_text[route_block_start:route_block_end]
    order = 0
    for item in plan:
        flavor = item.resolved.flavor
        for decision in item.route_decisions:
            if not decision.add:
                continue
            insertion_target = find_insert_pos_before_safe_overlap(route_block_text, decision.safe_overlaps)
            if insertion_target is None:
                insertion_target = find_insert_pos_after_route_anchor(route_block_text, route_anchor_by_flavor[flavor])
            insertion_pos, route_indent = insertion_target
            snippet = reindent_route_block(build_route_block(decision.blueprint), route_indent) + "\n"
            inserts.append((route_block_start + insertion_pos, snippet, order))
            order += 1
        if item.add_cluster and item.resolved.cluster_host:
            cluster_blocks_by_flavor[flavor].append(build_cluster_block(item.resolved.cluster_name, item.resolved.cluster_host))
    for flavor, blocks in cluster_blocks_by_flavor.items():
        if not blocks:
            continue
        pos = find_insert_pos_before_cluster_anchor(template_text, cluster_anchor_by_flavor[flavor])
        snippet = "\n\n".join(blocks)
        if not snippet.endswith("\n\n"):
            snippet += "\n\n"
        inserts.append((pos, snippet, order))
        order += 1
    return template_text if not inserts else _insert_many(template_text, inserts)


def build_unified_diff(before_text: str, after_text: str, file_label: str) -> str:
    diff_lines = difflib.unified_diff(before_text.splitlines(keepends=True), after_text.splitlines(keepends=True), fromfile=f"{file_label} (before)", tofile=f"{file_label} (after)")
    return "".join(diff_lines)


def should_run_env_tag_validator(template_path: Path) -> bool:
    return template_path.as_posix().endswith("envoy/docker/envoy.yaml.template")


def run_env_tag_validator(template_path: Path, validator_path: Path) -> None:
    if not validator_path.exists() or not should_run_env_tag_validator(template_path):
        return
    proc = subprocess.run([sys.executable, str(validator_path), str(template_path)], capture_output=True, text=True)
    if proc.returncode != 0:
        details = proc.stdout.strip() or proc.stderr.strip() or f"validator exited with code {proc.returncode}"
        raise RuntimeError(f"Post-apply env_tag validation failed: {details}")


def write_text_atomic(path: Path, content: str, validator_path: Path | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        yaml.safe_load(content)
        if validator_path is not None:
            run_env_tag_validator(tmp_path, validator_path)
        try:
            os.chmod(tmp_path, path.stat().st_mode)
        except OSError:
            pass
        os.replace(tmp_path, path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
