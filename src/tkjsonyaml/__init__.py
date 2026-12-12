"""Tkinter widgets for editing JSON and YAML documents."""

__all__ = ["JsonYamlEditor"]


def __getattr__(name: str):
    if name == "JsonYamlEditor":
        from tkjsonyaml.editor import JsonYamlEditor

        return JsonYamlEditor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
