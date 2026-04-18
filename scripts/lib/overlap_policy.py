from __future__ import annotations

from dataclasses import dataclass, field

from .enums import MatchKindEnum, OverlapDispositionEnum, OverlapReasonEnum
from .models import MatchAssessment, OverlapRef, RouteBlueprint


@dataclass(frozen=True)
class RouteRecord:
    kind: MatchKindEnum
    value: str
    cluster: str | None
    literal_prefix: str | None = None


@dataclass
class PrefixTrieNode:
    children: dict[str, PrefixTrieNode] = field(default_factory=dict)
    terminal_values: list[str] = field(default_factory=list)

    def insert(self, path: str) -> None:
        node = self
        for segment in _path_segments(path):
            node = node.children.setdefault(segment, PrefixTrieNode())
        if path not in node.terminal_values:
            node.terminal_values.append(path)

    def find_parent_values(self, path: str) -> list[str]:
        node = self
        parents: list[str] = []
        for segment in _path_segments(path):
            next_node = node.children.get(segment)
            if next_node is None:
                break
            node = next_node
            parents.extend(node.terminal_values)
        return [value for value in parents if value != path]

    def find_descendant_values(self, path: str) -> list[str]:
        node = self
        for segment in _path_segments(path):
            next_node = node.children.get(segment)
            if next_node is None:
                return []
            node = next_node
        descendants: list[str] = []
        stack = [node]
        while stack:
            current = stack.pop()
            descendants.extend(current.terminal_values)
            stack.extend(current.children.values())
        return [value for value in descendants if value != path]


class ExistingRouteIndex:
    def __init__(
        self,
        prefixes: set[str],
        paths: set[str],
        safe_regexes: set[str],
        prefix_to_clusters: dict[str, set[str]],
        path_to_clusters: dict[str, set[str]],
        safe_regex_to_clusters: dict[str, set[str]],
    ) -> None:
        self.exact: dict[tuple[MatchKindEnum, str], list[RouteRecord]] = {}
        self.prefix_trie = PrefixTrieNode()
        self.path_trie = PrefixTrieNode()
        self.regex_by_literal_prefix: dict[str, list[RouteRecord]] = {}
        self.prefix_records_by_value: dict[str, list[RouteRecord]] = {}
        self.path_records_by_value: dict[str, list[RouteRecord]] = {}
        self.safe_regex_records_by_value: dict[str, list[RouteRecord]] = {}

        for prefix in sorted(prefixes):
            self._add_record(
                RouteRecord(
                    kind=MatchKindEnum.PREFIX,
                    value=prefix,
                    cluster=_single_cluster(prefix_to_clusters.get(prefix, set())),
                    literal_prefix=prefix,
                )
            )
        for path in sorted(paths):
            self._add_record(
                RouteRecord(
                    kind=MatchKindEnum.PATH,
                    value=path,
                    cluster=_single_cluster(path_to_clusters.get(path, set())),
                    literal_prefix=path,
                )
            )
        for safe_regex in sorted(safe_regexes):
            self._add_record(
                RouteRecord(
                    kind=MatchKindEnum.SAFE_REGEX,
                    value=safe_regex,
                    cluster=_single_cluster(safe_regex_to_clusters.get(safe_regex, set())),
                    literal_prefix=extract_literal_prefix_from_safe_regex(safe_regex),
                )
            )

    def _add_record(self, record: RouteRecord) -> None:
        key = (record.kind, record.value)
        records = self.exact.setdefault(key, [])
        if record not in records:
            records.append(record)
        if record.kind == MatchKindEnum.PREFIX:
            self.prefix_trie.insert(record.value)
            self.prefix_records_by_value.setdefault(record.value, []).append(record)
        elif record.kind == MatchKindEnum.PATH:
            self.path_trie.insert(record.value)
            self.path_records_by_value.setdefault(record.value, []).append(record)
        else:
            self.safe_regex_records_by_value.setdefault(record.value, []).append(record)
            if record.literal_prefix:
                self.regex_by_literal_prefix.setdefault(record.literal_prefix, []).append(record)

    def contains_exact(self, match_kind: MatchKindEnum, match_value: str) -> bool:
        return bool(self.exact.get((match_kind, match_value)))

    def exact_records(self, match_kind: MatchKindEnum, match_value: str) -> list[RouteRecord]:
        return list(self.exact.get((match_kind, match_value), []))

    def existing_clusters(self, match_kind: MatchKindEnum, match_value: str) -> set[str]:
        return {record.cluster for record in self.exact_records(match_kind, match_value) if record.cluster is not None}

    def parent_prefix_records(self, path: str) -> list[RouteRecord]:
        values = self.prefix_trie.find_parent_values(path)
        records: list[RouteRecord] = []
        for value in values:
            records.extend(self.prefix_records_by_value.get(value, []))
        return records

    def child_prefix_records(self, prefix: str) -> list[RouteRecord]:
        values = self.prefix_trie.find_descendant_values(prefix)
        records: list[RouteRecord] = []
        for value in values:
            records.extend(self.prefix_records_by_value.get(value, []))
        return records

    def exact_path_records(self, path: str) -> list[RouteRecord]:
        return list(self.path_records_by_value.get(path, []))

    def descendant_path_records(self, prefix: str) -> list[RouteRecord]:
        values = self.path_trie.find_descendant_values(prefix)
        records: list[RouteRecord] = []
        for value in values:
            records.extend(self.path_records_by_value.get(value, []))
        return records

    def regex_records_for_literal_prefix(self, prefix: str) -> list[RouteRecord]:
        return list(self.regex_by_literal_prefix.get(prefix, []))

    def context_family_records(self, value: str) -> list[RouteRecord]:
        records: list[RouteRecord] = []
        records.extend(self.exact_records(MatchKindEnum.PATH, value))
        records.extend(self.exact_records(MatchKindEnum.PREFIX, value))
        records.extend(self.regex_records_for_literal_prefix(value))
        return records

    def register(self, blueprint: RouteBlueprint) -> None:
        literal_prefix = blueprint.match_value if blueprint.match_kind != MatchKindEnum.SAFE_REGEX else extract_literal_prefix_from_safe_regex(blueprint.match_value)
        self._add_record(
            RouteRecord(
                kind=blueprint.match_kind,
                value=blueprint.match_value,
                cluster=blueprint.cluster_name,
                literal_prefix=literal_prefix,
            )
        )


def _single_cluster(clusters: set[str]) -> str | None:
    return next(iter(sorted(clusters))) if clusters else None


def _path_segments(path: str) -> list[str]:
    stripped = path.strip("/")
    return [] if not stripped else stripped.split("/")



def find_prefix_overlaps(new_prefix: str, index: ExistingRouteIndex) -> tuple[list[OverlapRef], list[OverlapRef]]:
    blocking_overlaps: dict[str, OverlapRef] = {}
    safe_overlaps: dict[str, OverlapRef] = {}
    for record in index.child_prefix_records(new_prefix):
        if record.value == "/":
            continue
        ref = OverlapRef(MatchKindEnum.PREFIX, record.value, OverlapReasonEnum.CHILD_PREFIX_ALREADY_EXISTS, True)
        blocking_overlaps[ref.render()] = ref
    for record in index.parent_prefix_records(new_prefix):
        if record.value == "/":
            continue
        ref = OverlapRef(MatchKindEnum.PREFIX, record.value, OverlapReasonEnum.PARENT_PREFIX_ALREADY_EXISTS, False)
        safe_overlaps[ref.render()] = ref
    for record in index.descendant_path_records(new_prefix):
        if record.value == "/":
            continue
        ref = OverlapRef(MatchKindEnum.PATH, record.value, OverlapReasonEnum.PREFIX_WOULD_SHADOW_PATH, True)
        blocking_overlaps[ref.render()] = ref
    return [blocking_overlaps[key] for key in sorted(blocking_overlaps)], [safe_overlaps[key] for key in sorted(safe_overlaps)]



def find_path_overlaps(new_path: str, index: ExistingRouteIndex) -> tuple[list[OverlapRef], list[OverlapRef]]:
    safe_overlaps: dict[str, OverlapRef] = {}
    for record in index.parent_prefix_records(new_path):
        if record.value == "/":
            continue
        ref = OverlapRef(MatchKindEnum.PREFIX, record.value, OverlapReasonEnum.PATH_UNDER_PREFIX, False)
        safe_overlaps[ref.render()] = ref
    return [], [safe_overlaps[key] for key in sorted(safe_overlaps)]



def extract_literal_prefix_from_safe_regex(regex_value: str) -> str | None:
    if not regex_value.startswith("^/"):
        return None
    chars: list[str] = ["/"]
    i = 2
    while i < len(regex_value):
        ch = regex_value[i]
        if ch == "\\":
            if i + 1 >= len(regex_value):
                break
            escaped = regex_value[i + 1]
            if escaped in {"/", ".", "-", "_"}:
                chars.append(escaped)
                i += 2
                continue
            break
        if ch.isalnum() or ch in {"/", ".", "-", "_"}:
            chars.append(ch)
            i += 1
            continue
        break
    prefix = "".join(chars).rstrip("/")
    return None if not prefix or prefix == "/" else prefix



def find_safe_regex_overlaps(new_regex: str, index: ExistingRouteIndex) -> tuple[list[OverlapRef], list[OverlapRef]]:
    blocking_overlaps: dict[str, OverlapRef] = {}
    safe_overlaps: dict[str, OverlapRef] = {}
    literal_prefix = extract_literal_prefix_from_safe_regex(new_regex)
    if not literal_prefix:
        return [], []
    for record in index.parent_prefix_records(literal_prefix):
        if record.value == "/":
            continue
        ref = OverlapRef(MatchKindEnum.PREFIX, record.value, OverlapReasonEnum.SAFE_REGEX_NESTED_UNDER_EXISTING, False)
        safe_overlaps[ref.render()] = ref
    for record in index.child_prefix_records(literal_prefix):
        ref = OverlapRef(MatchKindEnum.PREFIX, record.value, OverlapReasonEnum.SAFE_REGEX_WOULD_SHADOW_PREFIX, True)
        blocking_overlaps[ref.render()] = ref
    for record in index.exact_path_records(literal_prefix):
        ref = OverlapRef(MatchKindEnum.PATH, record.value, OverlapReasonEnum.SAFE_REGEX_WOULD_SHADOW_PATH, True)
        blocking_overlaps[ref.render()] = ref
    for record in index.descendant_path_records(literal_prefix):
        ref = OverlapRef(MatchKindEnum.PATH, record.value, OverlapReasonEnum.SAFE_REGEX_WOULD_SHADOW_PATH, True)
        blocking_overlaps[ref.render()] = ref
    for record in index.regex_records_for_literal_prefix(literal_prefix):
        if record.value == new_regex:
            continue
        ref = OverlapRef(MatchKindEnum.SAFE_REGEX, record.value, OverlapReasonEnum.SAFE_REGEX_SAME_LITERAL_PREFIX, True)
        blocking_overlaps[ref.render()] = ref
    for parent in index.parent_prefix_records(literal_prefix):
        for record in index.regex_records_for_literal_prefix(parent.value):
            ref = OverlapRef(MatchKindEnum.SAFE_REGEX, record.value, OverlapReasonEnum.SAFE_REGEX_NESTED_UNDER_EXISTING, False)
            safe_overlaps[ref.render()] = ref
    for child in index.child_prefix_records(literal_prefix):
        for record in index.regex_records_for_literal_prefix(child.value):
            ref = OverlapRef(MatchKindEnum.SAFE_REGEX, record.value, OverlapReasonEnum.SAFE_REGEX_WOULD_SHADOW_PREFIX, True)
            blocking_overlaps[ref.render()] = ref
    return [blocking_overlaps[key] for key in sorted(blocking_overlaps)], [safe_overlaps[key] for key in sorted(safe_overlaps)]



def assess_route_blueprint(blueprint: RouteBlueprint, index: ExistingRouteIndex) -> MatchAssessment:
    exists = index.contains_exact(blueprint.match_kind, blueprint.match_value)
    existing_clusters = index.existing_clusters(blueprint.match_kind, blueprint.match_value)
    if exists:
        return MatchAssessment(disposition=OverlapDispositionEnum.EXISTS, existing_clusters=existing_clusters)
    if blueprint.match_kind == MatchKindEnum.SAFE_REGEX:
        overlaps, safe_overlaps = find_safe_regex_overlaps(blueprint.match_value, index)
    elif blueprint.match_kind == MatchKindEnum.PREFIX:
        overlaps, safe_overlaps = find_prefix_overlaps(blueprint.match_value, index)
    else:
        overlaps, safe_overlaps = find_path_overlaps(blueprint.match_value, index)
    disposition = OverlapDispositionEnum.BLOCKING if overlaps else (OverlapDispositionEnum.SAFE if safe_overlaps else OverlapDispositionEnum.NONE)
    return MatchAssessment(
        disposition=disposition,
        existing_clusters=existing_clusters,
        blocking=tuple(overlaps),
        safe=tuple(safe_overlaps),
    )
