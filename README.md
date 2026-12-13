# tkjsonyaml

A Tkinter widget for viewing and editing JSON and YAML documents as a tree.
YAML is loaded and dumped in round-trip mode, preserving comments and other
formatting details supported by `ruamel.yaml`.

## Screenshots

**Data tab** – the document as an editable tree. Double-click a scalar value
to edit it; `enum` values use a read-only combobox.

![Data tab](https://raw.githubusercontent.com/fangface-hub/tkjsonyaml/main/docs/images/data-tab.png)

**Schema tab** – the JSON Schema used for validation, also editable as a tree.

![Schema tab](https://raw.githubusercontent.com/fangface-hub/tkjsonyaml/main/docs/images/schema-tab.png)

**Error details** – the current error in a scrollable window.

![Error details](https://raw.githubusercontent.com/fangface-hub/tkjsonyaml/main/docs/images/error-details.png)

The toolbar provides the format selector (JSON/YAML), schema controls, an
error-status button, and the
**Add child key**, **Add selected list item**, **Delete selected** and
**Edit comments** buttons.

## Install

```bash
pip install tkjsonyaml
```

The package requires Python 3.12 or newer and Tkinter.
JSON/YAML parsing, serialization, and schema helpers are provided by
[`jsonyamlcore`](https://github.com/fangface-hub/jsonyamlcore), installed
automatically as a dependency. Existing `tkjsonyaml.codec` and
`tkjsonyaml.schema` imports remain available as compatibility exports.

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

The **Data** and **Schema** tabs show the document and its JSON Schema as
trees. Double-click a scalar value to edit it. To add a key, select an
object and click **Add child key**; to append an item, select a list and click
**Add selected list item**. The new element is added inside the selected
container, not beside it, and the wrong container type is rejected. The dialog title identifies the selected
container. Choose **Empty object** or **Empty array** to create a container
without entering JSON, then select it to add its contents. Choose **JSON value**
to enter a value such as `"text"` or `42`. For objects, enter a property name
as well. The same choices are available without a schema.
When adding an entry under a Schema `properties` object, enter the property
name and select its type instead. The type field also accepts a complete JSON
Schema value for more advanced definitions.
Select an element and click **Delete selected** to remove that element itself.
The root cannot be deleted. Object keys and array indices cannot be edited
directly.

On the Data tab, select a node and click **Edit comments** to edit the comment
before it, its inline comment, and the document header and footer. Enter text
without the `#` marker; clear a field to remove that comment. With no selection,
the root node is used. Check **Empty #** to add or retain a comment containing
only `#`. Comments can also be added to JSON data and remain in
the editor when switching formats, but are included only in YAML output.
For the root node, use the document header for preceding comments.
Loading another document replaces the current document and its comments.
YAML output may expand flow collections or add a `---` marker to keep comment
positions distinct. Some ambiguous layouts cannot be represented safely; in
that case the editor reports an error instead of changing the comments. For
example, a child reached only through a YAML alias has no separate YAML line
on which to put its own comment.

When adding data, defined object properties are suggested, and the initial
value is derived from the corresponding schema (including local `$ref`,
`default`, `const`, `enum`, types, and required properties). An unambiguous
object or array type selects an empty container automatically, or a schema
suggestion when required contents or a default are available. For ambiguous
types, choose the value type explicitly. This is only a starting point:
validation still applies, so constraints such as required properties or
minimum array length can reject an empty container.
JSON Schema `enum` values are shown in a read-only combobox. Changes that
introduce document validation errors or make the schema itself invalid are
rejected. The toolbar shows **Error details** when an error is present; click
it to open a resizable, scrollable window containing the full message. The
window updates if the error changes or clears. **No errors** is disabled when
there is no current error.
Existing document validation errors are reported in the toolbar;
structural edits can still be made if they do not introduce new errors.
Editing the Schema tab changes the schema used to validate the document;
`schema` and `set_schema()` expose that schema to application code.

### Schema tab options

- **Show schema** checkbox / `show_schema` (default `True`): shows or hides
  the Schema tab. The schema is still used for validation while hidden.
- **Schema read-only** checkbox / `schema_readonly` (default `False`): when
  enabled, the Schema tab cannot be edited, and adding or deleting schema
  elements is rejected. The Data tab stays editable.

Both can be set in the constructor and changed later through the properties:

```python
editor = JsonYamlEditor(root, schema=schema, show_schema=True, schema_readonly=True)
editor.show_schema = False      # hide the Schema tab
editor.schema_readonly = False  # allow schema edits again
```

The following constructor options control the two toolbar checkboxes, not the
underlying settings. Each defaults to `True`:

- `show_schema_checkbox_visible` and `show_schema_checkbox_enabled`
- `schema_readonly_checkbox_visible` and `schema_readonly_checkbox_enabled`

Set a `*_visible` option to `False` to hide that checkbox, or a `*_enabled`
option to `False` to display it disabled. Hidden and disabled controls still
apply `show_schema` and `schema_readonly`; application code can change those
properties at any time. For example, an embedded editor can show a read-only
schema without exposing either control:

```python
editor = JsonYamlEditor(
    root, schema=schema, show_schema=True, schema_readonly=True,
    show_schema_checkbox_visible=False,
    schema_readonly_checkbox_visible=False,
)
```

`load(data, document_format=None)` displays an already parsed document, while
`loads(text, document_format=None)` parses text. `dumps(document_format=None)`
returns the current document as text. The format can be `"json"`, `"yaml"`, or
`"yml"` and can also be changed using the format selector in the widget.

JSON formatting options are passed to `json.dumps` through `json_options`;
YAML options are applied to a round-trip `ruamel.yaml.YAML` instance through
`yaml_options`. For example, `json_options={"indent": 4}` changes JSON
indentation. YAML's `indent` option accepts an integer or the mapping accepted
by `YAML.indent`.

## License and dependencies

tkjsonyaml is released under the [MIT License](LICENSE).

Runtime dependencies and their licenses:

| Package | Version | License |
| --- | --- | --- |
| [jsonyamlcore](https://github.com/fangface-hub/jsonyamlcore) | >=0.1.1 | MIT |
| [ruamel.yaml](https://pypi.org/project/ruamel-yaml/) | >=0.19.1 | MIT |
| [tkinterex](https://github.com/fangface-hub/tkinterex) | >=1.2.1 | MIT |
| [treeviewex](https://github.com/fangface-hub/treeviewex) | >=1.2.2 | MIT |

Development-only dependency: [pytest](https://github.com/pytest-dev/pytest)
(MIT). Transitive dependencies (including `jsonschema`, `attrs`, `referencing`,
`rpds-py`) keep their own licenses; list the full installed set with
`pip show <package>` or `uv pip list`.

## Development

Install the development dependencies and run the tests:

```bash
uv sync --group dev
uv run pytest -q
```

Build the package with `uv build`.
