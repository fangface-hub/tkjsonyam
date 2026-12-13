"""Compatibility exports for JSON and YAML serialization."""

from jsonyamlcore.codec import dump_document, load_document, normalize_format

__all__ = ["dump_document", "load_document", "normalize_format"]
