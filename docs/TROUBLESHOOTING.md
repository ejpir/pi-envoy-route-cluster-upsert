# Troubleshooting

## No virtual host matched regex

Default scope is `^dtap_`.

If your template uses another virtual host name, pass:

```bash
--virtual-host-regex '^my_vhost$'
```

## Multiple virtual hosts matched

Use a more specific regex. The tool intentionally refuses ambiguous route insertion.

## Inline YAML was parsed as plain text

Use one of these shapes:
- top-level `context:` object
- `requests:` object
- YAML list of request objects

## Approval failed after planning

If you use `--state-file`, approval validates both request and template hashes.
Re-run the planning step if the request or template changed.

## env_tag validator failed after apply

The canonical project template is post-validated automatically. Fix the validator error and rerun.
