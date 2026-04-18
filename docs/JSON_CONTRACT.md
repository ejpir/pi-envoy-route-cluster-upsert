# JSON contract notes

## Core script

`upsert_envoy_proxy_contexts.py --json` returns:
- `status`
- `summary`
- `items`
- `additions`
- `warnings`
- `normalization`
- `target_virtual_host`
- `virtual_host_regex`

Route records now expose structured overlap assessment data instead of flat overlap strings:

```json
{
  "items": [
    {
      "routes": [
        {
          "match_kind": "prefix",
          "match_value": "/app/demo",
          "cluster": "demo_cluster",
          "status": "skip_overlap",
          "add": false,
          "assessment": {
            "disposition": "blocking",
            "existing_clusters": [],
            "blocking": [
              {
                "kind": "prefix",
                "value": "/app",
                "reason": "child_prefix_already_exists",
                "blocking": true
              }
            ],
            "safe": []
          }
        }
      ]
    }
  ]
}
```

Auto-mode match-style mismatches are reported in warnings with route-specific structured detail, for example:

```json
{
  "warnings": [
    {
      "code": "existing_route_match_style_differs",
      "message": "Existing route(s) for this context use a different match style than inferred auto mode: /app/demo (inferred path, found existing prefix: /app/demo)",
      "details": {
        "mismatches": [
          {
            "match_value": "/app/demo",
            "inferred": "path",
            "existing": "prefix",
            "existing_values": ["/app/demo"]
          }
        ]
      }
    }
  ]
}
```

For free-form mailbox input, normalization metadata is also exposed so callers can see extracted evidence and the selected explicit archetype:

```json
{
  "normalization": [
    {
      "input_type": "freeform_mail",
      "archetype": "s3_spa_safe_regex",
      "reasons": [
        "forward_host points to S3",
        "auto-append index.html requested",
        "request requires trailing path segment forwarding",
        "request requires query parameter forwarding"
      ],
      "evidence": {
        "context": "/app/demo",
        "forward_host": "bucket.s3.eu-west-1.amazonaws.com",
        "forwarded_path": "/${otap_stage_lowercase}/demo",
        "env_tag": "dev,tst,acc,prd",
        "auto_append_index": true,
        "preserve_trailing_segments": true,
        "preserve_query_parameters": true,
        "required_url_patterns": []
      }
    }
  ]
}
```

Warnings are available both as text and structured records:

```json
{
  "warnings": [
    {
      "context": "/bq-existing",
      "code": "existing_route_different_cluster",
      "message": "Existing route(s) for this context point to different cluster(s): ..."
    }
  ]
}
```

## Workflow wrapper

`run_workflow.py --json` returns:
- `state`
- `status`
- `request_hash`
- `template_hash`
- `summary`
- `warnings`
- `additions`
- `normalization`
- `check`
- `apply`

If a planning run ends in `WAITING_APPROVAL`, store it with `--state-file` and reuse the same file for `--approve`.
