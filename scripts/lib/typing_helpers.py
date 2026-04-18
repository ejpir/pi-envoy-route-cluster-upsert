from __future__ import annotations

from typing import Any, TypeAlias, TypeGuard

JSONScalar: TypeAlias = str | int | float | bool | None
JSONValue: TypeAlias = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]
JSONDict: TypeAlias = dict[str, JSONValue]


def is_json_dict(value: JSONValue | object) -> TypeGuard[JSONDict]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def is_dict_str_any(value: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def is_list_of_dict_str_any(value: object) -> TypeGuard[list[dict[str, Any]]]:
    return isinstance(value, list) and all(is_dict_str_any(item) for item in value)
