import pytest
from jsonschema.exceptions import SchemaError

from tkjsonyaml.schema import schema_enums, validate_data, validate_schema


def test_schema_enums_support_nested_properties_and_array_items():
    schema = {
        "type": "object",
        "properties": {
            "settings": {
                "type": "object",
                "properties": {"mode": {"enum": ["easy", "hard"]}},
            },
            "levels": {"type": "array", "items": {"enum": [1, 2, 3]}},
        },
    }

    assert schema_enums(schema, ("settings", "mode")) == ["easy", "hard"]
    assert schema_enums(schema, ("levels", 0)) == [1, 2, 3]
    assert schema_enums(schema, ("missing",)) == []


def test_schema_enums_resolve_local_references():
    schema = {
        "type": "object",
        "properties": {"state": {"$ref": "#/$defs/state"}},
        "$defs": {"state": {"enum": ["ready", "waiting"]}},
    }

    assert schema_enums(schema, ("state",)) == ["ready", "waiting"]


def test_schema_validation_uses_jsonschema():
    schema = {"type": "object", "required": ["name"]}
    validate_schema(schema)
    assert not validate_data(schema, {"name": "valid"})
    assert validate_data(schema, {})[0].validator == "required"

    with pytest.raises(SchemaError):
        validate_schema({"type": "not-a-jsonschema-type"})
