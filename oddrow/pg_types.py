"""PostgreSQL types beyond numbers, text and dates: values to try, and comparison by value."""
from __future__ import annotations

from decimal import Decimal
import json
from random import Random
import re

from .generate import Pool, Typed
from .tokens import tokens

_RANGES = ["[1,5)", "[5,10)", "[3,7)", "empty", "(,3)", "[10,)", "[5,6)"]
_SPANS = ["[2024-01-01,2024-02-01)", "[2024-02-01,2024-03-01)", "[2024-01-15,2024-02-15)", "empty", "(,2024-01-15)"]
_TIMES = ["2024-01-31 12:00:00", "2024-02-29 00:00:00", "2025-01-01 23:59:59"]
# Type name: (values to try, pattern for a numbered value or None)
_SAMPLES: dict[str, tuple[list[str], str | None]] = {
    "uuid": ([f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3)], "00000000-0000-4000-8000-%012d"),
    "interval": (["1 day", "24:00:00", "1 mon", "30 days", "02:00:00", "0", "-1 days", "1 day 12:00:00"], "%d hours"),
    "jsonb": ([], '{"k": %d}'),
    "json": ([], '{"k": %d}'),
    "time without time zone": (["00:00:00", "09:30:00", "12:00:00", "23:59:59"], None),
    "bytea": (["\\x", "\\x00", "\\x6162", "\\xff"], None),
    "bit": ([], None),
    "bit varying": (["", "0", "1", "101", "0101"], None),
    "int4range": (_RANGES, None),
    "int8range": (_RANGES, None),
    "numrange": (_RANGES + ["[1.5,2.5]", "[1.0,5.0)"], None),
    "daterange": (_SPANS, None),
    "tsrange": (_SPANS, None),
    "point": (["(0,0)", "(1,2)", "(1.5,-2)", "(1,1)"], "(%d,0)"),
    "box": (["(1,1),(0,0)", "(3,3),(2,2)", "(2,1),(0,0)", "(1,1),(1,1)"], None),
    "oid": (["1", "2", "3", "0"], "%d"),
    "inet": (["10.0.0.1", "10.0.0.2", "10.0.0.0/24", "192.168.1.1", "::1"], "10.0.1.%d"),
}
# These have their own column kinds, so here they matter only inside arrays.
_ELEMENTS: dict[str, tuple[list[str], str | None]] = {
    **dict.fromkeys(("smallint", "integer", "bigint"), (["1", "2", "3", "0", "-1"], "%d")),
    "numeric": (["1", "1.0", "2", "0.5"], "%d"),
    **dict.fromkeys(("real", "double precision"), (["1", "2", "0.5"], "%d")),
    **dict.fromkeys(("text", "character varying"), (["a", "b", "A", "", "c"], "k%d")),
    "character": (["a", "b", "c"], None),
    "boolean": (["t", "f"], None),
    "date": (["2024-01-31", "2024-02-29", "2025-01-01"], None),
    "timestamp without time zone": (_TIMES, None),
    "timestamp with time zone": ([t + "+00" for t in _TIMES], None),
}


def _plain_name(shown: str) -> str:
    """'character varying(3)' becomes 'character varying'."""
    return re.sub(r"\(\d+(,-?\d+)?\)", "", shown)


def is_supported(shown: str) -> bool:
    name = _plain_name(shown)
    return name in _SAMPLES or (name.endswith("[]") and (name[:-2] in _SAMPLES or name[:-2] in _ELEMENTS))


def array(elements: list) -> Typed:
    """An array in PostgreSQL's text form."""
    return Typed("{" + ",".join("NULL" if e is None else '"' + str(e).replace("\\", "\\\\").replace('"', '\\"') + '"'
                                for e in elements) + "}")


def build_pool(shown: str, queries: tuple[str, ...], is_valid) -> Pool:
    """Values for one type. ``is_valid`` keeps the texts that PostgreSQL can read as that type."""
    name = _plain_name(shown)
    written = list(dict.fromkeys(text for q in queries for kind, text in tokens(q)
                                 if kind in ("string", "number") and len(text) <= 200))[:60]
    if name.endswith("[]"):
        ordinary, pattern = (_SAMPLES | _ELEMENTS)[name[:-2]]
        inner = build_pool(shown[:-2], queries, is_valid) if name[:-2] in _SAMPLES else Pool(
            list(ordinary), is_valid(written, shown[:-2]), pattern)
        a, b, *_ = [*is_valid(inner.ordinary, shown[:-2]), "a", "a"]
        return Pool([array(v) for v in ([], [a], [b], [a, b], [b, a], [a, a], [None], [a, None])],
                    [*is_valid(written, shown), *(array(v) for s in inner.suggested[:12] for v in ([s], [a, s], [s, a]))],
                    array([inner.pattern]) if inner.pattern else None)
    ordinary, pattern = _SAMPLES[name]
    if name == "bit":
        size = int((re.search(r"\((\d+)\)", shown) or [0, 1])[1])
        ordinary = list(dict.fromkeys(("0" * size, "1" * size, ("01" * size)[:size], "0" * (size - 1) + "1")))
    suggested = is_valid(written, shown)
    if name in ("json", "jsonb"):
        ordinary = ["{}", '{"a": 1}', '{"a": "x", "b": null}', "[1, 2]", "[]", '"a"', "1", "null"]
        # Mostly objects with the keys that the queries read.
        documents = _documents(queries) + [json.dumps({**value, "more": 1}) for value in map(_read_json, suggested)
                                           if isinstance(value, dict)]
        ordinary, suggested = (documents[:3] + ordinary[:3], documents + suggested) if documents else (ordinary, suggested)
    return Pool([Typed(v) for v in ordinary], [Typed(v) for v in suggested], Typed(pattern) if pattern else None)


def _read_json(text: str):
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _json_paths(queries: tuple[str, ...]) -> dict[tuple, list]:
    """Each path that a query reads, such as data->'a'->>'b', and the values it is compared with."""
    paths: dict[tuple, list] = {}
    for query in queries:
        found, path, end = tokens(query), (), -9
        for i, (kind, text) in enumerate(found):
            before = "".join(t for k, t in found[max(0, i - 3):i] if k == "symbol")
            if kind not in ("string", "number") or not before.endswith(("->", "->>", "#>", "#>>", "?")):
                continue
            if before.endswith(("#>", "#>>")):
                step = tuple(int(p) if p.isdigit() else p for p in text.strip("{}").split(","))
            else:
                step = (int(text) if kind == "number" and text.isdigit() else text,)
            if end >= i - 4 and path in paths:  # It continues the path just before it.
                paths.pop(path) if not paths[path] else None
                path += step
            else:
                path = step
            end = i
            values = paths.setdefault(path, [])
            for j in range(i + 1, min(i + 12, len(found))):
                if found[j][1] in ("AND", "OR", ",", "-"):
                    break
                if found[j][0] in ("string", "number"):
                    number = found[j][0] == "number" or re.fullmatch(r"-?\d+(\.\d+)?", found[j][1])
                    value = json.loads(found[j][1]) if number and re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", found[j][1]) else found[j][1]
                    values += [value, value + 1, value - 1] if isinstance(value, (int, float)) else [value]
                    break
    return paths


def _documents(queries: tuple[str, ...]) -> list[str]:
    paths, rng, made = _json_paths(queries), Random(0), []
    for _ in range(24 if paths else 0):
        document: dict | list = {}
        for path, values in paths.items():
            roll = rng.random()
            if roll < 0.15:
                continue
            value = rng.choice(values) if values and roll < 0.8 else rng.choice((None, "a", 1, 2) if roll < 0.95 else ({}, True))
            document = _put(document, path, value)
        text = json.dumps(document)
        if text not in made:
            made.append(text)
    return made


def _put(document, path: tuple, value):
    if not path:
        return value
    step, rest = path[0], path[1:]
    if isinstance(step, int):
        items = document if isinstance(document, list) else []
        items = items + [None] * (min(step, 5) + 1 - len(items))
        items[min(step, 5)] = _put(items[min(step, 5)], rest, value)
        return items
    if not isinstance(document, dict):
        document = {}
    return {**document, step: _put(document.get(step), rest, value)}


# Reading results


def parse_special(text: str, name: str) -> Typed | str:
    """Keep the text for display, and a key that is equal exactly when the values are."""
    key = _key(text, name)
    return text if key is None else Typed(text, key)


def _key(text: str, name: str):
    if name.endswith("[]"):
        try:
            bounds, items = _split_array(text)
        except (ValueError, IndexError):
            return None
        return ("array", bounds, _array_key(items, name[:-2]))
    if name == "interval":
        return _interval_key(text)
    if name in ("json", "jsonb"):
        try:
            return ("json", _json_key(json.loads(text, parse_float=Decimal, parse_int=Decimal)))
        except (ValueError, RecursionError):
            return None
    if name in ("numeric", "numrange"):
        return (name, re.sub(r"-?\d+(\.\d+)?", lambda m: str(Decimal(m[0]).normalize() + 0), text))
    return None


def _array_key(items: list, element: str) -> tuple:
    return tuple(_array_key(i, element) if isinstance(i, list) else None if i is None
                 else _key(i, element) or ("text", i) for i in items)


def _json_key(value):
    if isinstance(value, dict):
        return ("object", frozenset((k, _json_key(v)) for k, v in value.items()))
    if isinstance(value, list):
        return ("list", tuple(map(_json_key, value)))
    return (type(value).__name__, value)


def _interval_key(text: str):
    """PostgreSQL compares intervals as time spans in which a month has 30 days."""
    days = Decimal(0)
    for number, unit in re.findall(r"([+-]?\d+) (year|mon|day)", text):
        days += int(number) * {"year": 360, "mon": 30, "day": 1}[unit]
    clock = re.search(r"([+-]?)(\d+):(\d\d):(\d\d(?:\.\d+)?)", text)
    seconds = Decimal(0)
    if clock:
        seconds = int(clock[2]) * 3600 + int(clock[3]) * 60 + Decimal(clock[4])
        seconds = -seconds if clock[1] == "-" else seconds
    elif not re.search(r"\d", text):
        return None  # infinity
    return ("interval", days * 86400 + seconds)


def _split_array(text: str) -> tuple[str, list]:
    """Read '{1,NULL,{"a b"}}' into nested lists of texts."""
    bounds, _, body = text.partition("=") if text.startswith("[") else ("", "", text)

    def read(i: int) -> tuple[list, int]:
        items: list = []
        i += 1
        while body[i] != "}":
            if body[i] == ",":
                i += 1
            elif body[i] == "{":
                inner, i = read(i)
                items.append(inner)
            elif body[i] == '"':
                i, word = i + 1, ""
                while body[i] != '"':
                    i += body[i] == "\\"
                    word += body[i]
                    i += 1
                items.append(word)
                i += 1
            else:
                word = re.match(r"[^,}]*", body[i:])[0]
                items.append(None if word == "NULL" else word)
                i += len(word)
        return items, i + 1
    return bounds, read(0)[0]
