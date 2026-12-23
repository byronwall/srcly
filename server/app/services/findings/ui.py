"""srcly's UI rules: how a screen should look, for a project that asks in ``srcly.toml`` ``[ui]``.

    [ui]
    rules = ["weight-on-select", "all-caps-label", "left-accent"]

These are a matter of taste, so none runs until the table names it.

- ``weight-on-select``: a font weight that only the selected (active, current,
  checked) state has. Bolder text is wider, so selecting an item can move its
  neighbours. Skipped: a breadcrumb's last crumb (it is never selected in place), and
  an item whose own classes fix its width (``w-full``, ``basis-0``).
- ``all-caps-label``: ``text-transform: uppercase``. ``::first-letter`` is skipped:
  it writes a capital, not capitals.
- ``left-accent``: a colored left border of 2px or more on an element with no
  other full border. A gray one is a quote bar or a tree guide, and is skipped.

They read Tailwind classes (in class attributes, ``cx``-like calls, and strings
that hold only classes), CSS and SCSS files (``@apply`` too), and style objects
and style props (``fontWeight``, Panda's ``_selected``). They do not read CSS in
tagged templates (styled-components), Vue, Svelte or Astro files, or a class
name built from another file's value.

``srcly: ui-ok`` in a comment on the finding's line or the line above keeps it.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Iterator, Optional

from app.services import srcly_config
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

WEIGHT, CAPS, ACCENT = RULES = ("weight-on-select", "all-caps-label", "left-accent")
CSS_EXTENSIONS = (".css", ".scss")
TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
MESSAGES = {
    WEIGHT: "Font weight changes with selection, so the text changes width and can move what is next to it; show selection with a color or background and keep one weight",
    CAPS: "All-caps text; write the label in sentence case and set it apart with size, weight or color",
    ACCENT: "Colored left border used as an accent; use a background, spacing or an icon",
}

# A file without one of these cannot break a rule: it is not parsed.
_HINT = re.compile(rb"uppercase|font-|fontWeight|border-[ls]-|border-left|border-inline-start|border(Left|InlineStart)")
_KEEP = re.compile(rb"\bsrcly:\s*ui-ok\b")
_CLASS_ATTR = re.compile(r"^class$|class(name|list)?$", re.I)
_CLASS_CALL = frozenset({"cx", "cn", "clsx", "classNames", "classnames", "twMerge", "twJoin", "cva", "tv"})
_CLASS_TOKEN = re.compile(r"!?-?[a-z@*\[][^\s,;'\"]*!?")
_WEIGHT_CLASS = re.compile(r"font-(thin|extralight|light|normal|medium|semibold|bold|extrabold|black|\[\d+\])")
_WIDTH_CLASS = re.compile(r"border-[ls]-(\d+|\[(\d+(?:\.\d+)?)px\])")
_NOT_COLOR = re.compile(r"border-([trblxyse](-(\d+|\[[\d.]+(px|rem)\]))?|\d+|\[[\d.]+(px|rem)\]|solid|dashed|dotted|double|none|hidden|collapse|separate|spacing.*)")

# Words that mean "this one is selected", in a condition's names.
_STATE_WORD = re.compile(r"(?<![a-z])(active|selected|current|checked|pressed|on)(?![a-z])")
_VIEW_WORD = re.compile(r"(?<![a-z])(tab|view|mode|page|route|section|panel|sort|filter)(?![a-z])")
_CRUMB = re.compile(r"crumb", re.I)
_STATE_VARIANT = re.compile(r"(^|-)(aria-(selected|checked|pressed|current|\[(selected|checked|pressed|current)(?!=\"?'?false))|data-(active|selected|current|\[(active|selected|current|state=[\"']?(active|on|checked)))|checked$)")
_STATE_STYLE = re.compile(r"^_(selected|current|currentPage|currentStep|checked|pressed|on)$")
_STATE_SELECTOR = re.compile(
    r"\[aria-(?:selected|checked|pressed|current)(?![\w-])(?!\s*=\s*[\"']?false)[^\]]*\]"
    r"|\[data-(?:active|selected|current)(?![\w-])(?!\s*=\s*[\"']?false)[^\]]*\]"
    r"|\[data-state\s*=\s*[\"']?(?:active|on|checked)[\"']?\]"
    # `.is-active`, `.active`, `.tab--active`; `.list-current` names a part of the page, not a state.
    r"|\.(?:is-|[\w-]*(?:--|__))?(?:active|selected|current)(?![\w-])|\.(?:is-)?on(?![\w-])|:checked(?![\w-])"
)
# Classes that give an item its width whatever its text: a bolder label moves nothing.
_FIXED_WIDTH = re.compile(r"(?<![\w:-])(w-(?!auto|fit|min|max)[\w\[]\S*|size-\S+|basis-0)(?!\S)")
# Files that can hold UI and that these rules cannot read.
UNREAD_EXTENSIONS = (".vue", ".svelte", ".astro")

# A state that sets the usual weight changes nothing, unless the item is bold at rest, which one block does not say.
_AT_REST = ("normal", "400", "inherit", "unset")

_HUE = re.compile(r"accent|primary|brand|danger|destructive|warn|success|error|info|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose")
_GRAY = re.compile(r"transparent|none|gr[ae]y|slate|zinc|neutral|stone|olive|black|white|border|divider|rule|line|muted|subtle|foreground|surface|ink|inherit|unset")
_HEX = re.compile(r"#([0-9a-f]{3,8})\b")
_RGB = re.compile(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)")


def _words(text: str) -> str:
    """``isActive(row.id)`` as ``is active(row.id)``: camel case split, lower case."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text).lower()


def _colored(color: str) -> bool:
    """Whether a border color carries a hue. A name srcly cannot read counts as one: only known grays are quiet."""
    color = color.lower()
    if m := _HEX.search(color):
        h = m.group(1)
        parts = [int(c * 2, 16) for c in h[:3]] if len(h) < 6 else [int(h[i : i + 2], 16) for i in (0, 2, 4)]
        return max(parts) - min(parts) > 40
    if m := _RGB.search(color):
        parts = [int(p) for p in m.groups()]
        return max(parts) - min(parts) > 40
    return bool(_HUE.search(color)) or not _GRAY.search(color)


def _bare(token: str) -> tuple[str, str]:
    """``hover:font-bold!`` as ``("hover", "font-bold")``. A colon inside brackets is part of a variant."""
    token = token.strip("!")
    depth = 0
    for i in range(len(token) - 1, -1, -1):
        depth += (token[i] == "]") - (token[i] == "[")
        if token[i] == ":" and depth == 0:
            return token[:i], token[i + 1 :].strip("!")
    return "", token


def _weight(text: str) -> Optional[str]:
    """The font weight class a class string sets with no variant."""
    found = [t for v, t in map(_bare, text.split()) if not v and _WEIGHT_CLASS.fullmatch(t)]
    return found[-1] if found else None


def _variant_weight(text: str) -> bool:
    """``aria-selected:font-bold`` beside a different base weight."""
    base = _weight(text)
    return any(_WEIGHT_CLASS.fullmatch(t) and t != base and any(_STATE_VARIANT.search(p) for p in _parts(v)) for v, t in map(_bare, text.split()) if v)


def _parts(variants: str) -> list[str]:
    return re.split(r":(?![^\[]*\])", variants)


def _caps(text: str) -> bool:
    return any(t == "uppercase" and "first-letter" not in v for v, t in map(_bare, text.split()))


def _accent_classes(text: str) -> bool:
    tokens = [_bare(t)[1] for t in text.split()]
    widths = [float(m.group(2) or m.group(1)) for t in tokens if (m := _WIDTH_CLASS.fullmatch(t))]
    if not widths or max(widths) < 2 or any(re.fullmatch(r"border(-x)?(-\d+)?", t) for t in tokens):
        return False
    colors = [t for t in tokens if t.startswith("border-") and not _NOT_COLOR.fullmatch(t)]
    return any(_colored(re.sub(r"^border-([ls]-)?", "", c)) for c in colors)


def _accent_style(props: dict[str, str]) -> bool:
    """The same question of CSS declarations or style props, by CSS name."""
    if any(props.get(k, "none").strip() not in ("none", "0", "0px") for k in ("border", "border-width", "border-x", "border-inline")):
        return False
    side = next((s for s in ("border-left", "border-inline-start") if any(k == s or k.startswith(s + "-") for k in props)), None)
    if side is None:
        return False
    short = props.get(side, "")
    width = re.match(r"\s*(\d+(?:\.\d+)?)(px)?\b", props.get(f"{side}-width") or short)
    if width is None or float(width.group(1)) < 2:
        return False
    color = props.get(f"{side}-color") or re.sub(r"^\s*[\d.]+(px)?|\b(solid|dashed|dotted|double)\b|!important", "", short).strip() or props.get("border-color", "")
    # No color: the text's own, or one set elsewhere. Not known to be an accent.
    return bool(color) and _colored(color)


# -- TS, TSX -----------------------------------------------------------------


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


def _string(node) -> Optional[str]:
    """A string's or template's literal text; a substitution reads as a space."""
    if node.type == "string":
        return _text(node)[1:-1]
    if node.type == "template_string":
        return " ".join(_text(c) for c in node.children if c.type == "string_fragment")
    return None


def _walk(node) -> Iterator:
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def _unwrap(node):
    while node is not None and node.type in ("parenthesized_expression", "jsx_expression", "as_expression", "satisfies_expression") and node.named_children:
        node = node.named_children[0]
    return node


def _key(node) -> str:
    """The name of an object pair or a JSX attribute."""
    name = node.child_by_field_name("key") if node.type == "pair" else node.named_children[0] if node.named_children else None
    return "" if name is None else _text(name).strip("'\"`")


def _value(node):
    if node.type == "pair":
        return _unwrap(node.child_by_field_name("value"))
    return _unwrap(node.named_children[1]) if len(node.named_children) > 1 else None


def _css_name(name: str) -> str:
    return re.sub(r"[A-Z]", lambda m: "-" + m.group(0).lower(), name)


def _selects(cond) -> bool:
    """Whether a condition asks "is this one selected?": a name says so, or two values that are not fixed words are equal."""
    cond = _unwrap(cond)
    text = _text(cond)
    if _CRUMB.search(text):
        return False
    if cond.type == "binary_expression" and cond.child_by_field_name("operator").type in ("===", "=="):
        sides = [_unwrap(cond.child_by_field_name(s)) for s in ("left", "right")]
        fixed = [s for s in sides if s.type in ("string", "number", "null", "undefined", "true", "false")]
        if not fixed:
            return True
        return any(_STATE_WORD.search(_words(_text(s))) or _VIEW_WORD.search(_words(_text(s))) for s in sides if s not in fixed)
    # The names only: `kind === "active"` is about a record, not about this control.
    names = " ".join(_text(n) for n in _walk(cond) if n.type in ("identifier", "property_identifier"))
    return bool(_STATE_WORD.search(_words(names)))


def _in_classes(node) -> bool:
    """Whether a string sits in a class attribute or a ``cx``-like call."""
    p = node.parent
    while p is not None and p.type not in ("jsx_element", "statement_block", "program"):
        if p.type == "jsx_attribute":
            return bool(_CLASS_ATTR.search(_key(p)))
        if p.type == "call_expression" and _text(p.child_by_field_name("function")) in _CLASS_CALL:
            return True
        p = p.parent
    return False


def _fixed_width(node) -> bool:
    """Whether the class attribute, ``cx``-like call or lone string that holds ``node`` also fixes the width."""
    owner, p = node, node.parent
    while p is not None and p.type not in ("jsx_element", "statement_block", "program", "variable_declarator"):
        if p.type == "jsx_attribute" or p.type == "call_expression" and _text(p.child_by_field_name("function")) in _CLASS_CALL:
            owner = p
        p = p.parent
    return any(_FIXED_WIDTH.search(_string(s)) for s in _walk(owner) if s.type in ("string", "template_string"))


def _only_classes(text: str) -> bool:
    """A string outside a class attribute counts when each word can be a class and one more is plainly one."""
    tokens = text.split()
    return len(tokens) > 1 and all(_CLASS_TOKEN.fullmatch(t) for t in tokens) and any(re.search(r"\w-[\w\[(]|\]:|\w:\w", t) for t in tokens)


def _branch_weights(node) -> set[Optional[str]]:
    node = _unwrap(node)
    if node.type == "ternary_expression":
        return _branch_weights(node.child_by_field_name("consequence")) | _branch_weights(node.child_by_field_name("alternative"))
    text = _string(node)
    return {_weight(text)} if text is not None else {None}


def _literal(node) -> str:
    text = _string(_unwrap(node))
    return _text(_unwrap(node)) if text is None else text


def _check_ts(path: str, source: bytes) -> Iterator[tuple[object, str]]:
    from app.services.findings.solid import _parser

    root = _parser(path + "x" if path.endswith((".js", ".mjs", ".cjs")) else path).parse(source).root_node
    in_element: set[int] = set()  # class strings a whole element's check has read
    for node in _walk(root):
        kind = node.type
        if kind in ("jsx_opening_element", "jsx_self_closing_element"):
            attrs = [a for a in node.children if a.type == "jsx_attribute"]
            strings = [s for a in attrs if _CLASS_ATTR.search(_key(a)) for s in _walk(a) if s.type in ("string", "template_string")]
            in_element.update(s.id for s in strings)
            at = next((s for s in strings if any(_WIDTH_CLASS.fullmatch(_bare(t)[1]) for t in _string(s).split())), None)
            if at is not None and _accent_classes(" ".join(_string(s) for s in strings)):
                yield at, ACCENT
            props = {_css_name(_key(a)): (_literal(v), a) for a in attrs if (v := _value(a)) is not None}
            if _accent_style({k: v for k, (v, _) in props.items()}):
                yield next(a for k, (_, a) in props.items() if k.startswith(("border-left", "border-inline-start"))), ACCENT
        elif kind == "object":
            props = {_css_name(_key(p)): (_literal(v), p) for p in node.named_children if p.type == "pair" and (v := _value(p)) is not None}
            if _accent_style({k: v for k, (v, _) in props.items()}):
                yield next(p for k, (_, p) in props.items() if k.startswith(("border-left", "border-inline-start"))), ACCENT
        elif kind in ("string", "template_string"):
            text = _string(node)
            if ("uppercase" in text or "font-" in text or "border-" in text) and (_in_classes(node) or _only_classes(text)):
                if _caps(text):
                    yield node, CAPS
                if _variant_weight(text) and not _fixed_width(node):
                    yield node, WEIGHT
                if node.id not in in_element and _accent_classes(text):
                    yield node, ACCENT
        elif kind == "ternary_expression":
            cond, yes, no = (node.child_by_field_name(f) for f in ("condition", "consequence", "alternative"))
            if _branch_weights(yes) != _branch_weights(no) and _selects(cond) and not _fixed_width(node):
                yield next((b for b in (yes, no) if _branch_weights(b) != {None}), yes), WEIGHT
        elif kind == "binary_expression" and node.child_by_field_name("operator").type == "&&":
            if _branch_weights(node.child_by_field_name("right")) != {None} and _selects(node.child_by_field_name("left")) and not _fixed_width(node):
                yield node.child_by_field_name("right"), WEIGHT
        if kind in ("pair", "jsx_attribute"):
            name, value = _css_name(_key(node)), _value(node)
            if value is None:
                continue
            if kind == "pair" and _weight(_key(node)):  # classList and clsx: { "font-medium": on() }
                if value.type not in ("object", "string", "template_string", "array") and _selects(value) and not _fixed_width(node):
                    yield node, WEIGHT
            elif name == "text-transform" and "uppercase" in [_string(s) for s in _walk(value) if s.type == "string"]:
                yield node, CAPS
            elif name == "font-weight":
                if value.type == "ternary_expression":
                    if _literal(value.child_by_field_name("consequence")) != _literal(value.child_by_field_name("alternative")) and _selects(value.child_by_field_name("condition")):
                        yield node, WEIGHT
                elif _state_style(node) and _literal(value) not in _AT_REST:
                    yield node, WEIGHT


def _state_style(pair) -> bool:
    """Whether a style object's pair sits right under ``_selected: {…}`` or ``"&[aria-selected=true]": {…}``."""
    owner = pair.parent.parent if pair.parent is not None and pair.parent.type == "object" else None
    if owner is None or owner.type != "pair":
        return False
    key = _key(owner)
    return bool(_STATE_STYLE.match(key)) or _selected(key)


# -- CSS, SCSS ---------------------------------------------------------------


def _selected(selector: str) -> bool:
    plain = re.sub(r":not\([^)]*\)", "", selector)
    return bool(_STATE_SELECTOR.search(plain)) and not _CRUMB.search(selector)


def _check_css(path: str, source: bytes) -> Iterator[tuple[object, str]]:
    from tree_sitter import Parser

    from app.services.css.css_analysis import CSS_LANGUAGE, SCSS_LANGUAGE

    root = Parser(SCSS_LANGUAGE if path.endswith(".scss") else CSS_LANGUAGE).parse(source).root_node
    rules = []
    for node in _walk(root):
        if node.type != "rule_set":
            continue
        head = next((c for c in node.children if c.type == "selectors"), None)
        block = next((c for c in node.children if c.type == "block"), None)
        if head is None or block is None:
            continue
        decls = {}
        for d in block.children:
            if d.type == "declaration" and d.named_children:
                name, _, value = _text(d).partition(":")
                decls[name.strip().lower()] = (value.strip().rstrip(";").strip(), d)
        applied = [(d, _text(d).split(None, 1)[1].rstrip("; \n")) for d in block.children if d.type == "postcss_statement" and _text(d).startswith("@apply ")]
        rules.append(([" ".join(s.split()) for s in _text(head).split(",")], decls, applied))
    # What each selector sets at rest: `.tab { font-weight: 600 }` makes 600 on `.tab.active` no change.
    rest = {s: decls["font-weight"][0] for selectors, decls, _ in rules if "font-weight" in decls for s in selectors}
    for selectors, decls, applied in rules:
        picked = [s for s in selectors if _selected(s)]
        if (caps := decls.get("text-transform")) and caps[0].startswith("uppercase") and not all("first-letter" in s for s in selectors):
            yield caps[1], CAPS
        if picked and (weight := decls.get("font-weight")) and weight[0] not in _AT_REST:
            if any(rest.get(_STATE_SELECTOR.sub("", s).strip()) != weight[0] for s in picked):
                yield weight[1], WEIGHT
        if _accent_style({k: v for k, (v, _) in decls.items()}) and not all("blockquote" in s for s in selectors):
            yield next(d for k, (_, d) in decls.items() if k.startswith(("border-left", "border-inline-start"))), ACCENT
        for node, classes in applied:
            if _caps(classes) and not all("first-letter" in s for s in selectors):
                yield node, CAPS
            if _variant_weight(classes) or picked and _weight(classes):
                yield node, WEIGHT
            if _accent_classes(classes):
                yield node, ACCENT


def check_source(path: str, source: bytes, tool_id: str, rules: tuple[str, ...] = RULES) -> list[Finding]:
    if not _HINT.search(source):
        return []
    kept = {i for i, line in enumerate(source.split(b"\n")) if _KEEP.search(line)} if b"ui-ok" in source else set()
    found: dict[tuple[int, str], Finding] = {}
    for node, rule in (_check_css if path.endswith(CSS_EXTENSIONS) else _check_ts)(path, source):
        row = node.start_point.row
        if rule not in rules or {row, row - 1} & kept or rule == WEIGHT and _CRUMB.search(Path(path).name):
            continue
        # One line that breaks a rule twice (both branches of a choice) is one fix.
        found.setdefault((row, rule), Finding(path, row + 1, node.end_point.row + 1, node.start_point.column + 1, rule, MESSAGES[rule], "warning", tool_id))
    return sorted(found.values(), key=lambda f: (f.line, f.column, f.rule))


class UiTool(Tool):
    def __init__(self, root: Path, config: srcly_config.Config) -> None:
        super().__init__(
            id="srcly-ui",
            tool="srcly-ui",
            label="srcly UI rules",
            source="project",
            root=root,
            extensions=TS_EXTENSIONS + CSS_EXTENSIONS,
            timeout=timeout_for("srcly-ui"),
            signature_paths=(config.repo / srcly_config.FILE_NAME,),
        )
        self.enabled = config.ui
        self.errors = [e for e in config.errors if "[ui]" in e]
        # A misspelled name may stand for any rule that is not on, so each of those reads "not checked", never clean.
        self.rules = RULES if self.errors else config.ui

    def check(self):
        from app.services.analysis import discover_files

        deadline = time.monotonic() + self.timeout
        why = "; ".join(self.errors)
        self.unchecked = {r: why for r in self.rules if r not in self.enabled}
        findings: list[Finding] = []
        checked: list[str] = []
        self.unread = {}
        skipped = 0
        for path in discover_files(self.root).files if self.enabled else []:
            if not path.endswith(self.extensions):
                skipped += path.endswith(UNREAD_EXTENSIONS)
                continue
            if time.monotonic() > deadline:
                raise ToolTimeout(f"after {self.timeout:g}s")
            try:
                source = Path(path).read_bytes()
            except OSError as exc:
                self.unread[path] = (exc.strerror or type(exc).__name__).lower()
                continue
            checked.append(path)
            findings.extend(check_source(path, source, self.id, self.enabled))
        notes = [why] if why and not self.unchecked else []
        if skipped:
            notes.append(f"{skipped} Vue, Svelte or Astro file{'s' if skipped != 1 else ''} not read: these rules read JS, TS, CSS and SCSS files")
        self.notes = {r: "; ".join(notes) for r in self.enabled} if notes else {}
        return findings, checked


def plan(root: Path) -> list[Tool]:
    """The UI tool, when ``srcly.toml`` has a ``[ui]`` table."""
    config = srcly_config.load(root)
    if not config.ui and not any("[ui]" in e for e in config.errors):
        return []
    return [UiTool(root, config)]
