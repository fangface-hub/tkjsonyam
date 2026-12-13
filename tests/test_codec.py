import json

from tkjsonyaml.codec import dump_document, load_document


def test_compatibility_exports_use_jsonyamlcore():
    from jsonyamlcore.codec import dump_document as core_dump
    from jsonyamlcore.schema import schema_default as core_default
    from tkjsonyaml.schema import schema_default

    assert dump_document is core_dump
    assert schema_default is core_default


def test_json_options_are_forwarded():
    assert dump_document(
        {"answer": 42}, "json", json_options={"indent": 4}
    ) == '{\n    "answer": 42\n}'


def test_yaml_round_trip_preserves_comments_after_value_edit():
    data = load_document("# keep this comment\nname: before\n", "yaml")
    data["name"] = "after"

    output = dump_document(data, "yaml")

    assert "# keep this comment" in output
    assert "name: after" in output


def test_yaml_indent_options_are_forwarded():
    output = dump_document(
        {"items": ["one", "two"]},
        "yaml",
        yaml_options={"indent": {"mapping": 2, "sequence": 4, "offset": 2}},
    )

    assert output == "items:\n  - one\n  - two\n"


def test_json_output_is_valid_and_customizable():
    output = dump_document(
        {"value": "日本語"},
        "json",
        json_options={"ensure_ascii": True, "sort_keys": True},
    )

    assert json.loads(output) == {"value": "日本語"}
    assert "\\u" in output


def test_yaml_dates_are_serialized_to_json():
    data = load_document("when: 2024-01-02\n", "yaml")

    assert json.loads(dump_document(data, "json")) == {"when": "2024-01-02"}


def test_unknown_yaml_option_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="Unknown YAML option"):
        dump_document({"a": 1}, "yaml", yaml_options={"bogus": 1})
