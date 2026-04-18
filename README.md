# envoy-route-cluster-upsert

Human-oriented overview for the global Envoy upsert skill.

This skill safely plans and applies Envoy route/cluster additions for routine onboarding work against:

- `envoy/docker/envoy.yaml.template`

Supported route flavors:

- `bq`
- `s3`
- `http`

The skill is designed for **workflowed** usage:

1. plan/check first
2. review warnings and additions
3. approve explicitly
4. apply with the workflow handshake

## Global install location

Installed skill root:

- `~/.pi/agent/skills/envoy-route-cluster-upsert/`

If `PI_CODING_AGENT_DIR` is set, substitute that for `~/.pi/agent`.

Useful shell snippet:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
```

## What this skill is for

Use this skill when you need to onboard or update proxy contexts in the Envoy template without manually editing large YAML sections by hand.

It helps with:

- planning route additions
- planning cluster additions
- preventing unsafe overlaps
- inserting routes in the right scope/order when safe
- preserving an approval boundary before apply
- debugging parse and workflow failures through structured JSON output

## Recommended read order

For routine use:

1. `SKILL.md`
2. `docs/PLAYBOOK.md`
3. `docs/JSON_CONTRACT.md`
4. `docs/TROUBLESHOOTING.md`

For deeper maintenance work:

5. `docs/USAGE.md`
6. `docs/ARCHITECTURE.md`

## Fastest normal workflow

### Plan/check from structured request file

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --json
```

### Plan/check from pasted chat-style input

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
cat <<'EOF' | python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file - \
  --json
- proxy context: bq-az-example with forward host: bq-az-example.ils-${otap.stage.letter}.aws.insim.biz
EOF
```

### Apply after approval

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --state-file /tmp/upsert-plan.json \
  --approve \
  --json
```

## Workflow states

Main states exposed by `run_workflow.py --json`:

- `INPUT_CAPTURE`
- `CHECK_OR_PLAN`
- `WAITING_APPROVAL`
- `APPLY`
- `DONE_NO_CHANGE`
- `DONE_APPLIED`
- `ERROR`

Typical interpretation:

- `DONE_NO_CHANGE` → nothing to do
- `WAITING_APPROVAL` → plan is ready, do not apply yet
- `DONE_APPLIED` → apply finished successfully
- `ERROR` → parse/runtime/manual-review issue

## Approval model

This skill intentionally enforces a review gate.

Rules:

- never apply on the first step
- if planning returns `WAITING_APPROVAL`, review before applying
- if using `--state-file`, reuse the same file during approve/apply
- the approval step validates request/template hashes when state is persisted

## Defaults and assumptions

Default scope:

- virtual host regex: `^dtap_`

Default env tag:

- `eng,dev,tst`

Default anchors:

- bq route anchor: `/bq-az-zpz`
- s3/http route anchor: `/app/form`
- bq cluster anchor: `bq-az-zpz.seni-zs_cluster`
- s3 cluster anchor: `s3_cluster`
- http cluster anchor: `envoy_admin`

Repo assumptions:

- current working directory is the target repo
- Envoy template is at `envoy/docker/envoy.yaml.template`
- values file defaults are repo-relative

The scripts are installed globally, but they operate on the **current repo**.

## Supported input styles

Examples:

### simple text

```text
- proxy context: bq-az-ccm-bewindvoering with forward host: bq-az-ccm-bewindvoering.ils-${otap.stage.letter}.aws.insim.biz
```

### free-form mailbox request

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

## Where to look for what

- `SKILL.md`
  - agent operating rules and the basic workflow contract
- `docs/PLAYBOOK.md`
  - operational routine for normal use
- `docs/JSON_CONTRACT.md`
  - JSON fields emitted by core and workflow wrappers
- `docs/TROUBLESHOOTING.md`
  - quick fixes for common failures
- `docs/USAGE.md`
  - concrete CLI usage patterns and doctor mode
- `docs/ARCHITECTURE.md`
  - maintainer-oriented module boundaries and validation guidance

## Troubleshooting summary

Common issues:

- no virtual host matched
  - adjust `--virtual-host-regex`
- multiple virtual hosts matched
  - make the regex stricter
- inline YAML parsed as plain text
  - use a proper object/list/request shape
- approval failed after planning
  - request or template changed; re-plan
- env tag validator failed after apply
  - fix validator issue and rerun

See:

- `docs/TROUBLESHOOTING.md`

## Validation

Run unit tests:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 -m unittest discover "$SKILL_ROOT/tests" -p "test_*.py"
```

Run the skill quality gate:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
"$SKILL_ROOT/scripts/quality_gate.sh"
```

## Notes for pi usage

- The skill is available as `/skill:envoy-route-cluster-upsert` when discovered by pi.
- For routine use, prefer markdown docs first and avoid inspecting Python implementation unless debugging or modifying the skill.
- If an extension orchestrates this skill, the extension may call the workflow script directly while still treating this skill as the source of truth.
