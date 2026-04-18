from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from .constants import VALID_ENV_TAG_TOKENS, VALID_FLAVORS, VALID_MATCH_MODES
from .models import RequestEntry
from .types import Flavor, MatchMode


def _as_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "y", "1", "on"}:
            return True
        if lowered in {"false", "no", "n", "0", "off"}:
            return False
    raise ValueError(f"Invalid boolean value: {value!r}")


def _first_key(mapping: dict[str, Any], keys: list[str], default: Any = None) -> Any:
    for key in keys:
        if key in mapping:
            return mapping[key]
    return default


def normalize_match_mode(match_mode: str) -> MatchMode:
    value = (match_mode or "auto").strip().lower()
    aliases = {
        "exact": "path",
        "match": "path",
        "both": "path+prefix",
        "prefix+path": "path+prefix",
        "path_prefix": "path+prefix",
        "regex_spa": "safe_regex_spa",
        "safe_regex": "safe_regex_spa",
        "spa_regex": "safe_regex_spa",
        "spa": "safe_regex_spa",
    }
    value = aliases.get(value, value)
    if value not in VALID_MATCH_MODES:
        raise ValueError(f"Invalid match_mode '{match_mode}'. Valid: {', '.join(sorted(VALID_MATCH_MODES))}")
    return cast(MatchMode, value)


def normalize_flavor(flavor: str) -> Flavor:
    value = (flavor or "auto").strip().lower()
    aliases = {"normal": "http", "https": "http", "endpoint": "http"}
    value = aliases.get(value, value)
    if value not in VALID_FLAVORS:
        raise ValueError(f"Invalid flavor '{flavor}'. Valid: {', '.join(sorted(VALID_FLAVORS))}")
    return cast(Flavor, value)


def normalize_context(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValueError("context is empty")
    if not value.startswith("/"):
        value = f"/{value}"
    if not re.fullmatch(r"/[A-Za-z0-9._/-]+", value):
        raise ValueError(
            f"Invalid context '{raw}'. Allowed chars: letters, digits, slash, dot, underscore, hyphen"
        )
    return value


def normalize_cluster_name(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValueError("cluster_name is empty")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", value):
        raise ValueError(
            f"Invalid cluster_name '{raw}'. Allowed chars: letters, digits, dot, underscore, hyphen"
        )
    return value


def validate_env_tag(env_tag: str) -> str:
    tokens = [token.strip().lower() for token in env_tag.split(",") if token.strip()]
    if not tokens:
        raise ValueError("env_tag must not be empty")
    invalid = [token for token in tokens if token not in VALID_ENV_TAG_TOKENS]
    if invalid:
        raise ValueError(
            f"Invalid env_tag token(s): {', '.join(invalid)}. "
            f"Valid: {', '.join(sorted(VALID_ENV_TAG_TOKENS))}"
        )
    return ",".join(tokens)


def parse_text_line(line: str, line_no: int) -> RequestEntry:
    pattern_phrase = re.compile(
        r"proxy\s+context\s*:\s*(?P<context>[A-Za-z0-9._/-]+)\s+with\s+forward\s+host\s*:\s*(?P<host>\S+)",
        re.IGNORECASE,
    )
    pattern_pair = re.compile(r"(?P<context>[A-Za-z0-9._/-]+)\s*[,=:]\s*(?P<host>\S+)")

    text = re.sub(r"^[-*]\s*", "", line).strip()
    match = pattern_phrase.search(text)
    if not match:
        match = pattern_pair.fullmatch(text)

    if not match:
        raise ValueError(
            f"Line {line_no}: could not parse. Expected either:\n"
            f"  - proxy context: <context> with forward host: <host>\n"
            f"or\n"
            f"  <context>,<host>"
        )

    return RequestEntry(context=match.group("context"), forward_host=match.group("host"))


def parse_structured_item(item: dict[str, Any], index: int) -> RequestEntry:
    context = _first_key(item, ["proxy_context", "context", "proxyContext", "proxy-context"])
    if context is None:
        raise ValueError(f"Structured request item #{index}: missing context/proxy_context")

    forward_host = _first_key(item, ["forward_host", "forwardHost", "forward_target", "target", "host"], default="")
    return RequestEntry(
        context=str(context),
        forward_host=str(forward_host or ""),
        flavor=normalize_flavor(str(_first_key(item, ["flavor", "type", "route_type"], "auto"))),
        match_mode=normalize_match_mode(str(_first_key(item, ["match", "match_mode", "path_type"], "auto"))),
        env_tag=(str(_first_key(item, ["env_tag"], "")).strip() or None),
        add_filter=_as_bool(_first_key(item, ["add_filter", "needs_filter", "filter"], None)),
        cluster_name=(str(_first_key(item, ["cluster_name", "cluster"], "")).strip() or None),
        timeout=str(_first_key(item, ["timeout", "route_timeout"], "60s")),
        host_rewrite_literal=(str(_first_key(item, ["host_rewrite_literal", "host_rewrite"], "")).strip() or None),
        s3_prefix_rewrite=(str(_first_key(item, ["s3_prefix_rewrite", "prefix_rewrite"], "")).strip() or None),
        s3_index_rewrite=(str(_first_key(item, ["s3_index_rewrite", "index_rewrite"], "")).strip() or None),
    )


RouteArchetype = Literal[
    "bq_prefix",
    "http_path",
    "http_prefix",
    "s3_path_prefix",
    "s3_spa_safe_regex",
]

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "context": ("public path", "public path (base path)", "proxy context", "base path", "context"),
    "forward_host": ("application host endpoint", "forward host", "forward host endpoint", "host endpoint"),
    "forwarded_path": ("forwarded path", "app path in s3", "s3 path", "origin path"),
    "env_tag": ("environment(s) needed", "environments needed", "environment needed", "env_tag"),
    "protocol": ("protocol",),
    "request_type": ("request type", "type"),
}


@dataclass
class FreeformEvidence:
    context: str | None = None
    forward_host: str | None = None
    forwarded_path: str | None = None
    env_tag: str | None = None
    protocol: str | None = None
    request_type: str | None = None
    auto_append_index: bool | None = None
    preserve_trailing_segments: bool = False
    preserve_query_parameters: bool = False
    required_url_patterns: list[str] = field(default_factory=list)


@dataclass
class NormalizationDecision:
    archetype: RouteArchetype
    reasons: list[str]


def _strip_inline_wrappers(raw: str) -> str:
    value = (raw or "").strip()
    value = re.sub(r"^[`\"']+", "", value)
    value = re.sub(r"[`\"']+$", "", value)
    return value.strip()


def _normalize_forward_host(raw: str) -> str:
    value = _strip_inline_wrappers(raw)
    if not value:
        return ""
    value = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", value)
    if "/" in value:
        host, _path = value.split("/", 1)
        return host
    return value


def _normalise_freeform_s3_prefix(raw: str) -> str:
    value = _strip_inline_wrappers(raw)
    if not value:
        return ""
    if not value.startswith("/"):
        value = f"/{value}"
    return value


def _canonical_freeform_label(label: str) -> str | None:
    normalized = " ".join(_strip_inline_wrappers(label).lower().split())
    for canonical, aliases in FIELD_ALIASES.items():
        if any(alias in normalized for alias in aliases):
            return canonical
    return None


def _extract_required_pattern_url(text: str) -> str | None:
    match = re.search(r"https?://\S+", text, re.IGNORECASE)
    if not match:
        return None
    return match.group(0).rstrip(",.;)")


def _parse_url_path_and_query(raw_url: str) -> tuple[str | None, bool]:
    match = re.match(r"https?://[^/]+(?P<path>/[^?#]*)?(?:\?(?P<query>[^#]*))?", raw_url, re.IGNORECASE)
    if not match:
        return None, False
    return match.group("path") or "/", match.group("query") is not None


def extract_freeform_evidence(raw_text: str, source_path: Path) -> FreeformEvidence | None:
    del source_path  # reserved for future source-aware heuristics
    evidence = FreeformEvidence()
    saw_mailbox_signals = False
    collecting_required_patterns = False

    for raw_line in raw_text.splitlines():
        text = raw_line.strip()
        if not text or text.startswith("#"):
            collecting_required_patterns = False
            continue

        lower_text = text.lower()
        if "trailing path segments" in lower_text:
            evidence.preserve_trailing_segments = True
            saw_mailbox_signals = True
        if "query parameter" in lower_text or "query parameters" in lower_text:
            evidence.preserve_query_parameters = True
            saw_mailbox_signals = True

        maybe_url = _extract_required_pattern_url(text)
        if maybe_url and (collecting_required_patterns or text.startswith(("-", "*"))):
            evidence.required_url_patterns.append(maybe_url)
            saw_mailbox_signals = True
            continue

        text = re.sub(r"^[-*]\s*", "", text)
        match = re.match(r"(?P<label>[^:]+):\s*(?P<value>.+)$", text)
        if not match:
            continue

        label = match.group("label").strip()
        value = _strip_inline_wrappers(match.group("value").strip())
        if not value:
            continue

        normalized_label = " ".join(label.lower().split())
        if "required url patterns" in normalized_label:
            collecting_required_patterns = True
            saw_mailbox_signals = True
            inline_url = _extract_required_pattern_url(value)
            if inline_url:
                evidence.required_url_patterns.append(inline_url)
            continue

        collecting_required_patterns = False
        if normalized_label == "auto-append index.html":
            evidence.auto_append_index = _as_bool(value)
            saw_mailbox_signals = True
            continue

        canonical = _canonical_freeform_label(label)
        if canonical is None:
            continue
        saw_mailbox_signals = True

        if canonical == "context":
            evidence.context = value
        elif canonical == "forward_host":
            evidence.forward_host = value
        elif canonical == "forwarded_path":
            evidence.forwarded_path = value
        elif canonical == "env_tag":
            evidence.env_tag = value
        elif canonical == "protocol":
            evidence.protocol = value
        elif canonical == "request_type":
            evidence.request_type = value

    return evidence if saw_mailbox_signals else None


def _required_patterns_imply_spa(evidence: FreeformEvidence, context: str) -> tuple[bool, bool]:
    descendant_path = False
    query_usage = False
    context_prefix = context.rstrip("/") + "/"
    for pattern in evidence.required_url_patterns:
        path, has_query = _parse_url_path_and_query(pattern)
        if has_query:
            query_usage = True
        if path and path != context and path.startswith(context_prefix):
            descendant_path = True
    return descendant_path, query_usage


def classify_freeform_archetype(evidence: FreeformEvidence) -> NormalizationDecision:
    if evidence.context is None:
        raise ValueError("Could not determine proxy context from free-form request text.")
    if evidence.forward_host is None:
        raise ValueError("Could not determine forward host from free-form request text.")

    context = normalize_context(evidence.context)
    host = _normalize_forward_host(evidence.forward_host)
    if not host:
        raise ValueError("Could not determine forward host from free-form request text.")

    reasons: list[str] = []
    lower_host = host.lower()
    is_s3 = ".s3." in lower_host or lower_host.startswith("s3.")
    if is_s3:
        reasons.append("forward_host points to S3")
        if not evidence.forwarded_path:
            raise ValueError("Could not determine forwarded path from free-form S3 request text.")
        descendant_path, query_usage = _required_patterns_imply_spa(evidence, context)
        if evidence.auto_append_index is True:
            reasons.append("auto-append index.html requested")
        if evidence.preserve_trailing_segments or descendant_path:
            reasons.append("request requires trailing path segment forwarding")
        if evidence.preserve_query_parameters or query_usage:
            reasons.append("request requires query parameter forwarding")
        if evidence.auto_append_index is True or evidence.preserve_trailing_segments or evidence.preserve_query_parameters or descendant_path or query_usage:
            return NormalizationDecision(archetype="s3_spa_safe_regex", reasons=reasons)
        return NormalizationDecision(archetype="s3_path_prefix", reasons=reasons)

    if context.lstrip("/").startswith("bq-"):
        return NormalizationDecision(archetype="bq_prefix", reasons=["context indicates bq route"])
    if context.startswith("/app/"):
        return NormalizationDecision(archetype="http_path", reasons=["/app/ context defaults to explicit http path matching"])
    return NormalizationDecision(archetype="http_prefix", reasons=["non-S3 route defaults to explicit http prefix matching"])


def _freeform_normalization_payload(evidence: FreeformEvidence, decision: NormalizationDecision, context: str, forward_host: str, forwarded_path: str | None, env_tag: str | None) -> dict[str, Any]:
    return {
        "input_type": "freeform_mail",
        "archetype": decision.archetype,
        "reasons": list(decision.reasons),
        "evidence": {
            "context": context,
            "forward_host": forward_host,
            "forwarded_path": forwarded_path,
            "env_tag": env_tag,
            "protocol": evidence.protocol,
            "request_type": evidence.request_type,
            "auto_append_index": evidence.auto_append_index,
            "preserve_trailing_segments": evidence.preserve_trailing_segments,
            "preserve_query_parameters": evidence.preserve_query_parameters,
            "required_url_patterns": list(evidence.required_url_patterns),
        },
    }


def build_freeform_request(evidence: FreeformEvidence, decision: NormalizationDecision) -> RequestEntry:
    if evidence.context is None or evidence.forward_host is None:
        raise ValueError("Free-form request evidence is incomplete.")

    context = normalize_context(evidence.context)
    forward_host = _normalize_forward_host(evidence.forward_host)
    env_tag = _strip_inline_wrappers(evidence.env_tag or "") or None
    forwarded_path = _normalise_freeform_s3_prefix(evidence.forwarded_path or "") or None
    normalization = _freeform_normalization_payload(evidence, decision, context, forward_host, forwarded_path, env_tag)

    if decision.archetype == "s3_spa_safe_regex":
        return RequestEntry(
            context=context,
            forward_host=forward_host,
            flavor="s3",
            match_mode="safe_regex_spa",
            env_tag=env_tag,
            s3_prefix_rewrite=forwarded_path,
            s3_index_rewrite=None,
            host_rewrite_literal=None,
            add_filter=None,
            timeout="60s",
            cluster_name=None,
            normalization=normalization,
        )
    if decision.archetype == "s3_path_prefix":
        return RequestEntry(
            context=context,
            forward_host=forward_host,
            flavor="s3",
            match_mode="path+prefix",
            env_tag=env_tag,
            s3_prefix_rewrite=forwarded_path,
            s3_index_rewrite=None,
            host_rewrite_literal=None,
            add_filter=None,
            timeout="60s",
            cluster_name=None,
            normalization=normalization,
        )
    if decision.archetype == "bq_prefix":
        return RequestEntry(context=context, forward_host=forward_host, flavor="bq", match_mode="prefix", env_tag=env_tag, normalization=normalization)
    if decision.archetype == "http_path":
        return RequestEntry(context=context, forward_host=forward_host, flavor="http", match_mode="path", env_tag=env_tag, normalization=normalization)
    return RequestEntry(context=context, forward_host=forward_host, flavor="http", match_mode="prefix", env_tag=env_tag, normalization=normalization)


def parse_freeform_request(raw_text: str, source_path: Path) -> RequestEntry | None:
    evidence = extract_freeform_evidence(raw_text, source_path)
    if evidence is None:
        return None
    decision = classify_freeform_archetype(evidence)
    return build_freeform_request(evidence, decision)


def looks_structured_input(path: Path, raw_text: str) -> bool:
    if path.suffix.lower() in {".yaml", ".yml", ".json"}:
        return True
    stripped = raw_text.lstrip()
    if not stripped:
        return False
    if (
        stripped.startswith("{")
        or stripped.startswith("[")
        or stripped.startswith("requests:")
        or stripped.startswith("- context:")
        or stripped.startswith("- proxy_context:")
        or stripped.startswith("- proxyContext:")
        or re.match(r"^(context|proxy_context|proxyContext|proxy-context|forward_host|forwardHost|flavor|match)\s*:", stripped)
    ):
        return True
    try:
        loaded = yaml.safe_load(raw_text)
    except yaml.YAMLError:
        return False
    if isinstance(loaded, dict):
        return any(key in loaded for key in {"requests", "context", "proxy_context", "proxyContext", "proxy-context", "forward_host", "forwardHost"})
    if isinstance(loaded, list):
        return any(isinstance(item, dict) for item in loaded)
    return False


def _request_identity_key(req: RequestEntry) -> tuple[str, str, str]:
    raw_context = req.context.strip()
    try:
        context = normalize_context(raw_context)
    except ValueError:
        context = raw_context if raw_context.startswith("/") else f"/{raw_context}"
    flavor = normalize_flavor(req.flavor) if req.flavor else "auto"
    match_mode = normalize_match_mode(req.match_mode) if req.match_mode else "auto"
    return context, flavor, match_mode


def _normalize_optional(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _request_fingerprint(req: RequestEntry) -> tuple[Any, ...]:
    env_tag = _normalize_optional(req.env_tag.lower() if isinstance(req.env_tag, str) else req.env_tag)
    timeout = _normalize_optional(req.timeout) or "60s"
    return (
        _normalize_optional(req.forward_host),
        env_tag,
        req.add_filter,
        _normalize_optional(req.cluster_name),
        timeout,
        _normalize_optional(req.host_rewrite_literal),
        _normalize_optional(req.s3_prefix_rewrite),
        _normalize_optional(req.s3_index_rewrite),
    )


def _find_conflicting_duplicate_fields(previous: RequestEntry, current: RequestEntry) -> list[str]:
    checks: list[tuple[str, Any, Any]] = [
        ("forward_host", _normalize_optional(previous.forward_host), _normalize_optional(current.forward_host)),
        ("env_tag", _normalize_optional(previous.env_tag.lower() if isinstance(previous.env_tag, str) else previous.env_tag), _normalize_optional(current.env_tag.lower() if isinstance(current.env_tag, str) else current.env_tag)),
        ("add_filter", previous.add_filter, current.add_filter),
        ("cluster_name", _normalize_optional(previous.cluster_name), _normalize_optional(current.cluster_name)),
        ("timeout", _normalize_optional(previous.timeout) or "60s", _normalize_optional(current.timeout) or "60s"),
        ("host_rewrite_literal", _normalize_optional(previous.host_rewrite_literal), _normalize_optional(current.host_rewrite_literal)),
        ("s3_prefix_rewrite", _normalize_optional(previous.s3_prefix_rewrite), _normalize_optional(current.s3_prefix_rewrite)),
        ("s3_index_rewrite", _normalize_optional(previous.s3_index_rewrite), _normalize_optional(current.s3_index_rewrite)),
    ]
    return [name for name, left, right in checks if left != right]


def parse_request_raw(raw_text: str, source_path: Path) -> list[RequestEntry]:
    requests: list[RequestEntry] = []
    if looks_structured_input(source_path, raw_text):
        loaded = yaml.safe_load(raw_text)
        if loaded is None:
            raise ValueError("Request input is empty")
        if isinstance(loaded, dict):
            items = loaded["requests"] if "requests" in loaded and isinstance(loaded["requests"], list) else [loaded]
        elif isinstance(loaded, list):
            items = loaded
        else:
            raise ValueError("Structured request input must be a list or object")
        for idx, item in enumerate(items, start=1):
            if isinstance(item, str):
                requests.append(parse_text_line(item, idx))
            elif isinstance(item, dict):
                requests.append(parse_structured_item(item, idx))
            else:
                raise ValueError(f"Structured request item #{idx}: unsupported type {type(item).__name__}")
    else:
        simple_lines: list[RequestEntry] = []
        simple_parse_failed = False
        for idx, raw_line in enumerate(raw_text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                simple_lines.append(parse_text_line(line, idx))
            except ValueError:
                simple_parse_failed = True
                simple_lines = []
                break
        if simple_lines and not simple_parse_failed:
            requests.extend(simple_lines)
        else:
            freeform = parse_freeform_request(raw_text, source_path)
            if freeform is not None:
                requests.append(freeform)
            else:
                for idx, raw_line in enumerate(raw_text.splitlines(), start=1):
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue
                    requests.append(parse_text_line(line, idx))
    if not requests:
        raise ValueError("No proxy-context requests found")

    seen: dict[tuple[str, str, str], tuple[tuple[Any, ...], int, RequestEntry]] = {}
    deduped: list[RequestEntry] = []
    for item_index, req in enumerate(requests, start=1):
        key = _request_identity_key(req)
        fingerprint = _request_fingerprint(req)
        if key not in seen:
            seen[key] = (fingerprint, item_index, req)
            deduped.append(req)
            continue
        previous_fingerprint, previous_index, previous_request = seen[key]
        if fingerprint == previous_fingerprint:
            continue
        conflicting_fields = _find_conflicting_duplicate_fields(previous_request, req)
        context, flavor, match_mode = key
        details = ", ".join(conflicting_fields) if conflicting_fields else "request attributes"
        raise ValueError(
            "Conflicting duplicate request detected for "
            f"context={context}, flavor={flavor}, match_mode={match_mode}. "
            f"Items #{previous_index} and #{item_index} differ in: {details}."
        )
    return deduped


def parse_request_file(path: Path) -> list[RequestEntry]:
    if str(path) == "-":
        raw_text = sys.stdin.read()
        if not raw_text.strip():
            raise ValueError(
                "No proxy-context input received on stdin.\n"
                "Pass requests via a heredoc with --request-file -, e.g.:\n"
                "cat <<'EOF' | python3 ... --request-file -\n...\nEOF\n"
                "or use --request-text / --request-file <path>."
            )
    else:
        if not path.exists():
            raise FileNotFoundError(f"Request file not found: {path}")
        raw_text = path.read_text(encoding="utf-8")
        if not raw_text.strip():
            raise ValueError(f"Request file is empty: {path}")
    return parse_request_raw(raw_text, path)


def parse_request_text(request_text: str) -> list[RequestEntry]:
    return parse_request_raw(request_text, Path("chat-input.txt"))


def extract_placeholders_from_template(template_text: str) -> set[str]:
    found = set(re.findall(r"\$\{([^}]+)\}", template_text))
    normalized = {f.replace(".", "_").replace("-", "_") for f in found}
    return found | normalized


def extract_placeholders_from_values(values_file: Path) -> set[str]:
    if not values_file.exists():
        return set()
    loaded = yaml.safe_load(values_file.read_text(encoding="utf-8"))
    env_vars = (loaded or {}).get("environment_variables", {})
    result: set[str] = set()
    if isinstance(env_vars, dict):
        for key, value in env_vars.items():
            if isinstance(key, str):
                result.add(key)
                if isinstance(value, dict):
                    for nested_key in value.keys():
                        if isinstance(nested_key, str):
                            result.add(f"{key}_{nested_key}")
    return result


def normalize_placeholders(raw_value: str, allowed_placeholders: set[str], warnings: list[str], strict: bool) -> str:
    value = (raw_value or "").strip()
    def replace(match: re.Match[str]) -> str:
        token = match.group(1).strip()
        normalized = token.replace(".", "_").replace("-", "_")
        if token in allowed_placeholders:
            return "${" + token + "}"
        if normalized in allowed_placeholders:
            return "${" + normalized + "}"
        if strict:
            raise ValueError(
                f"Unknown placeholder '${{{token}}}'. Add it to values file environment_variables or disable --strict-placeholders"
            )
        if token != normalized:
            warnings.append(f"Unknown placeholder '${{{token}}}', normalized to '${{{normalized}}}'")
            return "${" + normalized + "}"
        warnings.append(f"Unknown placeholder '${{{token}}}' kept as-is")
        return match.group(0)
    return re.sub(r"\$\{([^}]+)\}", replace, value)
