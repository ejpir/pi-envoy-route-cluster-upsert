from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from .enums import CoreStatusEnum
from .template_ops import extract_existing_clusters, find_insert_pos_after_route_anchor, find_virtual_host_block, load_yaml, require_single_target_virtual_host, should_run_env_tag_validator


def run_doctor(*, template_path: Path, values_file: Path, virtual_host_regex: str, route_anchor_by_flavor: dict[str, str], cluster_anchor_by_flavor: dict[str, str], validator_path: Path) -> dict[str, Any]:
    if not template_path.exists():
        raise FileNotFoundError(f"Template file not found: {template_path}")
    template_text = template_path.read_text(encoding="utf-8")
    config = load_yaml(template_path)
    target_virtual_host = require_single_target_virtual_host(config, virtual_host_regex)
    routes_start, routes_end = find_virtual_host_block(template_text, target_virtual_host)
    routes_text = template_text[routes_start:routes_end]
    findings: list[dict[str, Any]] = []
    for flavor, anchor in route_anchor_by_flavor.items():
        try:
            find_insert_pos_after_route_anchor(routes_text, anchor)
            findings.append({"kind": "route_anchor", "flavor": flavor, "anchor": anchor, "ok": True})
        except Exception as exc:
            findings.append({"kind": "route_anchor", "flavor": flavor, "anchor": anchor, "ok": False, "message": str(exc)})
    cluster_names = extract_existing_clusters(config)
    for flavor, anchor in cluster_anchor_by_flavor.items():
        ok = anchor in cluster_names
        findings.append({"kind": "cluster_anchor", "flavor": flavor, "anchor": anchor, "ok": ok, **({} if ok else {"message": f"Cluster anchor '{anchor}' not found"})})
    values_file_exists = values_file.exists()
    findings.append({"kind": "values_file", "path": str(values_file), "ok": values_file_exists, "message": "found" if values_file_exists else "values file not found; placeholder validation will use template placeholders only"})
    validator_ok = True
    validator_message = "validator skipped for non-canonical template path"
    if validator_path.exists() and should_run_env_tag_validator(template_path):
        proc = subprocess.run([sys.executable, str(validator_path), str(template_path)], capture_output=True, text=True)
        validator_ok = proc.returncode == 0
        validator_message = (proc.stdout.strip() or proc.stderr.strip() or "validator completed").strip()
    elif not validator_path.exists():
        validator_message = "validator not found; skipped"
    findings.append({"kind": "env_tag_validator", "path": str(validator_path), "ok": validator_ok, "message": validator_message})
    ok = all(bool(item.get("ok")) for item in findings if item["kind"] != "values_file")
    return {
        "status": CoreStatusEnum.DOCTOR_OK if ok else CoreStatusEnum.DOCTOR_FAILED,
        "schema_version": "upsert-output-v1",
        "template": str(template_path),
        "virtual_host_regex": virtual_host_regex,
        "target_virtual_host": target_virtual_host,
        "findings": findings,
        "message": "Doctor checks passed." if ok else "Doctor checks found blockers.",
    }
