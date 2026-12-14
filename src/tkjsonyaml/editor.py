"""Tree-based Tkinter editor for JSON and YAML documents."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import Any
from tkinter import BooleanVar, Label, StringVar, Text, Toplevel, simpledialog, ttk

from tkinterex import ComboboxEx
from treeviewex import TreeviewEx

from jsonyamlcore import (
    dump_document,
    load_document,
    normalize_format,
    schema_default,
    schema_enums,
    schema_properties,
    validate_data,
    validate_schema,
)
from jsonyamlcore.schema import schemas_at_path
from jsonyamlcore.values import (
    enum_equal as _enum_equal,
    enum_label as _enum_label,
    get_at_path as _get_at_path,
    is_scalar as _is_scalar,
    is_schema_properties_path as _is_schema_properties_path,
    parse_scalar as _parse_scalar,
    scalar_text as _scalar_text,
    set_at_path as _set_at_path,
    type_name as _type_name,
)

from .comments import CommentStore


def _comments_from_data(data: Any) -> CommentStore:
    seen: set[int] = set()

    def has_comments(value: Any) -> bool:
        if id(value) in seen:
            return False
        seen.add(id(value))
        if hasattr(value, "ca"):
            return True
        if isinstance(value, Mapping):
            return any(has_comments(child) for child in value.values())
        if isinstance(value, (list, tuple)):
            return any(has_comments(child) for child in value)
        return False

    if has_comments(data):
        return CommentStore.from_yaml(dump_document(data, "yaml"))
    return CommentStore()


class _EditableTreeview(TreeviewEx):
    """TreeviewEx that validates edited values before committing them."""

    def __init__(self, master, editor: JsonYamlEditor, *, schema_mode: bool = False):
        self.editor = editor
        self.schema_mode = schema_mode
        super().__init__(master, columns=("value", "type"), show="tree headings")
        self.heading("#0", text="Key")
        self.heading("#1", text="Value")
        self.heading("#2", text="Type")
        self.column("#0", width=180)
        self.column("#1", width=260)
        self.column("#2", width=90)
        self.set_readonly_column("#2")
        self._tip: Toplevel | None = None
        self._tip_row = ""
        self._tip_job: str | None = None
        if not schema_mode:
            self.bind("<Motion>", self._on_motion, add="+")
            self.bind("<Leave>", self._hide_tip, add="+")
            self.bind("<ButtonPress>", self._hide_tip, add="+")

    def _on_motion(self, event) -> None:
        row = self.identify_row(event.y)
        if row == self._tip_row and self._tip is not None:
            return
        self._hide_tip()
        self._tip_row = row
        if row:
            self._tip_job = self.after(
                500, self._show_tip, row, event.x_root + 12, event.y_root + 16
            )

    def _show_tip(self, row: str, x: int, y: int) -> None:
        self._tip_job = None
        text = self.editor._schema_tooltip(self.editor._paths.get(row))
        if not text:
            return
        self._tip = Toplevel(self)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        Label(
            self._tip, text=text, justify="left", background="#ffffe0",
            relief="solid", borderwidth=1, wraplength=400, padx=4, pady=2,
        ).pack()

    def _hide_tip(self, _event=None) -> None:
        if self._tip_job is not None:
            self.after_cancel(self._tip_job)
            self._tip_job = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
        self._tip_row = ""

    def start_edit(self, cell_id_pair: tuple) -> bool:
        if self.schema_mode and self.editor.schema_readonly:
            return False
        started = super().start_edit(cell_id_pair)
        if started and self._get_cell_type(cell_id_pair).name == "COMBOBOX":
            self.combobox.configure(state="readonly")
        return started

    def update_cell(self, cell_id_pair: tuple, widget) -> None:
        if not self.is_valid_cell(cell_id_pair):
            raise ValueError(f"Invalid cell specified: {cell_id_pair}")
        row_id, column_id = cell_id_pair
        if column_id != "#1":
            self.cancel_edit()
            return

        try:
            parsed, display = self.editor._prepare_edit(
                row_id, widget.get(), schema_mode=self.schema_mode
            )
        except Exception as error:
            self.editor._show_error(str(error))
            self.cancel_edit()
            return

        if self._get_cell_type(cell_id_pair).name != "COMBOBOX":
            widget.delete(0, "end")
            widget.insert(0, display)
        super().update_cell(cell_id_pair, widget)
        self.editor._accept_edit(row_id, parsed, schema_mode=self.schema_mode)
        if self.schema_mode:
            self.editor._rebuild_tree()
        else:
            self.set(row_id, "#2", _type_name(parsed))
            self.editor._update_validation_status()


class JsonYamlEditor(ttk.Frame):
    """A TreeviewEx-based widget for viewing and editing JSON or YAML.

    ``json_options`` are passed to :func:`json.dumps`. ``yaml_options`` are
    applied to a round-trip ``ruamel.yaml.YAML`` instance; the ``indent``
    option accepts either an integer or the keyword mapping accepted by
    ``YAML.indent``.

    The ``*_checkbox_visible`` and ``*_checkbox_enabled`` options control
    each schema toolbar checkbox independently of its associated setting.
    """

    def __init__(
        self,
        master=None,
        *,
        data: Any = None,
        document_format: str = "json",
        schema: Mapping[str, Any] | None = None,
        show_schema: bool = True,
        schema_readonly: bool = False,
        show_schema_checkbox_visible: bool = True,
        show_schema_checkbox_enabled: bool = True,
        schema_readonly_checkbox_visible: bool = True,
        schema_readonly_checkbox_enabled: bool = True,
        json_options: dict[str, Any] | None = None,
        yaml_options: dict[str, Any] | None = None,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self._data: Any = copy.deepcopy(data)
        self._comments = _comments_from_data(self._data)
        self._format = normalize_format(document_format)
        self._schema: Mapping[str, Any] | None = None
        self._show_schema = BooleanVar(self, value=show_schema)
        self._schema_readonly = BooleanVar(self, value=schema_readonly)
        self.json_options = dict(json_options or {})
        self.yaml_options = dict(yaml_options or {})
        self._paths: dict[str, tuple[str | int, ...]] = {}
        self._schema_paths: dict[str, tuple[str | int, ...]] = {}

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="Format:").pack(side="left")
        self.format_selector = ComboboxEx(
            toolbar, values=("json", "yaml"), state="readonly", width=8
        )
        self.format_selector.value = self._format
        self.format_selector.pack(side="left", padx=(4, 8))
        self.format_selector.bind(
            "<<ComboboxSelected>>", self._on_format_selected
        )
        ttk.Button(
            toolbar, text="Add child key", command=self._add_child_key
        ).pack(side="left")
        ttk.Button(
            toolbar, text="Add selected list item", command=self._add_list_item
        ).pack(side="left")
        ttk.Button(
            toolbar, text="Delete selected", command=self._delete_selected
        ).pack(side="left")
        ttk.Button(
            toolbar, text="Edit comments", command=self._edit_comments
        ).pack(side="left")
        self._show_schema_checkbox = ttk.Checkbutton(
            toolbar, text="Show schema", variable=self._show_schema,
            command=self._apply_schema_visibility,
            state="normal" if show_schema_checkbox_enabled else "disabled",
        )
        if show_schema_checkbox_visible:
            self._show_schema_checkbox.pack(side="left", padx=(8, 0))
        self._schema_readonly_checkbox = ttk.Checkbutton(
            toolbar, text="Schema read-only", variable=self._schema_readonly,
            state="normal" if schema_readonly_checkbox_enabled else "disabled",
        )
        if schema_readonly_checkbox_visible:
            self._schema_readonly_checkbox.pack(side="left")
        self._status = StringVar(self)
        self._error_detail = ""
        self._error_dialog: Toplevel | None = None
        self._error_text: Text | None = None
        self._error_button = ttk.Button(
            toolbar, text="No errors", state="disabled", command=self._show_error_dialog
        )
        self._error_button.pack(side="left", padx=(8, 0))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        data_tab = ttk.Frame(self.notebook)
        schema_tab = ttk.Frame(self.notebook)
        self.notebook.add(data_tab, text="Data")
        self._schema_tab = schema_tab
        self.tree = _EditableTreeview(data_tab, self)
        self.tree.pack(fill="both", expand=True)
        self.schema_tree = _EditableTreeview(schema_tab, self, schema_mode=True)
        self.schema_tree.pack(fill="both", expand=True)
        self._apply_schema_visibility()
        if schema is not None:
            self.set_schema(schema)
        else:
            self._rebuild_tree()

    @property
    def show_schema(self) -> bool:
        """Whether the Schema tab is visible."""
        return self._show_schema.get()

    @show_schema.setter
    def show_schema(self, value: bool) -> None:
        self._show_schema.set(bool(value))
        self._apply_schema_visibility()

    @property
    def schema_readonly(self) -> bool:
        """Whether the Schema tab rejects edits."""
        return self._schema_readonly.get()

    @schema_readonly.setter
    def schema_readonly(self, value: bool) -> None:
        self._schema_readonly.set(bool(value))

    def _apply_schema_visibility(self) -> None:
        tabs = self.notebook.tabs()
        if self.show_schema:
            if str(self._schema_tab) not in tabs:
                self.notebook.add(self._schema_tab, text="Schema")
        elif str(self._schema_tab) in tabs:
            self.notebook.forget(self._schema_tab)

    @property
    def data(self) -> Any:
        """The currently edited document."""
        return self._data

    @property
    def document_format(self) -> str:
        """The output format currently selected by the widget."""
        return self._format

    @document_format.setter
    def document_format(self, value: str) -> None:
        self._format = normalize_format(value)
        self.format_selector.value = self._format

    @property
    def schema(self) -> Mapping[str, Any] | None:
        """The optional JSON Schema used to validate edits."""
        return self._schema

    def set_schema(self, schema: Mapping[str, Any] | None) -> None:
        """Set or clear the JSON Schema used to validate edited values."""
        if schema is not None:
            validate_schema(schema)
        self._schema = copy.deepcopy(schema)
        self._rebuild_tree()

    def load(self, data: Any, document_format: str | None = None) -> None:
        """Display an already parsed JSON- or YAML-compatible value."""
        new_data = copy.deepcopy(data)
        comments = _comments_from_data(new_data)
        if document_format is not None:
            self.document_format = document_format
        self._data = new_data
        self._comments = comments
        self._rebuild_tree()

    def loads(self, text: str, document_format: str | None = None) -> None:
        """Parse and display JSON or YAML text."""
        selected_format = normalize_format(
            document_format or self._format
        )
        data = load_document(text, selected_format)
        comments = (
            CommentStore.from_yaml(text) if selected_format == "yaml" else CommentStore()
        )
        self._data = data
        self._comments = comments
        self.document_format = selected_format
        self._rebuild_tree()

    def dumps(self, document_format: str | None = None) -> str:
        """Serialize the current document in the selected format."""
        selected_format = normalize_format(
            document_format or self._format
        )
        if selected_format == "yaml":
            return self._comments.dump(self._data, self.yaml_options)
        return dump_document(
            self._data,
            selected_format,
            json_options=self.json_options,
            yaml_options=self.yaml_options,
        )

    def _on_format_selected(self, _event) -> None:
        self._format = normalize_format(self.format_selector.value)

    def _rebuild_tree(self) -> None:
        if not hasattr(self, "tree"):
            return
        selected = {
            id(tree): paths.get(tree.selection()[0]) if tree.selection() else None
            for tree, paths in (
                (self.tree, self._paths), (self.schema_tree, self._schema_paths)
            )
        }
        for tree, paths, value, schema_mode in (
            (self.tree, self._paths, self._data, False),
            (
                self.schema_tree, self._schema_paths,
                self._schema if self._schema is not None else {}, True,
            ),
        ):
            children = tree.get_children("")
            if children:
                tree.delete(*children)
            paths.clear()
            self._insert_value(tree, paths, "", "(root)", value, (), schema_mode)
            target = selected[id(tree)]
            for item, item_path in paths.items():
                if item_path == target:
                    tree.selection_set(item)
                    tree.see(item)
                    break
        self._update_validation_status()

    def _update_validation_status(self) -> None:
        if self._schema is not None:
            errors = validate_data(self._schema, self._data)
            if errors:
                self._show_error(f"Document does not satisfy schema: {errors[0].message}")
                return
        self._show_error("")

    def _insert_value(
        self,
        tree: _EditableTreeview,
        paths: dict[str, tuple[str | int, ...]],
        parent: str,
        label: str,
        value: Any,
        path: tuple[str | int, ...],
        schema_mode: bool,
    ) -> None:
        enum_values = [] if schema_mode else self._enum_values(path)
        item = tree.insert(
            parent,
            "end",
            text=label,
            values=(self._display_value(value, enum_values), _type_name(value)),
            open=True,
        )
        paths[item] = path
        if isinstance(value, Mapping):
            tree.set_readonly_cell((item, "#1"))
            for key, child in value.items():
                self._insert_value(
                    tree, paths, item, str(key), child, path + (key,), schema_mode
                )
        elif isinstance(value, (list, tuple)):
            tree.set_readonly_cell((item, "#1"))
            for index, child in enumerate(value):
                self._insert_value(
                    tree, paths, item, str(index), child, path + (index,), schema_mode
                )
        elif enum_values:
            options = [_enum_label(option) for option in enum_values]
            tree.set_combobox_cell((item, "#1"), values=options)
        elif isinstance(value, bool):
            tree.set_combobox_cell((item, "#1"), values=["true", "false"])

    def _schema_tooltip(self, path: tuple[str | int, ...] | None) -> str:
        """Build tooltip text from schema title/description/etc. at ``path``."""
        if self._schema is None or path is None:
            return ""
        lines: list[str] = []
        for fragment in schemas_at_path(self._schema, path):
            for key in ("title", "description"):
                value = fragment.get(key)
                if isinstance(value, str) and value not in lines:
                    lines.append(value)
            kind = fragment.get("type")
            if kind is not None:
                text = "type: " + (
                    ", ".join(map(str, kind)) if isinstance(kind, list) else str(kind)
                )
                if text not in lines:
                    lines.append(text)
            if isinstance(fragment.get("enum"), list):
                text = "enum: " + ", ".join(_enum_label(v) for v in fragment["enum"])
                if text not in lines:
                    lines.append(text)
            if "default" in fragment:
                text = f"default: {json.dumps(fragment['default'], ensure_ascii=False)}"
                if text not in lines:
                    lines.append(text)
        return "\n".join(lines)

    def _enum_values(self, path: tuple[str | int, ...]) -> list[Any]:
        if self._schema is None:
            return []
        values = [
            value
            for value in schema_enums(self._schema, path)
            if _is_scalar(value)
        ]
        # With anyOf/oneOf, enums of other branches are not all valid here.
        if len(values) > 1 and path:
            values = self._narrow_enum_values(path, values)
        return values

    def _narrow_enum_values(
        self, path: tuple[str | int, ...], values: list[Any]
    ) -> list[Any]:
        def errors(data: Any) -> set[tuple]:
            return {
                (tuple(error.absolute_path), error.validator, error.message)
                for error in validate_data(self._schema, data)
            }

        try:
            baseline = errors(self._data)
            narrowed = []
            for value in values:
                candidate = _set_at_path(copy.deepcopy(self._data), path, value)
                if not errors(candidate) - baseline:
                    narrowed.append(value)
        except Exception:
            return values
        return narrowed or values

    def _display_value(self, value: Any, enum_values: list[Any]) -> str:
        if enum_values:
            for option in enum_values:
                if _enum_equal(option, value):
                    return _enum_label(option)
        return _scalar_text(value)

    def _prepare_edit(
        self, item: str, text: str, *, schema_mode: bool = False
    ) -> tuple[Any, str]:
        path = (self._schema_paths if schema_mode else self._paths)[item]
        source = self._schema if schema_mode else self._data
        current = _get_at_path(source, path)
        enum_values = [] if schema_mode else self._enum_values(path)
        if enum_values:
            labels = {_enum_label(value): value for value in enum_values}
            if text not in labels:
                raise ValueError("Choose one of the permitted enum values.")
            value = labels[text]
            display = _enum_label(value)
        else:
            value = _parse_scalar(text, current)
            display = _scalar_text(value)

        candidate = copy.deepcopy(source)
        candidate = _set_at_path(candidate, path, value)
        self._check_structure(source, candidate, schema_mode=schema_mode)
        return value, display

    def _accept_edit(
        self, item: str, value: Any, *, schema_mode: bool = False
    ) -> None:
        if schema_mode:
            self._schema = _set_at_path(self._schema, self._schema_paths[item], value)
        else:
            self._data = _set_at_path(self._data, self._paths[item], value)

    def _active_tree(
        self,
    ) -> tuple[_EditableTreeview, dict[str, tuple[str | int, ...]], bool]:
        schema_mode = self.notebook.select() == str(self._schema_tab)
        return (
            self.schema_tree if schema_mode else self.tree,
            self._schema_paths if schema_mode else self._paths,
            schema_mode,
        )

    def _add_child_key(self) -> None:
        self._add_selected(dict)

    def _add_list_item(self) -> None:
        self._add_selected(list)

    def _add_selected(self, expected: type | None = None) -> None:
        tree, paths, schema_mode = self._active_tree()
        if schema_mode and self.schema_readonly:
            self._show_error("Schema is read-only.")
            return
        selected = tree.selection()
        if not selected:
            self._show_error(_ADD_HINTS[expected])
            return
        path = paths[selected[0]]
        source = (
            (self._schema if self._schema is not None else {})
            if schema_mode else self._data
        )
        container = _get_at_path(source, path)
        if not isinstance(container, expected or (dict, list)):
            self._show_error(_ADD_HINTS[expected])
            return
        names = []
        if isinstance(container, dict) and not schema_mode and self._schema is not None:
            names = [
                name for name in schema_properties(self._schema, path)
                if name not in container
            ]

        def suggested(key: str) -> Any:
            if schema_mode or self._schema is None:
                return None
            child = key if isinstance(container, dict) else len(container)
            return schema_default(self._schema, (*path, child))

        def suggested_kind(key: str) -> str:
            if schema_mode or self._schema is None:
                return "JSON value"
            child = key if isinstance(container, dict) else len(container)
            child_path = (*path, child)
            candidates = schemas_at_path(self._schema, child_path)
            types: set[str] = set()
            ambiguous = False
            for depth, part in enumerate(child_path):
                for parent in schemas_at_path(self._schema, child_path[:depth]):
                    if "oneOf" not in parent and "anyOf" not in parent:
                        continue
                    properties = parent.get("properties", {})
                    direct = (
                        properties.get(part) if isinstance(part, str)
                        and isinstance(properties, Mapping)
                        else parent.get("items") if isinstance(part, int) else None
                    )
                    direct_type = direct.get("type") if isinstance(direct, Mapping) else None
                    if depth != len(child_path) - 1 or not isinstance(direct_type, str):
                        ambiguous = True
            for candidate in candidates:
                if "oneOf" in candidate or "anyOf" in candidate:
                    ambiguous = True
                kind = candidate.get("type")
                if isinstance(kind, str):
                    types.add(kind)
                elif isinstance(kind, list):
                    types.update(kind)
                elif len(candidates) > 1 and not any(
                    keyword in candidate for keyword in ("$ref", "allOf", "anyOf", "oneOf")
                ):
                    ambiguous = True
            if ambiguous or len(types) > 1:
                return ""
            if types in ({"object"}, {"array"}):
                value = suggested(key)
                if value == {} and types == {"object"}:
                    return "Empty object"
                if value == [] and types == {"array"}:
                    return "Empty array"
                if isinstance(value, (dict, list)):
                    return "Schema suggestion"
            return "JSON value"

        label = tree.item(selected[0], "text")
        dialog = _AddDialog(
            self,
            isinstance(container, dict),
            names,
            suggested,
            title=(
                f'Add list item to "{label}"' if isinstance(container, list)
                else f'Add child key to "{label}"'
            ),
            schema_property=schema_mode and _is_schema_properties_path(source, path),
            suggested_kind=(
                suggested_kind if not schema_mode and self._schema is not None else None
            ),
        )
        if dialog.result is None:
            return
        key, value = dialog.result
        try:
            self._add_value(path, key, value, schema_mode=schema_mode)
        except Exception as error:
            self._show_error(str(error))

    def _delete_selected(self) -> None:
        tree, paths, schema_mode = self._active_tree()
        if schema_mode and self.schema_readonly:
            self._show_error("Schema is read-only.")
            return
        selected = tree.selection()
        if not selected:
            self._show_error("Select an element to delete.")
            return
        try:
            self._delete_value(paths[selected[0]], schema_mode=schema_mode)
        except Exception as error:
            self._show_error(str(error))

    def _edit_comments(self) -> None:
        tree, paths, schema_mode = self._active_tree()
        if schema_mode:
            self._show_error("Comments can only be edited on the Data tab.")
            return
        selected = tree.selection()
        path = paths[selected[0]] if selected else ()
        before, inline = self._comments.get(path)

        def prepare_comments(before, inline, header, footer, empty_flags):
            comments = copy.deepcopy(self._comments)
            presence = (bool(before) or empty_flags[0], bool(inline) or empty_flags[1])
            if (before, inline) != comments.get(path) or presence != comments.has(path):
                comments.set(
                    path, before, inline,
                    before_present=presence[0], inline_present=presence[1],
                )
            header_present = bool(header) or empty_flags[2]
            footer_present = bool(footer) or empty_flags[3]
            if header != comments.before or header_present != comments.before_present:
                comments.before = header
                comments.before_present = header_present
            if footer != comments.after or footer_present != comments.after_present:
                comments.after = footer
                comments.after_present = footer_present
            comments.dump(self._data, self.yaml_options)
            return comments

        dialog = _CommentDialog(
            self, path, before, inline, self._comments.before, self._comments.after,
            (*self._comments.has(path), self._comments.before_present,
             self._comments.after_present), prepare_comments,
        )
        if dialog.result is None:
            return
        self._comments = dialog.result
        self._update_validation_status()

    def _check_structure(self, before: Any, candidate: Any, *, schema_mode: bool) -> None:
        if schema_mode:
            validate_schema(candidate)
        elif self._schema is not None:
            def signatures(data: Any) -> set[tuple]:
                return {
                    (tuple(error.absolute_path), error.validator, error.message)
                    for error in validate_data(self._schema, data)
                }
            new_errors = signatures(candidate) - signatures(before)
            if new_errors:
                raise ValueError(next(iter(new_errors))[2])

    def _add_value(
        self, path: tuple[str | int, ...], key: str | None, value: Any,
        *, schema_mode: bool = False,
    ) -> None:
        source = (
            (self._schema if self._schema is not None else {})
            if schema_mode else self._data
        )

        def add(data: Any) -> None:
            container = _get_at_path(data, path)
            if isinstance(container, dict):
                if key is None:
                    raise ValueError("Enter a property name.")
                if key in container:
                    raise ValueError("That property already exists.")
                container[key] = copy.deepcopy(value)
            elif isinstance(container, list):
                container.append(copy.deepcopy(value))
            else:
                raise ValueError("Select an object or array to add an element.")

        candidate = copy.deepcopy(source)
        add(candidate)
        self._check_structure(source, candidate, schema_mode=schema_mode)
        add(source)
        if schema_mode:
            self._schema = source
        self._rebuild_tree()

    def _delete_value(
        self, path: tuple[str | int, ...], *, schema_mode: bool = False
    ) -> None:
        if not path:
            raise ValueError("The root cannot be deleted.")
        source = self._schema if schema_mode else self._data
        candidate = copy.deepcopy(source)
        del _get_at_path(candidate, path[:-1])[path[-1]]
        self._check_structure(source, candidate, schema_mode=schema_mode)
        parent = _get_at_path(source, path[:-1])
        del parent[path[-1]]
        if not schema_mode:
            self._comments.delete(path, sequence=isinstance(parent, list))
        self._rebuild_tree()

    def _show_error(self, message: str) -> None:
        self._error_detail = message
        summary = " ".join(message.split())
        if len(summary) > 72:
            summary = f"{summary[:69].rstrip()}..."
        self._status.set(summary)
        self._error_button.configure(
            text="Error details" if message else "No errors",
            state="normal" if message else "disabled",
        )
        self._update_error_dialog()

    def _show_error_dialog(self) -> None:
        if not self._error_detail:
            return
        if self._error_dialog is None or not self._error_dialog.winfo_exists():
            dialog = Toplevel(self)
            dialog.title("Error details")
            dialog.transient(self.winfo_toplevel())
            dialog.columnconfigure(0, weight=1)
            dialog.rowconfigure(0, weight=1)
            text = Text(dialog, width=80, height=12, wrap="word")
            scrollbar = ttk.Scrollbar(dialog, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=scrollbar.set)
            text.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
            scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)
            ttk.Button(dialog, text="Close", command=dialog.destroy).grid(
                row=1, column=0, columnspan=2, pady=(0, 8)
            )
            self._error_dialog = dialog
            self._error_text = text
        self._update_error_dialog()
        self._error_dialog.deiconify()
        self._error_dialog.lift()

    def _update_error_dialog(self) -> None:
        if self._error_dialog is None or not self._error_dialog.winfo_exists():
            return
        text = self._error_text
        if text is not None:
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", self._error_detail or "No errors.")
            text.configure(state="disabled")


class _CommentDialog(simpledialog.Dialog):
    def __init__(self, parent, path, before, inline, header, footer, present, prepare):
        self.path = path
        self.initial = (before, inline, header, footer)
        self.present = present
        self.prepare = prepare
        super().__init__(parent, title="Edit YAML comments")

    def body(self, master):
        ttk.Label(master, text=f"Selected path: {self.path!r}").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Label(master, text="Enter comment text without #.").grid(
            row=1, column=0, columnspan=2, sticky="w"
        )
        self.before = self._text_field(
            master,
            "Before selected node:" if self.path else "Root uses document header:",
            2,
            self.initial[0],
        )
        if not self.path:
            self.before.configure(state="disabled")
        ttk.Label(master, text="On selected line:").grid(row=3, column=0, sticky="nw")
        self.inline = ttk.Entry(master, width=55)
        self.inline.grid(row=3, column=1, sticky="ew")
        self.inline.insert(0, self.initial[1])
        self.header = self._text_field(master, "Document header:", 4, self.initial[2])
        self.footer = self._text_field(master, "Document footer:", 5, self.initial[3])
        self.empty_flags = []
        for index, row in enumerate((2, 3, 4, 5)):
            flag = BooleanVar(master, value=self.present[index] and not self.initial[index])
            self.empty_flags.append(flag)
            checkbox = ttk.Checkbutton(master, text="Empty #", variable=flag)
            checkbox.grid(row=row, column=2, sticky="nw")
            if index == 0 and not self.path:
                checkbox.configure(state="disabled")
        self.error = StringVar(master)
        ttk.Label(master, textvariable=self.error).grid(
            row=6, column=0, columnspan=2, sticky="w"
        )
        master.columnconfigure(1, weight=1)
        return self.before if self.path else self.inline

    @staticmethod
    def _text_field(master, label, row, value):
        ttk.Label(master, text=label).grid(row=row, column=0, sticky="nw")
        widget = Text(master, width=55, height=3, wrap="word")
        widget.grid(row=row, column=1, sticky="ew")
        widget.insert("1.0", value)
        return widget

    def validate(self) -> bool:
        try:
            self.result = self.prepare(
                self.before.get("1.0", "end-1c"),
                self.inline.get(),
                self.header.get("1.0", "end-1c"),
                self.footer.get("1.0", "end-1c"),
                tuple(flag.get() for flag in self.empty_flags),
            )
        except Exception as error:
            self.error.set(str(error))
            return False
        return True


class _AddDialog(simpledialog.Dialog):
    def __init__(
        self, parent, is_object: bool, names: list[str], suggested, *, title: str,
        schema_property: bool = False, suggested_kind=None,
    ):
        self.is_object = is_object
        self.names = names
        self.suggested = suggested
        self.schema_property = schema_property
        self.suggested_kind = suggested_kind
        super().__init__(parent, title=title)

    def body(self, master):
        if self.is_object:
            ttk.Label(master, text="Property name:").grid(row=0, column=0, sticky="w")
            self.name = (
                ttk.Entry(master) if self.schema_property
                else ttk.Combobox(master, values=self.names)
            )
            self.name.grid(row=0, column=1, sticky="ew")
            if self.names:
                self.name.insert(0, self.names[0])
            if not self.schema_property:
                self.name.bind("<<ComboboxSelected>>", self._suggest)
                if self.suggested_kind is not None:
                    self.name.bind("<KeyRelease>", self._name_changed)
        if not self.schema_property:
            ttk.Label(master, text="Value type:").grid(row=1, column=0, sticky="w")
            self.kind = ttk.Combobox(
                master, values=("JSON value", "Empty object", "Empty array"),
                state="readonly",
            )
            self.kind.grid(row=1, column=1, sticky="ew")
            self.kind.bind("<<ComboboxSelected>>", self._update_value_state)
        ttk.Label(
            master, text="Type (or JSON schema):" if self.schema_property else "Value (JSON):"
        ).grid(row=2, column=0, sticky="w")
        self.value = (
            ttk.Combobox(master, values=_SCHEMA_TYPES, width=50)
            if self.schema_property else ttk.Entry(master, width=50)
        )
        self.value.grid(row=2, column=1, sticky="ew")
        self.error = StringVar(master)
        ttk.Label(master, textvariable=self.error).grid(row=3, column=0, columnspan=2, sticky="w")
        master.columnconfigure(1, weight=1)
        self._suggest()
        return self.name if self.is_object else (
            self.value if self.schema_property else self.kind
        )

    def _suggest(self, _event=None) -> None:
        key = self.name.get() if self.is_object else ""
        self._suggested_key = key
        if not self.schema_property:
            kind = self.suggested_kind(key) if self.suggested_kind else "JSON value"
            choices: tuple[str, ...] = ("JSON value", "Empty object", "Empty array")
            if kind == "Schema suggestion":
                choices += ("Schema suggestion",)
            self.kind.configure(values=choices)
            self.kind.set(kind)
            self.value.configure(state="normal")
            self.value.delete(0, "end")
            if kind in ("JSON value", "Schema suggestion"):
                self.value.insert(0, json.dumps(self.suggested(key), ensure_ascii=False))
            self._update_value_state()
            return
        self.value.delete(0, "end")
        self.value.insert(0, "string")

    def _name_changed(self, _event=None) -> None:
        if self.name.get() != self._suggested_key:
            self._suggest()

    def _update_value_state(self, _event=None) -> None:
        self.value.configure(state="normal" if self.kind.get() == "JSON value" else "disabled")

    def validate(self) -> bool:
        try:
            def reject_constant(value: str) -> None:
                raise ValueError(f"Invalid JSON value: {value}")

            value: Any
            if not self.schema_property and self.kind.get() == "Empty object":
                value = {}
            elif not self.schema_property and self.kind.get() == "Empty array":
                value = []
            elif not self.schema_property and self.kind.get() == "Schema suggestion":
                key = self.name.get() if self.is_object else ""
                value = self.suggested(key)
            elif not self.schema_property and not self.kind.get():
                raise ValueError("Select a value type.")
            else:
                text = self.value.get()
                value = (
                    {"type": text}
                    if self.schema_property and text in _SCHEMA_TYPES
                    else json.loads(text, parse_constant=reject_constant)
                )
        except ValueError as error:
            self.error.set(str(error))
            return False
        self.result = (self.name.get() if self.is_object else None, value)
        return True


_ADD_HINTS = {
    dict: "Select an object to add a child key.",
    list: "Select a list to add an item.",
    None: "Select an object or array to add an element.",
}
_SCHEMA_TYPES = ("string", "number", "integer", "object", "array", "boolean", "null")
