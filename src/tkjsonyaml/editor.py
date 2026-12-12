"""Tree-based Tkinter editor for JSON and YAML documents."""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Mapping
from typing import Any
from tkinter import StringVar, ttk

from jsonschema.exceptions import SchemaError
from tkinterex import ComboboxEx
from treeviewex import TreeviewEx

from tkjsonyaml.codec import dump_document, load_document, normalize_format
from tkjsonyaml.schema import schema_enums, validate_data, validate_schema


class _EditableTreeview(TreeviewEx):
    """TreeviewEx that validates edited values before committing them."""

    def __init__(self, master, editor: JsonYamlEditor):
        self.editor = editor
        super().__init__(master, columns=("value", "type"), show="tree headings")
        self.heading("#0", text="Key")
        self.heading("#1", text="Value")
        self.heading("#2", text="Type")
        self.column("#0", width=180)
        self.column("#1", width=260)
        self.column("#2", width=90)
        self.set_readonly_column("#2")

    def start_edit(self, cell_id_pair: tuple) -> bool:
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
                row_id, widget.get()
            )
        except (TypeError, ValueError, SchemaError) as error:
            self.editor._show_error(str(error))
            self.cancel_edit()
            return

        if self._get_cell_type(cell_id_pair).name != "COMBOBOX":
            widget.delete(0, "end")
            widget.insert(0, display)
        super().update_cell(cell_id_pair, widget)
        self.editor._accept_edit(row_id, parsed)
        self.editor._show_error("")


class JsonYamlEditor(ttk.Frame):
    """A TreeviewEx-based widget for viewing and editing JSON or YAML.

    ``json_options`` are passed to :func:`json.dumps`. ``yaml_options`` are
    applied to a round-trip ``ruamel.yaml.YAML`` instance; the ``indent``
    option accepts either an integer or the keyword mapping accepted by
    ``YAML.indent``.
    """

    def __init__(
        self,
        master=None,
        *,
        data: Any = None,
        document_format: str = "json",
        schema: Mapping[str, Any] | None = None,
        json_options: dict[str, Any] | None = None,
        yaml_options: dict[str, Any] | None = None,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self._data: Any = data
        self._format = normalize_format(document_format)
        self._schema: Mapping[str, Any] | None = None
        self.json_options = dict(json_options or {})
        self.yaml_options = dict(yaml_options or {})
        self._paths: dict[str, tuple[str | int, ...]] = {}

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
        self._status = StringVar(self)
        ttk.Label(toolbar, textvariable=self._status).pack(
            side="left", fill="x", expand=True
        )

        self.tree = _EditableTreeview(self, self)
        self.tree.pack(fill="both", expand=True)
        if schema is not None:
            self.set_schema(schema)
        if data is not None:
            self._rebuild_tree()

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
        self._schema = schema
        self._rebuild_tree()

    def load(self, data: Any, document_format: str | None = None) -> None:
        """Display an already parsed JSON- or YAML-compatible value."""
        if document_format is not None:
            self.document_format = document_format
        self._data = data
        self._rebuild_tree()

    def loads(self, text: str, document_format: str | None = None) -> None:
        """Parse and display JSON or YAML text."""
        selected_format = normalize_format(
            document_format or self._format
        )
        self._data = load_document(text, selected_format)
        self.document_format = selected_format
        self._rebuild_tree()

    def dumps(self, document_format: str | None = None) -> str:
        """Serialize the current document in the selected format."""
        selected_format = normalize_format(
            document_format or self._format
        )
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
        children = self.tree.get_children("")
        if children:
            self.tree.delete(*children)
        self._paths.clear()
        self._insert_value("", "(root)", self._data, ())
        if self._schema is not None:
            errors = validate_data(self._schema, self._data)
            if errors:
                self._show_error(f"Document does not satisfy schema: {errors[0].message}")
                return
        self._show_error("")

    def _insert_value(
        self,
        parent: str,
        label: str,
        value: Any,
        path: tuple[str | int, ...],
    ) -> None:
        enum_values = self._enum_values(path)
        item = self.tree.insert(
            parent,
            "end",
            text=label,
            values=(self._display_value(value, enum_values), _type_name(value)),
            open=True,
        )
        self._paths[item] = path
        if isinstance(value, Mapping):
            self.tree.set_readonly_cell((item, "#1"))
            for key, child in value.items():
                self._insert_value(item, str(key), child, path + (key,))
        elif isinstance(value, (list, tuple)):
            self.tree.set_readonly_cell((item, "#1"))
            for index, child in enumerate(value):
                self._insert_value(item, str(index), child, path + (index,))
        elif enum_values:
            options = [_enum_label(option) for option in enum_values]
            self.tree.set_combobox_cell((item, "#1"), values=options)

    def _enum_values(self, path: tuple[str | int, ...]) -> list[Any]:
        if self._schema is None:
            return []
        return [
            value
            for value in schema_enums(self._schema, path)
            if _is_scalar(value)
        ]

    def _display_value(self, value: Any, enum_values: list[Any]) -> str:
        if enum_values:
            for option in enum_values:
                if _enum_equal(option, value):
                    return _enum_label(option)
        return _scalar_text(value)

    def _prepare_edit(self, item: str, text: str) -> tuple[Any, str]:
        path = self._paths[item]
        current = _get_at_path(self._data, path)
        enum_values = self._enum_values(path)
        if enum_values:
            labels = {_enum_label(value): value for value in enum_values}
            if text not in labels:
                raise ValueError("Choose one of the permitted enum values.")
            value = labels[text]
            display = _enum_label(value)
        else:
            value = _parse_scalar(text, current)
            display = _scalar_text(value)

        candidate = copy.deepcopy(self._data)
        candidate = _set_at_path(candidate, path, value)
        if self._schema is not None:
            related_errors = [
                error
                for error in validate_data(self._schema, candidate)
                if _paths_related(path, tuple(error.absolute_path))
            ]
            if related_errors:
                raise ValueError(related_errors[0].message)
        return value, display

    def _accept_edit(self, item: str, value: Any) -> None:
        self._data = _set_at_path(self._data, self._paths[item], value)

    def _show_error(self, message: str) -> None:
        self._status.set(message)


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, Mapping):
        return "object"
    if isinstance(value, (list, tuple)):
        return "array"
    return "string"


def _scalar_text(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def _enum_label(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _enum_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right


def _parse_scalar(text: str, current: Any) -> Any:
    if isinstance(current, str):
        return text
    if isinstance(current, bool):
        if text not in {"true", "false"}:
            raise ValueError("Enter 'true' or 'false'.")
        return text == "true"
    if current is None:
        if text != "null":
            raise ValueError("Enter 'null'.")
        return None
    if isinstance(current, int):
        try:
            return int(text)
        except ValueError as error:
            raise ValueError("Enter an integer.") from error
    if isinstance(current, float):
        try:
            value = float(text)
        except ValueError as error:
            raise ValueError("Enter a number.") from error
        if not math.isfinite(value):
            raise ValueError("Enter a finite number.")
        return value
    raise ValueError(f"Values of type {_type_name(current)} cannot be edited.")


def _get_at_path(data: Any, path: tuple[str | int, ...]) -> Any:
    value = data
    for part in path:
        value = value[part]
    return value


def _set_at_path(
    data: Any, path: tuple[str | int, ...], value: Any
) -> Any:
    if not path:
        return value
    parent = _get_at_path(data, path[:-1])
    parent[path[-1]] = value
    return data


def _paths_related(
    edited_path: tuple[str | int, ...],
    validation_path: tuple[str | int, ...],
) -> bool:
    shared = min(len(edited_path), len(validation_path))
    return edited_path[:shared] == validation_path[:shared]
