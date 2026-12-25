"""YAML from somebody else, opened without letting it stop the server. PyYAML's safe loader runs no code, but it
follows nesting in C (a few thousand brackets overflow the stack, which ends the process), copies what `<<` merges
over and over, and reads `1:1:1:…` as one enormous number. Here each of those is an error, or stays text."""

from collections.abc import Callable
from typing import Any

import yaml

MAX_NESTING = 100
MAX_PARTS = 500_000
MAX_MERGED = 100_000  # entries that `<<` copies, in all
MAX_NUMBER = 40  # characters; a longer number or date stays text

_MERGE = "tag:yaml.org,2002:merge"
_VALUE = "tag:yaml.org,2002:value"
_TEXT = "tag:yaml.org,2002:str"
_Safe: Any = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # the C one is ten times as fast; not in every build


class _Loader(_Safe):  # type: ignore[misc]
    merged = 0

    def resolve(self, kind: Any, value: Any, implicit: Any) -> Any:
        if kind is yaml.ScalarNode and len(value) > MAX_NUMBER:
            return _TEXT
        return super().resolve(kind, value, implicit)

    def flatten_mapping(self, node: yaml.MappingNode) -> None:
        """What PyYAML does with `<<` (earlier sources win, and the mapping's own keys over all of them), counted."""
        own, merges = [], []
        for key, value in node.value:
            if key.tag == _MERGE:
                merges.append(value)
                continue
            if key.tag == _VALUE:
                key.tag = _TEXT
            own.append((key, value))
        node.value = own  # before following them: a mapping can merge itself
        copied: list[Any] = []
        for merge in merges:
            sources = merge.value if isinstance(merge, yaml.SequenceNode) else [merge]
            for source in reversed(sources):
                if not isinstance(source, yaml.MappingNode):
                    raise yaml.YAMLError("only a mapping can be merged")
                self.flatten_mapping(source)
                self.merged += len(source.value) + 1
                if self.merged > MAX_MERGED:
                    raise yaml.YAMLError("it merges too much")
                copied.extend(source.value)
        if copied:
            node.value = copied + own


def load(content: bytes, *, still: Callable[[], None] = lambda: None) -> Any:
    """`yaml.YAMLError`, `ValueError` or `RecursionError` when it can't be read. `still` is asked now and then, and
    raises when there's no time left."""
    depth = 0
    for count, part in enumerate(yaml.parse(content, Loader=_Safe)):  # one after the other: this can't overflow
        if isinstance(part, yaml.CollectionStartEvent):
            depth += 1
        elif isinstance(part, yaml.CollectionEndEvent):
            depth -= 1
        if count % 1000 == 0:
            still()
        if depth > MAX_NESTING or count > MAX_PARTS:
            raise yaml.YAMLError("it's too deep or too long")
        if getattr(part, "tag", None):  # `!!int`, `!!set`: no description needs them
            raise yaml.YAMLError("it names its own types")
    return yaml.load(content, Loader=_Loader)  # noqa: S506 - a safe loader, see above
