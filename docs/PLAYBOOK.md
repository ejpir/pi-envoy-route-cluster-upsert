# envoy-route-cluster-upsert playbook

This is the authoritative operational reference for normal skill usage.

## Read order for agents

For routine usage, read only these markdown files first and do not inspect Python implementation unless debugging or modifying the skill:

1. `SKILL.md`
2. `docs/PLAYBOOK.md`
3. `docs/JSON_CONTRACT.md`
4. `docs/TROUBLESHOOTING.md`

## Normal workflow

1. Run the workflow wrapper first.
2. If workflow output indicates no changes, report done.
3. If workflow output indicates approval is required, summarize:
   - `summary`
   - `warnings`
   - `additions`
4. Only apply after explicit approval.
5. If using `--state-file`, reuse the same file when approving.

## Commands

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

## Safety rules

- Do not inspect the template manually before the workflow check resolves.
- Do not inspect Python implementation for routine usage.
- Do not apply during the first planning step.
- Do not bypass approval when workflow requires it.
- Do not target non-`dtap_` virtual hosts unless explicitly required.

## Defaults

- target virtual host regex: `^dtap_`
- default env tag: `eng,dev,tst`
- target virtual host match must resolve to exactly one virtual host

## Input examples

### simple text

```text
- proxy context: bq-az-foo with forward host: bq-az-foo.ils-${otap.stage.letter}.aws.insim.biz
```

### Free-form copy/paste block

```text
Routing Details:
Public Path (base path): /app/demo
Forwarded Path: /${otap_stage_lowercase}/demo

Application Details:
Application Host Endpoint: https://bucket.s3.eu-west-1.amazonaws.com
Protocol: HTTPS

Environment(s) needed: dev,tst,acc,prd

Auto-append index.html: Yes
```

Free-form mailbox requests are normalized to an explicit archetype before planning instead of relying on `match: auto`.

### single-object YAML

```yaml
context: /app/demo
flavor: s3
forward_host: bucket.s3.eu-west-1.amazonaws.com
s3_prefix_rewrite: /demo
```

### structured YAML

```yaml
requests:
  - context: /app/new-ssr-page
    forward_host: fe-cms-blueriq-ssr-${otap.stage.lowercase}.fe.cms-${eotap.stage.dt.a.p}-k8s.aws.insim.biz
    flavor: http
    match: auto
```

## Escalation rule

Only inspect Python files if:

- modifying the skill
- debugging behavior not explained by docs
- observed behavior conflicts with docs
- implementation detail is required and undocumented
