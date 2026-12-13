"""Comments stored separately from YAML values, indexed by paths into the data.

Paths consist of mapping keys and sequence indices.  Comment strings omit the
YAML ``#`` marker.  Unsupported ambiguous YAML constructs raise ValueError
rather than silently attaching a comment to the wrong value.
"""

from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any

from jsonyamlcore.codec import dump_document
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, merge_attrib
from ruamel.yaml.events import (
    AliasEvent, DocumentStartEvent, MappingEndEvent, MappingStartEvent,
    ScalarEvent, SequenceEndEvent, SequenceStartEvent,
)
from ruamel.yaml.tokens import CommentToken, DocumentEndToken, DocumentStartToken


@dataclass
class _Entry:
    path: tuple
    line: int
    column: int
    end_line: int
    end_column: int
    value_line: int
    style: str | None
    scalar: bool


def _entries(text: str, data: Any) -> list[_Entry]:
    events = iter(YAML(typ="rt").parse(text))
    for event in events:
        if isinstance(event, DocumentStartEvent):
            break
    else:
        return []

    def read_node(first=None):
        first = first or next(events)
        if isinstance(first, (ScalarEvent, AliasEvent)):
            return first, first, []
        if isinstance(first, (MappingStartEvent, SequenceStartEvent)):
            end_type = MappingEndEvent if isinstance(first, MappingStartEvent) else SequenceEndEvent
            children = []
            while True:
                event = next(events)
                if isinstance(event, end_type):
                    return first, event, children
                children.append(read_node(event))
        raise ValueError(f"Unsupported YAML event: {type(first).__name__}")

    node = read_node()
    lines = text.splitlines()
    result = []

    def visit(node, value, path, start=None):
        first, end, children = node
        line, col = start or (first.start_mark.line, first.start_mark.column)
        result.append(_Entry(path, line, col, end.end_mark.line, end.end_mark.column,
                             first.start_mark.line, getattr(first, 'style', None),
                             isinstance(first, (ScalarEvent, AliasEvent))))
        if isinstance(first, MappingStartEvent):
            if not isinstance(value, dict):
                raise ValueError("Unsupported YAML mapping")
            items = iter(value.non_merged_items() if hasattr(value, 'non_merged_items')
                         else value.items())
            for key_node, child in zip(children[::2], children[1::2]):
                key_event = key_node[0]
                is_merge = (isinstance(key_event, ScalarEvent) and
                            key_event.value == '<<' and
                            (key_event.tag == 'tag:yaml.org,2002:merge' or
                             (key_event.tag is None and key_event.style is None)))
                if is_merge:
                    merge = getattr(value, 'merge', ())
                    merge_value = (list(merge) if isinstance(child[0], SequenceStartEvent)
                                   else merge[0] if merge else None)
                    visit(child, merge_value, path + ('<<',),
                          (key_event.start_mark.line, key_event.start_mark.column))
                    continue
                try:
                    key, val = next(items)
                except StopIteration as exc:
                    raise ValueError("Cannot match YAML keys to data") from exc
                visit(child, val, path + (key,),
                      (key_event.start_mark.line, key_event.start_mark.column))
        elif isinstance(first, SequenceStartEvent):
            if not isinstance(value, (list, tuple)) or len(children) != len(value):
                raise ValueError("Cannot match YAML sequence to data")
            for index, (child, val) in enumerate(zip(children, value)):
                child_event = child[0]
                line, col = child_event.start_mark.line, child_event.start_mark.column
                # The dash belongs to the sequence item, not its scalar value.
                prefix = lines[line][:col]
                if prefix.rstrip().endswith('-'):
                    col = len(prefix.rstrip()) - 1
                else:
                    previous = line - 1
                    while previous >= first.start_mark.line and (
                        not lines[previous].strip()
                        or lines[previous].lstrip().startswith('#')
                    ):
                        previous -= 1
                    if previous >= first.start_mark.line:
                        match = re.fullmatch(r'(\s*)-\s*(?:#.*)?', lines[previous])
                        if match and len(match.group(1)) < col:
                            line, col = previous, len(match.group(1))
                visit(child, val, path + (index,), (line, col))

    visit(node, data, ())
    return result


def _comment_lines(text: str):
    """Use the YAML lexer, never a search for # in ordinary scalar text."""
    lines = text.splitlines()
    found = {}

    def collect(value, token):
        if isinstance(value, CommentToken):
            pieces = [s for s in value.value.splitlines() if s.lstrip().startswith('#')]
            line = value.start_mark.line
            for piece in pieces:
                fragment = piece.lstrip()
                while line < len(lines):
                    start = value.start_mark.column if line == value.start_mark.line else 0
                    col = lines[line].find(fragment, start)
                    if col >= 0 and (line == value.start_mark.line or not lines[line][:col].strip()):
                        found[(line, col)] = fragment[1:].removeprefix(' ')
                        line += 1
                        break
                    line += 1
                else:
                    raise ValueError("Could not locate YAML comment safely")
        elif isinstance(value, (tuple, list)):
            for item in value:
                collect(item, token)
        elif isinstance(value, str) and '#' in value:
            # Block scalar header comments are represented as plain strings.
            line = token.start_mark.line
            fragment = value[value.index('#'):].rstrip('\r\n')
            col = lines[line].find(fragment, token.start_mark.column)
            if col < 0:
                raise ValueError("Could not locate block scalar comment")
            found[(line, col)] = fragment[1:].removeprefix(' ')

    for token in YAML(typ="rt").scan(text):
        if token.comment:
            collect(token.comment, token)
    return sorted((line, col, value) for (line, col), value in found.items())


def _validate_text(value, *, inline=False):
    if not isinstance(value, str):
        raise TypeError("Comments must be strings")
    if any((ord(c) < 32 and c not in '\t\n') or c in '\x7f\x85\u2028\u2029'
           for c in value) or (inline and '\n' in value):
        raise ValueError("Invalid comment character; inline comments must be single-line")


def _render(value, indent=0, *, present=False):
    if not value and not present:
        return []
    return [(' ' * indent + '#' + (' ' + line if line else '') + '\n')
            for line in value.split('\n')]


def _clear_comments(value, seen):
    if id(value) in seen:
        return
    seen.add(id(value))
    if hasattr(value, 'ca'):
        value.ca.comment = None
        value.ca.items.clear()
        value.ca.end.clear()
    if isinstance(value, str) and hasattr(value, 'comment'):
        value.comment = None
    if isinstance(value, dict):
        for k, v in value.items():
            _clear_comments(k, seen)
            _clear_comments(v, seen)
        if hasattr(value, merge_attrib):
            merge = getattr(value, merge_attrib)
            for merged in merge:
                _clear_comments(merged, seen)
            if merge.sequence is not None:
                _clear_comments(merge.sequence, seen)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _clear_comments(v, seen)


def _copy_data(data):
    # ruamel's CommentedMap deepcopy loses the memo when copying merge
    # metadata and marks inherited keys as explicit. Restore both afterwards.
    memo = {}
    copied = deepcopy(data, memo)
    seen = set()

    def restore(original, clone):
        if id(original) in seen:
            return
        seen.add(id(original))
        if isinstance(original, CommentedMap):
            clone._ok = deepcopy(original._ok, memo)
            if hasattr(original, merge_attrib):
                source_merge = getattr(original, merge_attrib)
                target_merge = getattr(clone, merge_attrib)
                target_merge.value = [deepcopy(v, memo) for v in source_merge]
                target_merge.sequence = deepcopy(source_merge.sequence, memo)
                for source, target in zip(source_merge, target_merge):
                    restore(source, target)
        if isinstance(original, dict):
            for key, value in original.items():
                copied_key = deepcopy(key, memo)
                restore(value, clone[copied_key])
        elif isinstance(original, (list, tuple)):
            for source, target in zip(original, clone):
                restore(source, target)

    restore(data, copied)
    return copied


class CommentStore:
    """Editable preceding/inline comments and document header/footer.

    Empty comment text normally means absence. ``has()`` distinguishes an
    existing bare ``#``; ``set(..., inline_present=True)`` (or
    ``before_present=True``) creates one. ``before_present`` and
    ``after_present`` do the same for the document header and footer.
    Assigning ``before`` or ``after`` resets its presence from the value.
    """

    def __init__(self):
        self._before = ''
        self._after = ''
        self.before_present = False
        self.after_present = False
        self._comments = {}
        self._explicit_end = False
        self._managed = False

    @property
    def before(self):
        return self._before

    @before.setter
    def before(self, value):
        if value != self._before or self.before_present != bool(value):
            self._managed = True
        self._before = value
        self.before_present = bool(value)

    @property
    def after(self):
        return self._after

    @after.setter
    def after(self, value):
        if value != self._after or self.after_present != bool(value):
            self._managed = True
        self._after = value
        self.after_present = bool(value)

    @classmethod
    def from_yaml(cls, text: str):
        store = cls()
        comments = _comment_lines(text)
        data = YAML(typ='rt').load(text)
        if not comments:
            return store
        store._managed = True
        entries = _entries(text, data)
        lines = text.splitlines()
        tokens = list(YAML(typ='rt').scan(text))
        markers = [token.start_mark.line for token in tokens
                   if isinstance(token, DocumentEndToken)]
        starts = [token.start_mark.line for token in tokens
                  if isinstance(token, DocumentStartToken)]
        start = starts[0] if starts else None
        store._explicit_end = bool(markers)
        if not entries:
            store.before = '\n'.join(c for _, _, c in comments)
            store.before_present = bool(comments)
            return store
        first = entries[0].line
        last_end = markers[0] if markers else len(lines)
        before, after = [], []
        grouped = {}
        for line, col, comment in comments:
            prefix = lines[line][:col]
            if prefix.strip() == '---':
                grouped.setdefault((), [[], None])[1] = comment
            elif line < first and (start is None or line < start or len(entries) == 1):
                before.append(comment)
            elif line >= last_end or prefix.strip() == '...':
                after.append(comment)
            elif prefix.strip():
                def ends_here(entry):
                    return (
                        entry.end_line == line
                        and 0 < entry.end_column <= col
                        and bool(lines[line][:entry.end_column].strip())
                    )

                candidates = [e for e in entries if
                              ends_here(e) or (e.line == line and e.column < col)]
                if not candidates:
                    raise ValueError("Cannot assign inline YAML comment to a node")
                e = max(candidates, key=lambda x: (
                    x.end_column if ends_here(x) else x.column, len(x.path)
                ))
                pair = grouped.setdefault(e.path, [[], None])
                if pair[1] is not None:
                    raise ValueError("Multiple inline comments for one YAML node")
                pair[1] = comment
            else:
                candidates = [e for e in entries[1:] if e.line > line and e.column <= col]
                if not candidates:
                    after.append(comment)
                else:
                    e = min(candidates, key=lambda x: (x.line, -x.column, -len(x.path)))
                    grouped.setdefault(e.path, [[], None])[0].append(comment)
        store.before = '\n'.join(before)
        store.before_present = bool(before)
        store.after = '\n'.join(after)
        store.after_present = bool(after)
        store._comments = {p: ('\n'.join(b) if b else None, i)
                           for p, (b, i) in grouped.items()}
        return store

    def get(self, path: tuple) -> tuple[str, str]:
        before, inline = self._comments.get(tuple(path), (None, None))
        return before or '', inline or ''

    def has(self, path: tuple) -> tuple[bool, bool]:
        """Report comment presence, including comments whose text is empty."""
        before, inline = self._comments.get(tuple(path), (None, None))
        return before is not None, inline is not None

    def set(self, path: tuple, before: str, inline: str, *,
            before_present: bool | None = None,
            inline_present: bool | None = None) -> None:
        """Set a node's comments; presence flags allow empty ``#`` comments."""
        _validate_text(before)
        _validate_text(inline, inline=True)
        path = tuple(path)
        if before_present is None:
            before_present = bool(before)
        if inline_present is None:
            inline_present = bool(inline)
        if (before and not before_present) or (inline and not inline_present):
            raise ValueError("Nonempty comment text must be present")
        self._managed = True
        if before_present or inline_present:
            self._comments[path] = (before if before_present else None,
                                    inline if inline_present else None)
        else:
            self._comments.pop(path, None)

    def delete(self, path: tuple, *, sequence: bool = False) -> None:
        path = tuple(path)
        if sequence and (not path or not isinstance(path[-1], int) or isinstance(path[-1], bool) or path[-1] < 0):
            raise ValueError("Sequence deletion requires a nonnegative integer index")
        updated = {}
        for key, value in self._comments.items():
            if key[:len(path)] == path:
                continue
            if sequence and key[:len(path)-1] == path[:-1] and len(key) >= len(path):
                index = key[len(path)-1]
                if isinstance(index, int) and not isinstance(index, bool) and index > path[-1]:
                    key = key[:len(path)-1] + (index - 1,) + key[len(path):]
            updated[key] = value
        self._comments = updated

    def dump(self, data, yaml_options: dict | None = None) -> str:
        """Dump via the core unchanged when this store contains no comments."""
        _validate_text(self.before)
        _validate_text(self.after)
        if (self.before and not self.before_present) or (self.after and not self.after_present):
            raise ValueError("Nonempty document comment text must be present")
        if not self._managed and not (
            self.before_present or self.after_present or self._comments
        ):
            return dump_document(data, 'yaml', yaml_options=yaml_options)
        copied = _copy_data(data)
        _clear_comments(copied, set())
        if not (self.before_present or self.after_present or self._comments):
            return dump_document(copied, 'yaml', yaml_options=yaml_options)
        # A comment on a child cannot safely be inserted into a flow collection.
        for path in self._comments:
            current = copied
            for part in path:
                if hasattr(current, 'fa'):
                    current.fa.set_block_style()
                try:
                    current = current[part]
                except (KeyError, IndexError, TypeError) as exc:
                    if part == '<<' and getattr(current, 'merge', None):
                        break
                    raise ValueError(f"Comment path does not exist: {path!r}") from exc
        options = dict(yaml_options or {})
        if self._explicit_end and 'explicit_end' not in options:
            options['explicit_end'] = True
        output = dump_document(copied, 'yaml', yaml_options=options)
        entries = {e.path: e for e in _entries(output, copied)}
        root = entries.get(())
        needs_start = root is not None and any(
            (before is not None and path and entries.get(path) is not None
             and entries[path].line == root.line)
            or (not path and inline is not None and not root.scalar
                and any(e.path and e.line == root.line for e in entries.values()))
            for path, (before, inline) in self._comments.items()
        )
        if needs_start:
            options['explicit_start'] = True
            output = dump_document(copied, 'yaml', yaml_options=options)
        # A compact "- key: value" has no line on which to place a comment
        # for the key or for the sequence item itself. Expand it first.
        while True:
            entries = {e.path: e for e in _entries(output, copied)}
            lines = output.splitlines(keepends=True)
            split = None
            for path, (before, inline) in self._comments.items():
                entry = entries.get(path)
                if entry is None:
                    raise ValueError(f"Comment path does not exist: {path!r}")
                prefix = lines[entry.line][:entry.column]
                if before is not None and prefix.rstrip().endswith('-'):
                    split = (entry.line, len(prefix.rstrip()) - 1, entry.column)
                    break
                if inline is not None and path and isinstance(path[-1], int) and not entry.scalar:
                    line = lines[entry.line]
                    match = re.match(r'^(\s*)-\s+(\S)', line)
                    if match and len(match.group(1)) == entry.column:
                        split = (entry.line, entry.column, match.start(2))
                        break
            if split is None:
                break
            line_number, dash_column, value_column = split
            line = lines[line_number]
            lines[line_number] = (
                line[:dash_column] + '-\n'
                + ' ' * value_column + line[value_column:]
            )
            output = ''.join(lines)
        entries = {e.path: e for e in _entries(output, copied)}
        lines = output.splitlines(keepends=True)
        insertions = {}
        inline_lines = set()
        for path, (before, inline) in self._comments.items():
            if path not in entries:
                raise ValueError(f"Comment path does not exist: {path!r}")
            entry = entries[path]
            if before is not None:
                if lines[entry.line][:entry.column].strip():
                    raise ValueError(f"Cannot place preceding comment safely at {path!r}")
                insertions.setdefault(entry.line, []).extend(_render(before, entry.column, present=True))
            if inline is not None:
                line = entry.line
                if (entry.scalar and entry.value_line < entry.end_line
                        and entry.style not in ('|', '>')):
                    line = entry.end_line
                if not path and not entry.scalar:
                    markers = [token.start_mark.line for token in YAML(typ='rt').scan(output)
                               if isinstance(token, DocumentStartToken)]
                    if markers and markers[0] < entry.line:
                        line = markers[0]
                if (line in inline_lines or
                    (entry.end_line == line and lines[line][entry.end_column:].strip())):
                    raise ValueError(f"Cannot place inline comment safely at {path!r}")
                lines[line] = lines[line].rstrip('\r\n') + '  #' + (' ' + inline if inline else '') + '\n'
                inline_lines.add(line)
        result = _render(self.before, present=self.before_present)
        for index, line in enumerate(lines):
            result.extend(insertions.get(index, ()))
            result.append(line)
        result.extend(_render(self.after, present=self.after_present))
        output = ''.join(result)
        check = type(self).from_yaml(output)
        if (check.before != self.before or check.after != self.after or
                check.before_present != self.before_present or
                check.after_present != self.after_present or
                check._comments != self._comments):
            raise ValueError("Cannot preserve comment locations in this YAML layout")
        return output
