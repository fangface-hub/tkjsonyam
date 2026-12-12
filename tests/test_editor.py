import os
import pytest

tk = pytest.importorskip("tkinter")
from tkjsonyaml import JsonYamlEditor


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
