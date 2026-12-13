"""JSON Schema helpers used by the editor."""

from __future__ import annotations

import copy
import re
from urllib.parse import unquote
from collections.abc import Mapping, Sequence
from typing import Any

from jsonschema.validators import validator_for


def validate_schema(schema: Mapping[str, Any]) -> None:
    """Raise the validator's schema error if the supplied schema is invalid."""
    validator_for(schema).check_schema(schema)


def schema_enums(
    schema: Mapping[str, Any], path: Sequence[str | int]
) -> list[Any]:
    """Return enum values for a property path, including local references."""
    current = schemas_at_path(schema, path)
    result: list[Any] = []
    for candidate in current:
        values = candidate.get("enum")
        if isinstance(values, list):
            result.extend(values)
        elif "const" in candidate:
            result.append(candidate["const"])
    return result


def schemas_at_path(
    schema: Mapping[str, Any], path: Sequence[str | int]
) -> list[Mapping[str, Any]]:
    """Find applicable schema fragments, including local references."""
    current: list[Mapping[str, Any]] = [schema]
    for part in path:
        next_schemas: list[Mapping[str, Any]] = []
        for candidate in _expand(current, schema):
            if isinstance(part, int):
                prefix = candidate.get("prefixItems", candidate.get("items"))
                if isinstance(prefix, list):
                    child = prefix[part] if part < len(prefix) else (
                        candidate.get("items") if "prefixItems" in candidate
                        else candidate.get("additionalItems")
                    )
                else:
                    child = candidate.get("items")
            else:
                properties = candidate.get("properties", {})
                child = properties.get(part) if isinstance(properties, Mapping) else None
                if child is None:
                    child = _pattern_property(candidate, part)
                if child is None:
                    child = candidate.get("additionalProperties")
            if isinstance(child, Mapping):
                next_schemas.append(child)
        current = next_schemas
        if not current:
            return []
    return _expand(current, schema)


def schema_properties(schema: Mapping[str, Any], path: Sequence[str | int]) -> list[str]:
    """Return named properties available at a document path."""
    result: list[str] = []
    for candidate in schemas_at_path(schema, path):
        properties = candidate.get("properties", {})
        if isinstance(properties, Mapping):
            result.extend(key for key in properties if key not in result)
    return result


def schema_default(
    schema: Mapping[str, Any], path: Sequence[str | int], *, _depth: int = 0
) -> Any:
    """Suggest an editable starting value; validation still applies on insertion."""
    candidates = schemas_at_path(schema, path)
    for keyword in ("default", "const"):
        for candidate in candidates:
            if keyword in candidate:
                return copy.deepcopy(candidate[keyword])
    for candidate in candidates:
        values = candidate.get("enum")
        if isinstance(values, list) and values:
            return copy.deepcopy(values[0])

    if _depth >= 12:
        return None
    types = [candidate.get("type") for candidate in candidates]
    kind = next(
        (value if isinstance(value, str) else value[0]
         for value in types if isinstance(value, str) or isinstance(value, list) and value),
        None,
    )
    if kind is None:
        if any("properties" in candidate for candidate in candidates):
            kind = "object"
        elif any(
            "items" in candidate or "prefixItems" in candidate
            for candidate in candidates
        ):
            kind = "array"
    if kind == "object":
        required = []
        for candidate in candidates:
            names = candidate.get("required", [])
            if isinstance(names, list):
                required.extend(name for name in names if name not in required)
        return {
            name: schema_default(schema, (*path, name), _depth=_depth + 1)
            for name in required
        }
    if kind == "array":
        count = min(
            max((candidate.get("minItems", 0) for candidate in candidates), default=0),
            20,
        )
        if _depth >= 3:
            count = 0
        return [
            schema_default(schema, (*path, index), _depth=_depth + 1)
            for index in range(count)
        ]
    if kind == "string":
        length = min(
            max((candidate.get("minLength", 0) for candidate in candidates), default=0),
            100,
        )
        return "a" * length
    if kind in ("integer", "number"):
        minimum = next(
            (candidate["minimum"] for candidate in candidates if "minimum" in candidate),
            0,
        )
        return minimum
    if kind == "boolean":
        return False
    return None


def validate_data(schema: Mapping[str, Any], data: Any) -> list[Any]:
    """Return validation errors for data against a JSON Schema."""
    validator = validator_for(schema)(schema)
    return list(validator.iter_errors(data))


def _expand(
    schemas: Sequence[Mapping[str, Any]],
    root: Mapping[str, Any],
    seen: frozenset[str] = frozenset(),
) -> list[Mapping[str, Any]]:
    expanded: list[Mapping[str, Any]] = []
    for schema in schemas:
        reference = schema.get("$ref")
        if isinstance(reference, str) and reference not in seen:
            target = _resolve_reference(root, reference)
            if isinstance(target, Mapping):
                expanded.extend(
                    _expand([target], root, seen | {reference})
                )
        expanded.append(schema)
        for keyword in ("then", "else"):
            branch = schema.get(keyword)
            if isinstance(branch, Mapping):
                expanded.extend(_expand([branch], root, seen))
        for keyword in ("allOf", "anyOf", "oneOf"):
            branches = schema.get(keyword, [])
            if isinstance(branches, list):
                expanded.extend(
                    _expand(
                        [branch for branch in branches if isinstance(branch, Mapping)],
                        root,
                        seen,
                    )
                )
    return expanded


def _resolve_reference(root: Mapping[str, Any], reference: str) -> Any:
    if reference == "#":
        return root
    if reference.startswith("#") and not reference.startswith("#/"):
        return _find_anchor(root, unquote(reference[1:]))
    if not reference.startswith("#/"):
        return None
    value: Any = root
    for token in reference[2:].split("/"):
        key = unquote(token).replace("~1", "/").replace("~0", "~")
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


def _pattern_property(schema: Mapping[str, Any], name: str) -> Any:
    patterns = schema.get("patternProperties")
    if not isinstance(patterns, Mapping):
        return None
    for pattern, child in patterns.items():
        try:
            if re.search(pattern, name):
                return child
        except re.error:
            continue
    return None


def _find_anchor(node: Any, name: str) -> Any:
    if isinstance(node, Mapping):
        if node.get("$anchor") == name or node.get("$id") == f"#{name}":
            return node
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = _find_anchor(child, name)
        if found is not None:
            return found
    return None
