import json
import os
import pytest

tk = pytest.importorskip("tkinter")
from jsonschema.exceptions import SchemaError
from tkjsonyaml import JsonYamlEditor
from tkjsonyaml.editor import _AddDialog, _CommentDialog, _is_schema_properties_path


pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="Tkinter tests need a display"
)


def test_enum_values_are_enforced_and_written_to_document():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={"mode": "safe"},
        schema={
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": ["safe", "fast"]}},
        },
    )
    item = editor.tree.get_children("")[0]
    mode_item = editor.tree.get_children(item)[0]

    with pytest.raises(ValueError, match="permitted enum"):
        editor._prepare_edit(mode_item, "unsafe")

    value, display = editor._prepare_edit(mode_item, '"fast"')
    editor._accept_edit(mode_item, value)

    assert display == '"fast"'
    assert editor.data["mode"] == "fast"
    root.destroy()


def test_structure_edits_validate_and_preserve_yaml_comments():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        document_format="yaml",
        schema={
            "type": "object",
            "required": ["items"],
            "properties": {
                "items": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "maxItems": 2,
                }
            },
            "additionalProperties": False,
        },
    )
    editor.loads("# keep this\nitems: [1]\n")
    editor._add_value(("items",), None, 2)
    assert editor.data["items"] == [1, 2]
    with pytest.raises(ValueError):
        editor._add_value(("items",), None, 3)
    with pytest.raises(ValueError):
        editor._delete_value(("items",))
    with pytest.raises(ValueError):
        editor._add_value((), "extra", 1)
    editor._delete_value(("items", 0))
    assert editor.data["items"] == [2]
    assert "# keep this" in editor.dumps()
    root_item = editor.tree.get_children("")[0]
    items = editor.tree.get_children(root_item)[0]
    assert editor._paths[editor.tree.get_children(items)[0]] == ("items", 0)
    root.destroy()


def test_schema_tree_changes_update_validation_without_corrupting_schema():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={"items": [1]})
    editor._add_value((), "type", "object", schema_mode=True)
    editor._add_value((), "properties", {"items": {"type": "array"}}, schema_mode=True)
    editor._add_value(("properties", "items"), "maxItems", 1, schema_mode=True)
    with pytest.raises(ValueError):
        editor._add_value(("items",), None, 2)
    with pytest.raises(SchemaError):
        editor._add_value((), "required", "not-an-array", schema_mode=True)
    assert "required" not in editor.schema
    editor._delete_value(("properties", "items", "maxItems"), schema_mode=True)
    editor._add_value(("items",), None, 2)
    assert editor.data == {"items": [1, 2]}

    schema_root = editor.schema_tree.get_children("")[0]
    type_item = editor.schema_tree.get_children(schema_root)[0]
    with pytest.raises(SchemaError):
        editor._prepare_edit(type_item, "invalid", schema_mode=True)
    assert editor.schema["type"] == "object"
    root.destroy()


def test_add_dialog_and_buttons_use_schema_suggestions():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={"items": []},
        schema={
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {"name": {"default": "new"}},
                    },
                }
            }
        },
    )
    root_item = editor.tree.get_children("")[0]
    items = editor.tree.get_children(root_item)[0]
    editor.tree.selection_set(items)
    button_labels = [
        child.cget("text")
        for child in editor.winfo_children()[0].winfo_children()
        if child.winfo_class() == "TButton"
    ]
    assert button_labels == [
        "Add child key", "Add selected list item", "Delete selected", "Edit comments",
        "No errors",
    ]

    def accept_dialog():
        dialog = next(widget for widget in editor.winfo_children() if isinstance(widget, _AddDialog))
        assert dialog.title() == 'Add list item to "items"'
        assert dialog.value.get() == '{"name": "new"}'
        dialog.ok()

    root.after(100, accept_dialog)
    editor._add_list_item()
    assert editor.data == {"items": [{"name": "new"}]}
    root_item = editor.tree.get_children("")[0]
    items = editor.tree.get_children(root_item)[0]
    editor.tree.selection_set(editor.tree.get_children(items)[0])
    editor._delete_selected()
    assert editor.data == {"items": []}
    root.destroy()


def test_add_nested_containers_and_scalar_with_schema():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={},
        schema={
            "type": "object",
            "$defs": {"entry": {"type": "object", "properties": {"name": {"type": "string"}}}},
            "properties": {
                "settings": {
                    "type": "object",
                    "properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/entry"}}},
                }
            },
        },
    )

    def add_at(path, expected_kind, *, value=None):
        item = next(item for item, item_path in editor._paths.items() if item_path == path)
        editor.tree.selection_set(item)

        def accept():
            dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
            assert dialog.kind.get() == expected_kind
            if value is not None:
                dialog.value.delete(0, "end")
                dialog.value.insert(0, value)
            else:
                assert dialog.value.get() == ""
                assert str(dialog.value.cget("state")) == "disabled"
            dialog.ok()

        root.after(20, accept)
        editor._add_selected()

    add_at((), "Empty object")
    add_at(("settings",), "Empty array")
    add_at(("settings", "items"), "Empty object")
    add_at(("settings", "items", 0), "JSON value", value='"example"')
    expected = {"settings": {"items": [{"name": "example"}]}}
    assert editor.data == expected
    for document_format in ("json", "yaml"):
        serialized = editor.dumps(document_format)
        editor.loads(serialized, document_format)
        assert editor.data == expected
    root.destroy()


@pytest.mark.parametrize(
    "property_schema",
    [
        {"oneOf": [{"type": "object"}, {"type": "array"}]},
        {"anyOf": [{"type": "object"}, {"type": "string"}]},
        {"type": ["object", "array"]},
    ],
)
def test_ambiguous_schema_requires_explicit_value_type(property_schema):
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root, data={}, schema={"properties": {"value": property_schema}}
    )
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def accept():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        assert dialog.kind.get() == ""
        assert not dialog.validate()
        assert dialog.error.get() == "Select a value type."
        dialog.kind.set("Empty object")
        dialog._update_value_state()
        dialog.ok()

    root.after(20, accept)
    editor._add_child_key()
    assert editor.data == {"value": {}}
    root.destroy()


def test_parent_branches_and_changing_property_update_value_type():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={},
        schema={
            "properties": {"clear": {"type": "array"}},
            "anyOf": [
                {"properties": {"choice": {"type": "object"}}},
                {"properties": {"choice": {"type": "string"}}},
            ],
        },
    )
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def accept():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        dialog.name.set("choice")
        dialog._suggest()
        assert dialog.kind.get() == ""
        dialog.name.set("clear")
        dialog._suggest()
        assert dialog.kind.get() == "Empty array"
        dialog.ok()

    root.after(20, accept)
    editor._add_child_key()
    assert editor.data == {"clear": []}
    root.destroy()


def test_unconstrained_parent_branch_does_not_choose_a_type():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={},
        schema={"anyOf": [{"properties": {"value": {"type": "object"}}}, {}]},
    )
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def accept():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        assert dialog.kind.get() == ""
        dialog.kind.set("JSON value")
        dialog._update_value_state()
        dialog.value.insert(0, '"text"')
        dialog.ok()

    root.after(20, accept)
    editor._add_child_key()
    assert editor.data == {"value": "text"}
    root.destroy()


def test_empty_container_still_respects_schema_validation():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={},
        schema={
            "properties": {
                "value": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {"name": {"type": "string"}},
                }
            }
        },
    )
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def accept_empty():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        assert dialog.kind.get() == "Schema suggestion"
        dialog.kind.set("Empty object")
        dialog._update_value_state()
        dialog.ok()

    root.after(20, accept_empty)
    editor._add_child_key()
    assert editor.data == {}
    assert "required property" in editor._status.get()
    root.destroy()


def test_no_schema_retains_json_input_and_offers_container_choice():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={})
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def add_scalar():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        assert dialog.kind.get() == "JSON value"
        dialog.name.set("count")
        dialog.value.delete(0, "end")
        dialog.value.insert(0, "42")
        dialog.ok()

    root.after(20, add_scalar)
    editor._add_child_key()
    assert editor.data == {"count": 42}

    def add_array():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _AddDialog))
        dialog.name.set("items")
        dialog.kind.set("Empty array")
        dialog._update_value_state()
        dialog.ok()

    root.after(20, add_array)
    editor._add_child_key()
    assert editor.data == {"count": 42, "items": []}
    root.destroy()


def test_invalid_existing_document_can_be_repaired_incrementally():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root, data={}, schema={"type": "object", "required": ["a", "b"]}
    )
    editor._add_value((), "a", 1)
    editor._add_value((), "b", 2)
    with pytest.raises(ValueError):
        editor._delete_value(("a",))
    assert editor.data == {"a": 1, "b": 2}
    root.destroy()


def test_error_status_is_single_line_and_bounded():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={})

    editor._show_error("Validation failed:\n" + "detail " * 30)

    assert len(editor._status.get()) <= 80
    assert "\n" not in editor._status.get()
    assert editor._status.get().endswith("...")
    root.destroy()


@pytest.mark.parametrize("show_visible", [False, True])
@pytest.mark.parametrize("show_enabled", [False, True])
@pytest.mark.parametrize("readonly_visible", [False, True])
@pytest.mark.parametrize("readonly_enabled", [False, True])
def test_schema_checkbox_options_are_independent(
    show_visible, show_enabled, readonly_visible, readonly_enabled
):
    root = tk.Tk()
    editor = JsonYamlEditor(
        root, data={"x": 1}, schema={"type": "object"},
        show_schema=True, schema_readonly=True,
        show_schema_checkbox_visible=show_visible,
        show_schema_checkbox_enabled=show_enabled,
        schema_readonly_checkbox_visible=readonly_visible,
        schema_readonly_checkbox_enabled=readonly_enabled,
    )
    editor.pack(fill="both", expand=True)
    show = editor._show_schema_checkbox
    readonly = editor._schema_readonly_checkbox
    assert bool(show.winfo_manager()) is show_visible
    assert bool(readonly.winfo_manager()) is readonly_visible
    assert show.instate(["!disabled"]) is show_enabled
    assert readonly.instate(["!disabled"]) is readonly_enabled
    assert str(editor._schema_tab) in editor.notebook.tabs()
    schema_root = editor.schema_tree.get_children("")[0]
    type_item = editor.schema_tree.get_children(schema_root)[0]
    assert editor.schema_tree.start_edit((type_item, "#1")) is False
    editor.notebook.select(editor._schema_tab)
    editor._delete_selected()
    assert editor.schema == {"type": "object"}

    show.invoke()
    readonly.invoke()
    assert editor.show_schema is not show_enabled
    assert editor.schema_readonly is not readonly_enabled
    assert (str(editor._schema_tab) in editor.notebook.tabs()) is not show_enabled

    editor.show_schema = True
    editor.schema_readonly = False
    assert str(editor._schema_tab) in editor.notebook.tabs()
    editor.notebook.select(editor._schema_tab)
    root.update()
    assert editor.schema_tree.start_edit((type_item, "#1")) is True
    editor.schema_tree.cancel_edit()
    root.destroy()


def test_error_details_follow_validation_changes_and_preserve_full_message():
    root = tk.Tk()
    root.withdraw()
    long_name = "required_" + "x" * 200
    editor = JsonYamlEditor(
        root, data={}, schema={"type": "object", "required": [long_name, "other"]}
    )
    button = editor._error_button
    assert button.cget("text") == "Error details"
    assert button.instate(["!disabled"])
    button.invoke()
    dialog = editor._error_dialog
    text = editor._error_text
    assert dialog is not None and text is not None
    assert text.get("1.0", "end-1c") == editor._error_detail
    assert long_name in text.get("1.0", "end-1c")
    assert text.cget("state") == "disabled"

    editor._add_value((), long_name, 1)
    assert editor._error_dialog is dialog
    assert "other" in text.get("1.0", "end-1c")
    assert long_name not in text.get("1.0", "end-1c")
    editor._add_value((), "other", 2)
    assert button.cget("text") == "No errors"
    assert button.instate(["disabled"])
    assert text.get("1.0", "end-1c") == "No errors."
    dialog.destroy()
    button.invoke()
    assert not dialog.winfo_exists()

    editor._show_error("first line\n" + "detail " * 100)
    button.invoke()
    assert editor._error_text.get("1.0", "end-1c") == "first line\n" + "detail " * 100
    editor.load({})
    assert long_name in editor._error_text.get("1.0", "end-1c")
    editor.set_schema(None)
    assert editor._error_text.get("1.0", "end-1c") == "No errors."
    root.destroy()


def test_hidden_schema_and_locked_controls_keep_validation_and_readonly():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root, data={}, schema={"type": "object", "required": ["name"]},
        show_schema=False, schema_readonly=True,
        show_schema_checkbox_visible=False,
        schema_readonly_checkbox_enabled=False,
    )
    assert str(editor._schema_tab) not in editor.notebook.tabs()
    assert "name" in editor._error_detail
    editor._schema_readonly_checkbox.invoke()
    assert editor.schema_readonly
    editor.show_schema = True
    editor.notebook.select(editor._schema_tab)
    schema_root = editor.schema_tree.get_children("")[0]
    editor.schema_tree.selection_set(schema_root)
    editor._delete_selected()
    assert editor.schema == {"type": "object", "required": ["name"]}
    editor.notebook.select(0)
    editor._add_value((), "name", "example")
    assert editor._error_button.instate(["disabled"])
    root.destroy()


def test_successful_scalar_edit_retains_remaining_validation_error():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root, data={"value": 1},
        schema={"required": ["missing"], "properties": {"value": {"type": "integer"}}},
    )
    item = next(item for item, path in editor._paths.items() if path == ("value",))
    entry = tk.Entry(root)
    entry.insert(0, "2")
    editor.tree.update_cell((item, "#1"), entry)
    assert editor.data["value"] == 2
    assert "missing" in editor._error_detail
    root.destroy()


def test_schema_tab_buttons_and_property_suggestions():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={})
    editor.notebook.select(1)
    editor.schema_tree.selection_set(editor.schema_tree.get_children("")[0])

    def add_schema_type():
        dialog = next(widget for widget in editor.winfo_children() if isinstance(widget, _AddDialog))
        dialog.name.set("type")
        dialog.value.delete(0, "end")
        dialog.value.insert(0, '"object"')
        dialog.ok()

    root.after(100, add_schema_type)
    editor._add_selected()
    assert editor.schema == {"type": "object"}

    editor._add_value((), "properties", {"color": {"enum": ["red", "blue"]}}, schema_mode=True)
    editor.notebook.select(0)
    editor.tree.selection_set(editor.tree.get_children("")[0])

    def add_suggested_property():
        dialog = next(widget for widget in editor.winfo_children() if isinstance(widget, _AddDialog))
        assert dialog.name.get() == "color"
        assert dialog.value.get() == '"red"'
        dialog.ok()

    root.after(100, add_suggested_property)
    editor._add_selected()
    assert editor.data == {"color": "red"}
    root.destroy()


@pytest.mark.parametrize(
    ("input_value", "expected"),
    [
        ("object", {"type": "object"}),
        ("null", {"type": "null"}),
        ('{"type": "string", "minLength": 2}', {"type": "string", "minLength": 2}),
    ],
)
def test_add_schema_property_with_type_choice_or_custom_schema(input_value, expected):
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={}, schema={"properties": {}})
    editor.notebook.select(1)
    schema_root = editor.schema_tree.get_children("")[0]
    editor.schema_tree.selection_set(editor.schema_tree.get_children(schema_root)[0])

    def add_property():
        dialog = next(widget for widget in editor.winfo_children() if isinstance(widget, _AddDialog))
        assert dialog.name.winfo_class() == "TEntry"
        assert dialog.value.winfo_class() == "TCombobox"
        assert dialog.value.get() == "string"
        dialog.name.insert(0, "sample")
        dialog.value.set(input_value)
        dialog.ok()

    root.after(100, add_property)
    editor._add_selected()
    assert editor.schema == {"properties": {"sample": expected}}
    root.destroy()


def test_schema_properties_path_distinguishes_property_names_and_schema_keywords():
    schema = {
        "properties": {
            "properties": {"type": "object", "properties": {}},
            "nested": {"items": {"properties": {}}},
        },
        "allOf": [{"properties": {}}],
        "default": {"properties": {}},
    }
    assert _is_schema_properties_path(schema, ("properties",))
    assert not _is_schema_properties_path(schema, ("properties", "properties"))
    assert _is_schema_properties_path(schema, ("properties", "properties", "properties"))
    assert _is_schema_properties_path(schema, ("properties", "nested", "items", "properties"))
    assert _is_schema_properties_path(schema, ("allOf", 0, "properties"))
    assert not _is_schema_properties_path(schema, ("default", "properties"))


def test_input_data_is_copied_not_mutated():
    root = tk.Tk()
    root.withdraw()
    source = {"v": "a"}
    editor = JsonYamlEditor(
        root,
        data=source,
        schema={"type": "object", "properties": {"v": {"enum": ["a", 1]}}},
    )
    item = editor.tree.get_children(editor.tree.get_children("")[0])[0]
    editor._accept_edit(item, 1)

    assert source == {"v": "a"}
    assert editor.data == {"v": 1}
    root.destroy()


def test_integer_can_be_edited_to_float_and_literal_style_is_kept():
    from ruamel.yaml.scalarstring import LiteralScalarString
    from tkjsonyaml.editor import _parse_scalar

    assert _parse_scalar("1.5", 1) == 1.5
    with pytest.raises(ValueError):
        _parse_scalar("nan", 1)
    result = _parse_scalar("x\ny", LiteralScalarString("a"))
    assert isinstance(result, LiteralScalarString)


def test_enum_options_are_narrowed_by_matching_oneof_branch():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={"kind": "a", "v": "x"},
        schema={
            "type": "object",
            "oneOf": [
                {"properties": {"kind": {"const": "a"}, "v": {"enum": ["x", "y"]}}},
                {"properties": {"kind": {"const": "b"}, "v": {"enum": ["z"]}}},
            ],
        },
    )

    assert editor._enum_values(("v",)) == ["x", "y"]
    root.destroy()


def test_core_schema_suggestions_work_in_editor():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(
        root,
        data={"x-mode": "red", "color": "red"},
        schema={
            "$defs": {"colors": {"$anchor": "colors", "enum": ["red", "blue"]}},
            "patternProperties": {"^x-": {"const": "red"}},
            "properties": {"color": {"$ref": "#colors"}},
        },
    )

    assert editor._enum_values(("x-mode",)) == ["red"]
    assert editor._enum_values(("color",)) == ["red", "blue"]
    root.destroy()


def test_editor_rejects_nonfinite_json_output():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={"value": float("nan")})

    with pytest.raises(ValueError):
        editor.dumps()
    root.destroy()


def test_comment_dialog_edits_comments_across_format_switches():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, document_format="yaml")
    editor.loads("# header\nfirst: 1\n# before second\nsecond: 2 # old inline\n# footer\n")
    item = next(item for item, path in editor._paths.items() if path == ("second",))
    editor.tree.selection_set(item)

    def edit():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _CommentDialog))
        assert dialog.before.get("1.0", "end-1c") == "before second"
        assert dialog.inline.get() == "old inline"
        assert dialog.header.get("1.0", "end-1c") == "header"
        assert dialog.footer.get("1.0", "end-1c") == "footer"
        dialog.before.delete("1.0", "end")
        dialog.before.insert("1.0", "new before\nsecond line")
        dialog.inline.delete(0, "end")
        dialog.inline.insert(0, "new inline")
        dialog.footer.delete("1.0", "end")
        dialog.footer.insert("1.0", "new footer")
        dialog.ok()

    root.after(20, edit)
    editor._edit_comments()
    editor.document_format = "json"
    assert json.loads(editor.dumps()) == {"first": 1, "second": 2}
    assert "new inline" not in editor.dumps()
    editor.document_format = "yaml"
    output = editor.dumps()
    assert "# header" in output
    assert "# new before\n# second line\nsecond: 2" in output
    assert "# new inline" in output
    assert output.rstrip().endswith("# new footer")
    editor.loads('{"new": 3}', "json")
    assert "new inline" not in editor.dumps("yaml")
    root.destroy()


def test_comment_dialog_available_for_json_and_rejects_schema_tab():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, data={"value": 1}, document_format="json")
    item = next(item for item, path in editor._paths.items() if path == ("value",))
    editor.tree.selection_set(item)

    def edit():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _CommentDialog))
        dialog.inline.insert(0, "from JSON")
        dialog.ok()

    root.after(20, edit)
    editor._edit_comments()
    assert "from JSON" not in editor.dumps()
    assert "# from JSON" in editor.dumps("yaml")
    editor.notebook.select(1)
    editor._edit_comments()
    assert "Data tab" in editor._status.get()
    root.destroy()


def test_root_scalar_comments_survive_edits_and_format_switch():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, document_format="yaml")
    editor.loads("# header\n42 # old\n...\n# footer\n")

    def edit():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _CommentDialog))
        assert dialog.header.get("1.0", "end-1c") == "header"
        assert dialog.inline.get() == "old"
        assert dialog.footer.get("1.0", "end-1c") == "footer"
        dialog.inline.delete(0, "end")
        dialog.inline.insert(0, "updated")
        dialog.ok()

    root.after(20, edit)
    editor._edit_comments()
    assert json.loads(editor.dumps("json")) == 42
    result = editor.dumps("yaml")
    assert "# header" in result
    assert "42" in result and "# updated" in result
    assert result.rstrip().endswith("# footer")
    root.destroy()


def test_load_preserves_comments_from_parsed_yaml_data():
    from jsonyamlcore import load_document

    root = tk.Tk()
    root.withdraw()
    data = load_document("value: 1 # original\n", "yaml")
    editor = JsonYamlEditor(root, data=data, document_format="json")
    assert "# original" in editor.dumps("yaml")
    editor.load({"plain": 2})
    assert "# original" not in editor.dumps("yaml")
    root.destroy()


def test_yaml_aliases_and_merge_keys_remain_usable():
    from jsonyamlcore import load_document

    text = "defaults: &defaults\n  enabled: true\nitem:\n  <<: *defaults\n  name: example\n"
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, document_format="yaml")
    editor.loads(text)
    assert editor.data["item"]["enabled"] is True
    result = editor.dumps()
    assert load_document(result, "yaml") == editor.data
    assert "<<:" in result
    root.destroy()


def test_empty_comments_can_be_removed_and_added():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, document_format="yaml")
    editor.loads("#\na: 1 #\n")
    item = next(item for item, path in editor._paths.items() if path == ("a",))
    editor.tree.selection_set(item)

    def remove():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _CommentDialog))
        assert dialog.empty_flags[1].get()
        assert dialog.empty_flags[2].get()
        dialog.empty_flags[1].set(False)
        dialog.empty_flags[2].set(False)
        dialog.ok()

    root.after(20, remove)
    editor._edit_comments()
    assert "#" not in editor.dumps()

    def add():
        dialog = next(w for w in editor.winfo_children() if isinstance(w, _CommentDialog))
        dialog.empty_flags[1].set(True)
        dialog.empty_flags[2].set(True)
        dialog.ok()

    root.after(20, add)
    editor._edit_comments()
    result = editor.dumps()
    assert result.startswith("#\n")
    assert result.rstrip().endswith("#")
    root.destroy()


def test_sequence_deletion_keeps_comments_on_remaining_items():
    root = tk.Tk()
    root.withdraw()
    editor = JsonYamlEditor(root, document_format="yaml")
    editor.loads("items:\n- one # first\n- two # second\n- three # third\n")
    editor._delete_value(("items", 0))
    result = editor.dumps()
    assert "# first" not in result
    assert "two  # second" in result
    assert "three  # third" in result
    assert json.loads(editor.dumps("json")) == {"items": ["two", "three"]}
    root.destroy()
