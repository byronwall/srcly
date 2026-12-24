"""The tree models' fields as plain data, for ``tree_json``. Kept apart from it so that only the process that starts a scan imports pydantic."""

from typing import Any, get_args

from pydantic_core import PydanticUndefined, to_json

from app.models import OPTIONAL_METRIC_FIELDS, Metrics, Node, Witness
from app.services.tree_json import Layout

assert tuple(Witness.model_fields) == ("path", "name", "start_line", "end_line")  # ``tree_json._WITNESS``


def _fields(model) -> tuple[tuple[str, str, str | None, str], ...]:
    out = []
    for name, info in model.model_fields.items():
        default: Any = info.default_factory() if info.default_factory is not None else info.default
        key = to_json(info.serialization_alias or info.alias or name).decode() + ":"
        types = set(get_args(info.annotation) or (info.annotation,)) - {type(None)}
        kind = {frozenset({int}): "int", frozenset({float}): "float", frozenset({str}): "str"}.get(frozenset(types), "other")
        out.append((name, key, None if default is PydanticUndefined else to_json(default).decode(), kind))
    return tuple(out)


def from_models() -> Layout:
    return Layout(_fields(Metrics), _fields(Node), OPTIONAL_METRIC_FIELDS)
