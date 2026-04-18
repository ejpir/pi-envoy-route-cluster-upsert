---
name: envoy-route-cluster-upsert
description: Safely upserts Envoy routes/clusters in envoy/docker/envoy.yaml.template for bq, s3, and normal http(s) endpoint routes. Auto-detects match mode, scopes to dtap_ virtual hosts by default, and uses a workflow approval gate.
---

# Envoy Route + Cluster Upsert

**Agent operating rule:** for routine usage, read markdown docs only and do not inspect Python implementation unless debugging or modifying the skill.

**Required read order for normal usage:**
1. `SKILL.md`
2. `docs/PLAYBOOK.md`
3. `docs/JSON_CONTRACT.md`
4. `docs/TROUBLESHOOTING.md`

Use this skill for onboarding new proxy contexts into `envoy/docker/envoy.yaml.template`.

## What it does

- supports `bq`, `s3`, `http`
- supports `match: auto|prefix|path|path+prefix|safe_regex`
- skips existing routes/clusters
- blocks unsafe overlaps
- inserts more specific routes above broader existing routes when safe
- normalizes Helm-style placeholders
- scopes route work to `dtap_` virtual hosts by default
- supports workflow approval + request/template hash handshake via `--state-file`
- supports `--doctor` preflight checks

## Files

- README: `README.md`
- skill core: `scripts/upsert_envoy_proxy_contexts.py`
- workflow wrapper: `scripts/run_workflow.py`
- state machine: `scripts/workflow_state_machine.py`
- playbook: `docs/PLAYBOOK.md`
- usage: `docs/USAGE.md`
- JSON contract: `docs/JSON_CONTRACT.md`
- troubleshooting: `docs/TROUBLESHOOTING.md`
- architecture: `docs/ARCHITECTURE.md`

## Agent rules

When the user pastes requests in chat, use this state machine and do not improvise.

For normal skill usage, treat the markdown docs as authoritative and avoid reading the Python implementation on every run. Read these first:

1. `SKILL.md`
2. `docs/PLAYBOOK.md`
3. `docs/JSON_CONTRACT.md`
4. `docs/TROUBLESHOOTING.md`

Only inspect Python files when one of these is true:

- you are modifying the skill
- you are debugging behavior not explained by the docs
- the docs and observed behavior appear inconsistent
- you need implementation details that are not documented

### States

- `INPUT_CAPTURE`
- `CHECK_OR_PLAN`
- `WAITING_APPROVAL`
- `APPLY`
- `DONE_NO_CHANGE`
- `DONE_APPLIED`
- `ERROR`

### Mandatory sequence

1. Run workflow check first.
2. If output is `DONE_NO_CHANGE`, report done.
3. If output is `WAITING_APPROVAL`, summarize `summary`, `warnings`, and `additions`, then ask for approval.
4. Only after approval, rerun with `--approve`.
5. If using `--state-file`, reuse the same file on approve.

### Do not

- do manual `rg`/`grep`/template inspection before the workflow check resolves
- read Python implementation files for routine usage when the docs already answer the question
- apply during the first planning step
- bypass approval when workflow says `WAITING_APPROVAL`
- target non-dtap virtual hosts unless the user or template requires an explicit `--virtual-host-regex`

## Preferred commands

### Check/plan from chat input

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
cat <<'EOF' | python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file - \
  --json
<user request>
EOF
```

### Check/plan with persisted state

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --state-file /tmp/upsert-plan.json \
  --json
```

### Approve/apply

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --state-file /tmp/upsert-plan.json \
  --approve \
  --json
```

### Doctor

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/upsert_envoy_proxy_contexts.py" \
  --template envoy/docker/envoy.yaml.template \
  --doctor \
  --json
```

## Defaults

- target virtual host regex: `^dtap_`
- default env tag: `eng,dev,tst`
- route anchors:
  - bq: `/bq-az-zpz`
  - s3: `/app/form`
  - http: `/app/form`
- cluster anchors:
  - bq: `bq-az-zpz.seni-zs_cluster`
  - s3: `s3_cluster`
  - http: `envoy_admin`

## Input formats

### Simple text

```text
- proxy context: bq-az-ccm-bewindvoering with forward host: bq-az-ccm-bewindvoering.ils-${otap.stage.letter}.aws.insim.biz
```

### Free-form mailbox request

```text
Routing Details:
Public Path (base path): /app/example
Forwarded Path: /${otap_stage_lowercase}/example

Application Details:
Application Host Endpoint: https://bucket.s3.eu-west-1.amazonaws.com
Protocol: HTTPS

Environment(s) needed: dev,tst,acc,prd

Auto-append index.html: Yes
```

The parser also accepts your usual copy/paste mail blocks with section headers and colon-separated labels.
For free-form mailbox input, the normalizer now emits an explicit route archetype (`bq/prefix`, `http/path`, `http/prefix`, `s3/path+prefix`, or `s3/safe_regex_spa`) instead of leaving match selection on `auto`.

### Single-object YAML

```yaml
context: /app/demo
flavor: s3
forward_host: bucket.s3.eu-west-1.amazonaws.com
s3_prefix_rewrite: /demo
```

### Structured YAML

```yaml
requests:
  - context: /app/new-ssr-page
    forward_host: fe-cms-blueriq-ssr-${otap.stage.lowercase}.fe.cms-${eotap.stage.dt.a.p}-k8s.aws.insim.biz
    flavor: http
    match: auto
```

## Notes

- `safe_regex` overlap analysis is conservative.
- Route insertion is intentionally scoped to one matching virtual host; ambiguous regex matches fail fast.
- Use the docs files for detailed contracts and troubleshooting.

## Tests

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 -m unittest discover "$SKILL_ROOT/tests" -p "test_*.py"
"$SKILL_ROOT/scripts/quality_gate.sh"
```
