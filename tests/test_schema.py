import pytest
from jsonschema.exceptions import SchemaError

from tkjsonyaml.schema import (
    schema_default, schema_enums, schema_properties, validate_data, validate_schema,
)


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


def test_suggestions_follow_references_array_positions_and_required_properties():
    schema = {
        "$defs": {
            "item": {
                "type": "object",
                "required": ["name", "enabled"],
                "properties": {
                    "name": {"enum": ["first", "second"]},
                    "enabled": {"type": "boolean", "default": True},
                },
            }
        },
        "properties": {
            "items": {"type": "array", "items": {"$ref": "#/$defs/item"}},
            "tuple": {
                "prefixItems": [{"const": "first"}],
                "items": {"type": "integer"},
            },
        },
    }

    assert schema_properties(schema, ("items", 0)) == ["name", "enabled"]
    assert schema_default(schema, ("items", 0)) == {"name": "first", "enabled": True}
    assert schema_default(schema, ("tuple", 0)) == "first"
    assert schema_default(schema, ("tuple", 1)) == 0


def test_recursive_schema_suggestion_is_bounded():
    schema = {
        "type": "object",
        "required": ["next"],
        "properties": {"next": {"$ref": "#"}},
    }
    value = schema_default(schema, ())
    for _ in range(12):
        value = value["next"]
    assert value is None


def test_pattern_properties_const_then_and_percent_refs():
    from tkjsonyaml.schema import schema_enums, schemas_at_path

    schema = {
        "patternProperties": {"^x-": {"const": 1}},
        "if": {"properties": {"a": {}}},
        "then": {"properties": {"a": {"enum": ["p"]}}},
        "$defs": {"a b": {"enum": ["q"]}},
        "properties": {"r": {"$ref": "#/$defs/a%20b"}},
    }
    assert schema_enums(schema, ["x-k"]) == [1]
    assert schema_enums(schema, ["a"]) == ["p"]
    assert schema_enums(schema, ["r"]) == ["q"]
    assert schemas_at_path(schema, ["zzz"]) == []


def test_nan_is_rejected_in_json_output():
    import pytest
    from tkjsonyaml.codec import dump_document

    with pytest.raises(ValueError):
        dump_document({"a": float("nan")}, "json")


def test_anchor_references_are_resolved():
    from tkjsonyaml.schema import schema_enums

    schema = {
        "$defs": {"c": {"$anchor": "color", "enum": ["red"]}},
        "properties": {"c": {"$ref": "#color"}},
    }
    assert schema_enums(schema, ["c"]) == ["red"]
