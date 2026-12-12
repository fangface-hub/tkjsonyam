"""JSON Schema helpers used by the editor."""

from __future__ import annotations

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
    current: list[Mapping[str, Any]] = [schema]
    root = schema
    for part in path:
        next_schemas: list[Mapping[str, Any]] = []
        for candidate in _expand(current, root):
            if isinstance(part, int):
                child = candidate.get("items")
            else:
                child = candidate.get("properties", {}).get(part)
            if isinstance(child, Mapping):
                next_schemas.append(child)
        current = next_schemas
        if not current:
            return []

    result: list[Any] = []
    for candidate in _expand(current, root):
        values = candidate.get("enum")
        if isinstance(values, list):
            result.extend(values)
    return result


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
    if not reference.startswith("#/"):
        return None
    value: Any = root
    for token in reference[2:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value
