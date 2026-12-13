"""Compatibility exports for JSON Schema helpers."""

from jsonyamlcore.schema import (
    schema_default,
    schema_enums,
    schema_properties,
    schemas_at_path,
    validate_data,
    validate_schema,
)

__all__ = [
    "schema_default",
    "schema_enums",
    "schema_properties",
    "schemas_at_path",
    "validate_data",
    "validate_schema",
]
