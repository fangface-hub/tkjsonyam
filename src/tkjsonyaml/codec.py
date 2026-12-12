"""JSON and round-trip YAML serialization helpers."""

from __future__ import annotations

import json
from datetime import date, datetime, time
from io import StringIO
from typing import Any

from ruamel.yaml import YAML


def normalize_format(document_format: str) -> str:
    """Return a supported format name."""
    normalized = document_format.lower().lstrip(".")
    if normalized not in {"json", "yaml", "yml"}:
        raise ValueError("format must be 'json', 'yaml', or 'yml'")
    return "yaml" if normalized == "yml" else normalized


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable")


def load_document(text: str, document_format: str) -> Any:
    """Parse JSON or YAML text, retaining YAML comments and formatting data."""
    normalized = normalize_format(document_format)
    if normalized == "json":
        return json.loads(text)
    return YAML(typ="rt").load(text)


def dump_document(
    data: Any,
    document_format: str,
    *,
    json_options: dict[str, Any] | None = None,
    yaml_options: dict[str, Any] | None = None,
) -> str:
    """Serialize a document with caller-configurable format-specific options."""
    normalized = normalize_format(document_format)
    if normalized == "json":
        options = {"indent": 2, "ensure_ascii": False, "default": _json_default, "allow_nan": False}
        options.update(json_options or {})
        return json.dumps(data, **options)

    yaml = YAML(typ="rt")
    options = dict(yaml_options or {})
    indent = options.pop("indent", None)
    if indent is not None:
        if isinstance(indent, dict):
            yaml.indent(**indent)
        else:
            yaml.indent(mapping=indent, sequence=indent, offset=0)
    for name, value in options.items():
        if not hasattr(yaml, name):
            raise ValueError(f"Unknown YAML option: {name}")
        setattr(yaml, name, value)

    stream = StringIO()
    yaml.dump(data, stream)
    return stream.getvalue()
