# envoy-route-cluster-upsert usage

## Default targeting

By default the tool only inspects and modifies virtual hosts matching:

```text
^dtap_
```

Override with:

```bash
--virtual-host-regex '^dtap_cms_adviseur$'
```

The regex must match exactly one virtual host.

## Preferred workflow

Check/plan:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --json
```

Approve/apply with state handshake:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/run_workflow.py" \
  --request-file /tmp/proxy-contexts.yaml \
  --state-file /tmp/upsert-plan.json \
  --approve \
  --json
```

If `--state-file` is used, approval validates:
- request hash
- template hash
- previous state was `WAITING_APPROVAL`

## Doctor mode

Run preflight checks before onboarding work:

```bash
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
SKILL_ROOT="$PI_AGENT_DIR/skills/envoy-route-cluster-upsert"
python3 "$SKILL_ROOT/scripts/upsert_envoy_proxy_contexts.py" \
  --template envoy/docker/envoy.yaml.template \
  --doctor \
  --json
```

Doctor checks:
- target dtap virtual host resolution
- route anchors in target virtual host
- cluster anchors
- optional env_tag validator

## Input examples

### simple text

```text
- proxy context: bq-az-foo with forward host: bq-az-foo.ils-${otap.stage.letter}.aws.insim.biz
```

### single-object YAML

```yaml
context: /app/demo
flavor: s3
forward_host: bucket.s3.eu-west-1.amazonaws.com
s3_prefix_rewrite: /demo
```

### list/object YAML

```yaml
requests:
  - context: /app/demo
    flavor: s3
    match: safe_regex
    forward_host: bucket.s3.eu-west-1.amazonaws.com
    s3_prefix_rewrite: /demo
```
