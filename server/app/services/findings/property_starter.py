"""
``srcly findings --starter <file:line | file::name>``: a property test to start from for one property target.
Hypothesis for Python, fast-check for TypeScript and JavaScript, with the inputs drawn from the annotations.
It is printed, never written into the project, and says what the person still has to check.

A test that runs the function is printed only when ``services/python/harmless.py`` can account for everything the call
does. Otherwise, and for TypeScript and JavaScript, which nothing checks that strictly yet, every line is a comment
and the calls are left out.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

from app.services.deps.python_deps import module_name
from app.services.findings import property_targets
from app.services.findings.tools import run as run_tool
from app.services.python.harmless import why_not_runnable
from app.services.python.property_targets import Target

_PY_SCALARS = {
    "str": "st.text()", "bytes": "st.binary()", "int": "st.integers()", "float": "st.floats(allow_nan=False)", "bool": "st.booleans()",
    "None": "st.none()",
}
_PY_LISTS = {"list", "List", "Sequence", "Iterable", "MutableSequence"}
_PY_SETS = {"set", "Set", "frozenset", "FrozenSet"}
_PY_DICTS = {"dict", "Dict", "Mapping", "MutableMapping"}
_TS_SCALARS = {
    "string": "fc.string()", "number": "fc.integer()", "boolean": "fc.boolean()", "bigint": "fc.bigInt()", "Date": "fc.date()",
    "null": "fc.constant(null)", "undefined": "fc.constant(undefined)",
}


def run(root: Path, at: str) -> str:
    root = root.resolve()
    tool = property_targets.PropertyTargetTool(root)
    ran, _ = run_tool(tool)
    if not ran.ok:
        raise SystemExit(f"srcly findings --starter: {ran.reason}")
    target = _pick(root, tool.result.targets if tool.result else [], at)
    if not target.file.endswith(".py"):
        return _outline("//", target, "srcly does not yet check TypeScript or JavaScript this strictly", typescript_test(target))
    names = [target.name, *([target.partner.name] if target.partner else [])]
    reason = why_not_runnable(root, _base(root, target.file), target.file, names)
    text = python_test(root, target)
    return _outline("#", target, reason, text) if reason else text


def _outline(comment: str, target: Target, reason: str, test: str) -> str:
    """``test`` with every line a comment, the project's import dropped and its functions not named as calls."""
    names = {n.rpartition(".")[2] for n in (target.name, *([target.partner.name] if target.partner else []))}
    body = test[test.index("\n\n") + 2:]  # past the header of the test that would run
    lines = []
    for line in body.splitlines():
        # The project's import: ``from shop.codes import ...`` or ``... from "./title"``.
        if line.startswith("from ") and not line.startswith("from hypothesis") or line.startswith("import ") and '".' in line:
            continue
        if line.strip().startswith("subject = "):
            continue
        if not line.startswith(("def test", "test(")):
            for number, name in enumerate(sorted(names, key=len, reverse=True)):
                line = re.sub(rf"(?:\bsubject\.|\b\w+\.)?(?<![\w]){re.escape(name)}\b", "FUNCTION" if number == 0 else "PARTNER", line)
        lines.append(f"{comment} {line}".rstrip())
    return "\n".join([
        f"{comment} srcly prints no test that runs {target.name} ({target.file}:{target.line}): it cannot tell that running it is harmless.",
        f"{comment} Reason: {reason}.",
        f"{comment} Read the function and what it calls first. The outline below is commented out and leaves the calls to you.",
        comment,
        *lines,
    ])


def _pick(root: Path, targets: list[Target], at: str) -> Target:
    """The target at ``file:line`` or ``file::name``; ``file`` is relative to the project, or a path from here."""
    file, _, where = at.replace("::", ":").rpartition(":")
    if not file or not where:
        raise SystemExit("srcly findings --starter takes a finding's place: file:line or file::name.")
    path = Path(file)
    if path.exists() and path.resolve().is_relative_to(root):
        file = path.resolve().relative_to(root).as_posix()

    def is_there(place) -> bool:
        if place.file != file:
            return False
        if where.isdigit():
            return place.line <= int(where) <= place.endLine
        return where in (place.name, place.name.rsplit(".", 1)[-1])

    found = [t for t in targets if any(is_there(p) for p in (t, t.partner) if p)]
    if len(found) == 1:
        return found[0]
    names = ", ".join(f"{t.file}:{t.line} {t.name}" for t in found or [t for t in targets if t.file == file])
    why = "names more than one property target" if found else "is not a property target"
    raise SystemExit(f"srcly findings --starter: {at} {why}{f' ({names})' if names else ''}.")


# ---- Python ---------------------------------------------------------------


def _strategy(node: ast.expr | None, unknown: list[str]) -> str:
    """The Hypothesis strategy an annotation asks for; a type it does not know goes to ``unknown``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        node = ast.parse(node.value, mode="eval").body
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return f"{_strategy(node.left, unknown)} | {_strategy(node.right, unknown)}"
    if isinstance(node, ast.Constant) and node.value is None:
        return "st.none()"
    if isinstance(node, ast.Subscript):
        base = ast.unparse(node.value).rsplit(".", 1)[-1]
        args = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if base == "Optional":
            return f"st.none() | {_strategy(args[0], unknown)}"
        if base in _PY_LISTS:
            return f"st.lists({_strategy(args[0], unknown)})"
        if base in _PY_SETS:
            return f"st.sets({_strategy(args[0], unknown)})"
        if base in _PY_DICTS and len(args) == 2:
            return f"st.dictionaries({_strategy(args[0], unknown)}, {_strategy(args[1], unknown)})"
        if base in ("tuple", "Tuple"):
            if len(args) == 2 and isinstance(args[1], ast.Constant) and args[1].value is Ellipsis:
                return f"st.lists({_strategy(args[0], unknown)}).map(tuple)"
            return f"st.tuples({', '.join(_strategy(a, unknown) for a in args)})"
    name = ast.unparse(node) if node is not None else "object"
    if name in _PY_SCALARS:
        return _PY_SCALARS[name]
    unknown.append(name)
    return f"st.from_type({name})"


def _result_check(returns: str) -> str:
    """An ``assert`` on the result's type, where the annotation names builtins."""
    node = ast.parse(returns, mode="eval").body
    options = [node]
    while isinstance(options[0], ast.BinOp):
        options[:1] = [options[0].left, options[0].right]
    if len(options) == 1 and isinstance(node, ast.Subscript) and ast.unparse(node.value).endswith("Optional"):
        options = [node.slice, ast.Constant(None)]
    nullable = any(isinstance(o, ast.Constant) and o.value is None for o in options)
    kinds = []
    for option in options:
        if isinstance(option, ast.Constant) and option.value is None:
            continue
        base = ast.unparse(option.value if isinstance(option, ast.Subscript) else option).rsplit(".", 1)[-1].lower()
        if base not in {"bool", "bytes", "dict", "float", "int", "list", "set", "str", "tuple"}:
            todo = "# TODO: say what a well-formed result is"
            return todo if nullable else f"assert result is not None  {todo}"
        kinds.append(base)
    kind = kinds[0] if len(kinds) == 1 else f"({', '.join(kinds)})"
    return f"assert {'result is None or ' if nullable else ''}isinstance(result, {kind})  # TODO: say what else is well-formed"


def _base(root: Path, file: str) -> Path:
    """The folder a test imports ``file`` from: the nearest one with a project file (or its ``src/``), else the scan root."""
    path = root / file
    base = next(
        (d for d in path.parents if d.is_relative_to(root) and any((d / m).is_file() for m in ("pyproject.toml", "setup.py", "setup.cfg"))),
        root,
    )
    if path.is_relative_to(base / "src"):
        base = base / "src"
    return base


def _module(root: Path, file: str) -> str:
    """The name a test imports ``file`` by. A folder with no ``__init__.py`` on the way is a namespace package."""
    return module_name(root / file, _base(root, file)) or PurePosixPath(file).stem


def python_test(root: Path, target: Target) -> str:
    module = _module(root, target.file)
    signature = ast.parse(f"def f{target.signature}: ...").body[0]
    assert isinstance(signature, ast.FunctionDef)
    args = [*signature.args.posonlyargs, *signature.args.args]
    owner, _, name = target.name.rpartition(".")
    receiver = args.pop(0).arg if owner and args and args[0].arg in ("self", "cls") else ""
    imports = [owner or name]
    checks = []

    def call(function: str) -> str:
        return f"subject.{function}" if receiver == "self" else f"{owner}.{function}" if owner else function

    setup = [f"    subject = {owner}()  # TODO: build the object it reads"] if receiver == "self" else []
    unknown: list[str] = []
    draw = _strategy(args[0].annotation, unknown)
    test = f"test_{name.strip('_')}"
    f = call(name)

    if target.shape == "round-trip" and target.partner:
        partner = target.partner.name.rpartition(".")[2]
        if not owner:
            imports.append(partner)
        given, params = draw, "value"
        body = [
            "    try:", f"        first = {f}(value)", "    except ValueError:", "        assume(False)",
            *(["    assume(first is not None)"] if re.search(r"\bNone\b|Optional", target.returns) else []),
            f"    assert {f}({call(partner)}(first)) == first",
        ]
        test += "_round_trip"
    elif target.shape == "comparator":
        given, params = f"{draw}, {draw}, {draw}", "a, b, c"
        body = [
            f"    assert {f}(a, a) == 0",
            f"    assert ({f}(a, b) > 0) == ({f}(b, a) < 0)",
            f"    if {f}(a, b) <= 0 and {f}(b, c) <= 0:", f"        assert {f}(a, c) <= 0",
        ]
        test += "_is_an_order"
    elif target.shape == "sort-key":
        given, params = f"{draw}, {draw}", "a, b"
        body = [f"    sorted([a, b], key={f})  # raises when two keys do not compare"]
        test += "_keys_compare"
    elif target.shape == "idempotent":
        given, params = draw, "value"
        body = [f"    once = {f}(value)", f"    assert {f}(once) == once"]
        test += "_twice_is_once"
    elif target.call:
        checks.append("a scanner is often meant to start only at some positions, such as on a bracket: draw those.")
        given, params = f"{_strategy(args[0].annotation, unknown)}.filter(len), st.data()", f"{args[0].arg}, data"
        body = [
            f"    {target.call} = data.draw(st.integers(0, len({args[0].arg}) - 1))",
            "    try:", f"        result = {f}({args[0].arg}, {target.call})", "    except ValueError:", "        return",
            f"    {_result_check(target.returns)}",
        ]
        test += "_from_any_position"
    else:
        checks.append("ValueError is taken to mean bad input: change it if the function reports that another way.")
        given, params = draw, "value"
        body = [
            "    try:", f"        result = {f}(value)", "    except ValueError:", "        return",
            f"    {_result_check(target.returns)}",
        ]
        test += "_on_any_input"

    if receiver == "self":
        checks.insert(0, f"how to build {owner}: it reads the object.")
    if unknown:
        checks.insert(0, f"import {', '.join(dict.fromkeys(unknown))}, and make sure Hypothesis can build it (st.builds).")
    uses_assume = any("assume(" in line for line in body)
    return "\n".join([
        *_header("#", target, checks),
        f"from hypothesis import {'assume, ' if uses_assume else ''}given",
        "from hypothesis import strategies as st",
        "",
        f"from {module} import {', '.join(sorted(imports))}",
        "",
        "",
        f"@given({given})",
        f"def {test}({params}):",
        *setup,
        *body,
    ])


# ---- TypeScript and JavaScript ---------------------------------------------


def _split(text: str, mark: str) -> list[str]:
    """``text`` cut at each ``mark`` that is not inside brackets or a string."""
    parts, depth, quote, start = [], 0, "", 0
    for i, char in enumerate(text):
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'`":
            quote = char
        elif char in "([{<":
            depth += 1
        elif char in ")]}>" and not (char == ">" and text[i - 1 : i] == "="):
            depth -= 1
        elif char == mark and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return [part.strip() for part in (*parts, text[start:]) if part.strip()]


def _arbitrary(type_: str, unknown: list[str]) -> str:
    """The fast-check arbitrary a TypeScript type asks for; a type it does not know goes to ``unknown``."""
    type_ = type_.strip().removeprefix("readonly ")
    options = _split(type_, "|")
    if len(options) > 1:
        return f"fc.oneof({', '.join(_arbitrary(o, unknown) for o in options)})"
    if type_ in _TS_SCALARS:
        return _TS_SCALARS[type_]
    if type_.endswith("[]"):
        return f"fc.array({_arbitrary(type_[:-2].removeprefix('(').removesuffix(')'), unknown)})"
    if m := re.fullmatch(r"(?:Array|ReadonlyArray)<(.*)>", type_):
        return f"fc.array({_arbitrary(m[1], unknown)})"
    if re.fullmatch(r"\"[^\"]*\"|'[^']*'|-?\d+|true|false", type_):
        return f"fc.constant({type_})"
    unknown.append(type_)
    return "fc.anything()"


def _ts_params(signature: str) -> list[tuple[str, str]]:
    """``(name, type)`` for each parameter of ``(a: string, b?: number): R``."""
    start = signature.find("(")
    depth = 0
    for end in range(max(start, 0), len(signature)):
        depth += {"(": 1, ")": -1}.get(signature[end], 0)
        if depth == 0:
            break
    else:
        return []
    out = []
    for part in _split(signature[start + 1 : end], ","):
        name, _, type_ = part.partition(":")
        if name.endswith("?"):
            name, type_ = name[:-1], f"{type_} | undefined"
        out.append((name.removeprefix("..."), type_.strip() or "unknown"))
    return out


def typescript_test(target: Target) -> str:
    params = _ts_params(target.signature) or [("input", "unknown")]
    unknown: list[str] = []
    draw = _arbitrary(params[0][1], unknown)
    name = target.name
    imports = [name]
    checks = [f"that {name} is exported, and how: this imports it by name."]

    if target.shape == "round-trip" and target.partner:
        imports.append(target.partner.name)
        encode = target.call or f"{target.partner.name}(p)"
        arbitraries, args = draw, "input"
        body = [
            "let p;", "try {", f"  p = {name}(input);", "} catch {", "  return; // not an input it takes", "}",
            "if (p === null || p === undefined) return;", f"expect({name}({encode})).toEqual(p);",
        ]
        title = "round trip"
    elif target.shape == "comparator":
        arbitraries, args = f"{draw}, {draw}, {draw}", "a, b, c"
        body = [
            f"expect({name}(a, a)).toBe(0);",
            f"expect(Math.sign({name}(a, b)) + Math.sign({name}(b, a))).toBe(0);",
            f"if ({name}(a, b) <= 0 && {name}(b, c) <= 0) expect({name}(a, c)).toBeLessThanOrEqual(0);",
        ]
        title = "is an order"
    elif target.shape == "idempotent":
        arbitraries, args = draw, "input"
        body = [f"const once = {name}(input);", f"expect({name}(once)).toEqual(once);"]
        title = "twice is once"
    else:
        checks.append("which errors it may throw: this allows none.")
        arbitraries, args = draw, "input"
        todo = "// TODO: say what a well-formed result is"
        returns = target.returns
        body = [f"const result = {name}(input);", todo if "undefined" in returns or returns == "void" else f"expect(result).not.toBeUndefined(); {todo}"]
        title = "takes any input"

    if unknown:
        checks.insert(0, f"an arbitrary for {', '.join(dict.fromkeys(unknown))}: fc.anything() draws values of any shape.")
    stem = PurePosixPath(target.file).stem
    return "\n".join([
        *_header("//", target, checks),
        'import fc from "fast-check";',
        'import { expect, test } from "vitest";',
        "",
        f'import {{ {", ".join(sorted(imports))} }} from "./{stem}";',
        "",
        f'test("{name} {title}", () => {{',
        "  fc.assert(",
        f"    fc.property({arbitraries}, ({args}) => {{",
        *(f"      {line}" for line in body),
        "    }),",
        "  );",
        "});",
    ])


def _header(comment: str, target: Target, checks: list[str]) -> list[str]:
    place = f"{target.file}:{target.line}"
    beside = f"save it beside {place}" if comment == "//" else f"save it with the project's tests; the function is at {place}"
    return [
        f"{comment} A property test to start from, printed by srcly. Nothing was written: {beside}.",
        *([f"{comment} Every call in the function is on srcly's list of harmless ones, which is not proof: read it before you run this.",
           f"{comment} Running this imports the module, and so runs its top-level code and that of the packages it imports."] if comment == "#" else []),
        f"{comment} The property comes from the function's shape, not from what it promises. Before you keep it, check:",
        *(f"{comment}  - {line}" for line in ["that this is the function's contract, and that the drawn inputs are ones it is meant to take.", *checks]),
        "",
    ]
