# tkjsonyaml

A Tkinter widget for viewing and editing JSON and YAML documents as a tree.
YAML is loaded and dumped in round-trip mode, preserving comments and other
formatting details supported by `ruamel.yaml`.

## Install

```bash
pip install tkjsonyaml
```

The package requires Python 3.12 or newer and Tkinter.

## Usage

```python
import tkinter as tk

from tkjsonyaml import JsonYamlEditor

root = tk.Tk()
editor = JsonYamlEditor(
    root,
    document_format="yaml",
    schema={
        "type": "object",
        "properties": {
            "color": {"type": "string", "enum": ["red", "green", "blue"]},
            "enabled": {"type": "boolean"},
        },
    },
    yaml_options={"indent": {"mapping": 2, "sequence": 4, "offset": 2}},
)
editor.pack(fill="both", expand=True)
editor.loads(
    "# preferred color\ncolor: green\nenabled: true\n",
    document_format="yaml",
)

root.mainloop()
print(editor.dumps())
```

Double-click a scalar value to edit it. JSON Schema `enum` values are shown in
a read-only combobox, and edits that violate the schema are rejected. Object
keys, array indices, and container values are not directly editable; their
scalar descendants are.

`load(data, document_format=None)` displays an already parsed document, while
`loads(text, document_format=None)` parses text. `dumps(document_format=None)`
returns the current document as text. The format can be `"json"`, `"yaml"`, or
`"yml"` and can also be changed using the format selector in the widget.

JSON formatting options are passed to `json.dumps` through `json_options`;
YAML options are applied to a round-trip `ruamel.yaml.YAML` instance through
`yaml_options`. For example, `json_options={"indent": 4}` changes JSON
indentation. YAML's `indent` option accepts an integer or the mapping accepted
by `YAML.indent`.

## Development

Install the development dependencies and run the tests:

```bash
uv sync --group dev
uv run pytest -q
```

Build the package with `uv build`.
