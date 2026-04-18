#!/usr/bin/env bash
set -euo pipefail

SKILL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TYPECHECK_VENV="$SKILL_ROOT/.typecheck-venv"
PYRIGHT_BIN="$TYPECHECK_VENV/bin/pyright"
MYPY_BIN="$TYPECHECK_VENV/bin/mypy"

if [[ ! -x "$PYRIGHT_BIN" || ! -x "$MYPY_BIN" ]]; then
  echo "[quality-gate] ERROR: typecheck tools not found in $TYPECHECK_VENV"
  echo "[quality-gate] Create them with:"
  echo "[quality-gate]   python3 -m venv $TYPECHECK_VENV"
  echo "[quality-gate]   $TYPECHECK_VENV/bin/pip install mypy pyright"
  exit 1
fi

echo "[quality-gate] Running pyright..."
"$PYRIGHT_BIN" -p "$SKILL_ROOT/pyrightconfig.json"

echo "[quality-gate] Running mypy..."
"$MYPY_BIN" --config-file "$SKILL_ROOT/mypy.ini" \
  "$SKILL_ROOT/scripts" \
  "$SKILL_ROOT/tests"

echo "[quality-gate] Running unit tests..."
python3 -m unittest discover "$SKILL_ROOT/tests" -p "test_*.py"

echo "[quality-gate] Running core-script dry-run smoke check..."
cat <<'EOF' | python3 "$SKILL_ROOT/scripts/upsert_envoy_proxy_contexts.py" \
  --request-file - \
  --template envoy/docker/envoy.yaml.template \
  --check-only \
  --warn-only \
  --json >/dev/null
- proxy context: bq-az-zpz with forward host: bq-az-zpz.seni-zs.ils-${otap.stage.letter}.aws.insim.biz
EOF

echo "[quality-gate] Running workflow-wrapper smoke check..."
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-text '- proxy context: bq-az-zpz with forward host: bq-az-zpz.seni-zs.ils-${otap.stage.letter}.aws.insim.biz' \
  --template envoy/docker/envoy.yaml.template \
  --warn-only \
  --json >/dev/null

echo "[quality-gate] OK"
