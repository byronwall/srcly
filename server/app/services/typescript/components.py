"""React and Solid components in a TSX file, with per-component metrics.

A component is a function or arrow with a capitalized name that returns JSX.
The name comes from the declaration, or from the variable a wrapper such as
``memo(...)``, ``forwardRef(...)`` or ``observer(...)`` is assigned to.

Per component, counting inside it (nested helpers and callbacks included,
nested components excluded):

- ``component_loc``: lines from the declaration to its end.
- ``component_hook_count``: React ``use*`` calls and Solid ``create*``
  primitives (not ``createElement``/``createPortal``/``createContext``...).
- ``component_effect_count``: ``useEffect``/``useLayoutEffect``/
  ``useInsertionEffect`` and ``createEffect``/``createRenderEffect``/
  ``createComputed``. Effects count as hooks too.
- ``component_jsx_depth``: deepest JSX element nesting, counted from the
  component's own outermost element.
- ``component_prop_count``: declared props. The members of the props type
  when it resolves in this file, else the destructured names, else the
  distinct ``props.x`` reads.
- ``component_inline_handler_count``: ``on*`` attributes whose value is an
  inline function.
- ``component_jsx_conditional_count``: ternaries and ``&&``/``||``/``??``
  that choose JSX or render a JSX child, plus Solid ``<Show>``/``<Match>``.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import tree_sitter_typescript
from tree_sitter import Language, Node, Query, QueryCursor

FUNCTION_TYPES = frozenset({"function_declaration", "function_expression", "arrow_function"})
_ALL_FUNCTION_TYPES = FUNCTION_TYPES | {"method_definition", "generator_function", "generator_function_declaration"}
JSX_ELEMENT_TYPES = frozenset({"jsx_element", "jsx_self_closing_element", "jsx_fragment"})
# Every node type this module looks for in a file; the caller's node list must hold them all.
COMPONENT_NODES = _ALL_FUNCTION_TYPES | JSX_ELEMENT_TYPES | {
    "interface_declaration", "type_alias_declaration", "return_statement", "call_expression",
    "jsx_attribute", "ternary_expression", "binary_expression",
}

_HOOK_RE = re.compile(r"^(use([A-Z0-9]\w*)?|create[A-Z]\w*)$")
_NOT_HOOKS = frozenset({"createElement", "createPortal", "createRef", "createContext", "createRoot", "createFactory"})
EFFECTS = frozenset({
    "useEffect", "useLayoutEffect", "useInsertionEffect",
    "createEffect", "createRenderEffect", "createComputed",
})
_CONDITIONAL_TAGS = frozenset({"Show", "Match"})
_WRAPPER_DEPTH = 3
_TYPE_DEPTH = 4


@dataclass
class ComponentInfo:
    name: str
    node: Node  # the function or arrow
    start_line: int
    end_line: int
    loc: int = 0
    hook_count: int = 0
    effect_count: int = 0
    jsx_depth: int = 0
    prop_count: int = 0
    inline_handler_count: int = 0
    jsx_conditional_count: int = 0
    # (metric id, node, note) for the code viewer's marks.
    marks: list[tuple[str, Node, str]] = field(default_factory=list)


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", errors="ignore") if node is not None else ""


def component_name(fn: Node) -> str:
    """The name a function is known by, if it's a named declaration or assigned."""
    name = fn.child_by_field_name("name")
    if name is not None and fn.type == "function_declaration":
        return _text(name)
    current = fn
    for _ in range(_WRAPPER_DEPTH):
        parent = current.parent
        if parent is None:
            break
        if parent.type == "variable_declarator":
            return _text(parent.child_by_field_name("name"))
        if parent.type == "arguments" and parent.parent is not None and parent.parent.type == "call_expression":
            current = parent.parent  # memo(fn), forwardRef(fn), observer(fn)
            continue
        if parent.type in {"parenthesized_expression", "as_expression", "satisfies_expression"}:
            current = parent
            continue
        break
    # `export default function Foo()` written as a named function expression.
    return _text(name) if name is not None else ""


class _Nodes:
    """A file's nodes in source order, parents before children, with the ones inside a node found by bisection."""

    def __init__(self, nodes: list[Node]) -> None:
        self.nodes = nodes
        self.starts = [n.start_byte for n in nodes]

    def inside(self, node: Node, skip: Callable[[Node], bool]) -> Iterator[Node]:
        """The listed descendants of ``node``. What a node that matches ``skip`` holds is left out, not the node."""
        i, end, skip_to = bisect_left(self.starts, node.start_byte), node.end_byte, -1
        while i < len(self.nodes) and self.starts[i] < end:
            n = self.nodes[i]
            i += 1
            # An ancestor can start on the same byte as ``node``.
            if self.starts[i - 1] < skip_to or n.end_byte > end or n == node:
                continue
            yield n
            if skip(n):
                skip_to = n.end_byte


def _is_function(n: Node) -> bool:
    return n.type in _ALL_FUNCTION_TYPES


def _has_own_jsx(node: Node, nodes: _Nodes) -> bool:
    return any(n.type in JSX_ELEMENT_TYPES for n in nodes.inside(node, _is_function))


def _returns_jsx(fn: Node, nodes: _Nodes) -> bool:
    body = fn.child_by_field_name("body")
    if body is None:
        return False
    if body.type != "statement_block":  # arrow with an expression body
        return body.type in JSX_ELEMENT_TYPES or _has_own_jsx(body, nodes)
    return any(n.type == "return_statement" and _has_own_jsx(n, nodes) for n in nodes.inside(body, _is_function))


def _is_component(fn: Node, nodes: _Nodes) -> bool:
    if fn.type not in FUNCTION_TYPES:
        return False
    name = component_name(fn)
    return bool(name) and name[0].isupper() and _returns_jsx(fn, nodes)


def find_components(nodes: list[Node]) -> list[ComponentInfo]:
    """``nodes`` holds the file's ``COMPONENT_NODES`` in source order, parents before children."""
    listed = _Nodes(nodes)
    types = _type_declarations(nodes)
    components = [n for n in nodes if _is_component(n, listed)]
    ids = {n.id for n in components}
    found = [_measure(n, types, listed, ids) for n in components]
    # On a tie the later one on the line goes first, and an outer one before the one it holds.
    found.sort(key=lambda c: (c.start_line, c.end_line, -c.node.end_byte, c.node.start_byte))
    return found


# --- measurement -----------------------------------------------------------


def _callee_name(call: Node) -> str:
    fn = call.child_by_field_name("function")
    if fn is None:
        return ""
    if fn.type == "member_expression":  # React.useState
        return _text(fn.child_by_field_name("property"))
    return _text(fn) if fn.type == "identifier" else ""


def _attribute_name(attr: Node) -> str:
    for child in attr.children:
        if child.type in {"property_identifier", "jsx_identifier", "identifier", "jsx_namespace_name"}:
            return _text(child)
    return ""


def _is_inline_handler(attr: Node) -> bool:
    name = _attribute_name(attr)
    if not name.startswith("on"):
        return False
    for child in attr.children:
        if child.type == "jsx_expression":
            return any(c.type in {"arrow_function", "function_expression"} for c in child.children)
    return False


def _tag_name(element: Node) -> str:
    if element.type == "jsx_element":
        opening = element.child_by_field_name("open_tag")
        return _text(opening.child_by_field_name("name")) if opening is not None else ""
    if element.type == "jsx_self_closing_element":
        return _text(element.child_by_field_name("name"))
    return ""


def _unwrap(node: Node | None) -> Node | None:
    while node is not None and node.type == "parenthesized_expression":
        node = node.named_children[0] if node.named_children else None
    return node


def _jsx_conditional_note(node: Node) -> str | None:
    """A note when ``node`` is a conditional that picks what renders."""
    if node.type == "ternary_expression":
        operands = [node.child_by_field_name("consequence"), node.child_by_field_name("alternative")]
        note = "?:"
    elif node.type == "binary_expression":
        op = _text(node.child_by_field_name("operator"))
        if op not in {"&&", "||", "??"}:
            return None
        operands = [node.child_by_field_name("right")]
        note = op
    else:
        return None
    if any((o := _unwrap(op_node)) is not None and o.type in JSX_ELEMENT_TYPES for op_node in operands):
        return note
    parent = node.parent
    # `{cond && "text"}` as a JSX child (not an attribute value).
    if parent is not None and parent.type == "jsx_expression" and parent.parent is not None and parent.parent.type in {"jsx_element", "jsx_fragment"}:
        return note
    return None


def _measure(fn: Node, types: dict[str, Node], nodes: _Nodes, components: set[int]) -> ComponentInfo:
    info = ComponentInfo(
        name=component_name(fn),
        node=fn,
        start_line=fn.start_point.row + 1,
        end_line=fn.end_point.row + 1,
    )
    info.loc = info.end_line - info.start_line + 1
    info.marks.append(("component_loc", fn, f"{info.name}: {info.loc} lines"))

    deepest: tuple[int, Node | None] = (0, None)
    open_jsx: list[int] = []  # end byte of each JSX element around the current node
    is_nested = lambda n: n.id in components  # noqa: E731
    for n in nodes.inside(fn, is_nested):
        if is_nested(n):
            continue
        while open_jsx and open_jsx[-1] <= n.start_byte:
            open_jsx.pop()
        t = n.type
        if t in JSX_ELEMENT_TYPES:
            open_jsx.append(n.end_byte)
            depth = len(open_jsx)
            if depth > deepest[0]:
                deepest = (depth, n)
            if _tag_name(n) in _CONDITIONAL_TAGS:
                info.jsx_conditional_count += 1
                info.marks.append(("component_jsx_conditional_count", n, f"<{_tag_name(n)}>"))
        elif t == "call_expression":
            callee = _callee_name(n)
            if _HOOK_RE.match(callee) and callee not in _NOT_HOOKS:
                info.hook_count += 1
                info.marks.append(("component_hook_count", n, callee))
                if callee in EFFECTS:
                    info.effect_count += 1
                    info.marks.append(("component_effect_count", n, callee))
        elif t == "jsx_attribute":
            if _is_inline_handler(n):
                info.inline_handler_count += 1
                info.marks.append(("component_inline_handler_count", n, _attribute_name(n)))
        else:
            note = _jsx_conditional_note(n)
            if note:
                info.jsx_conditional_count += 1
                info.marks.append(("component_jsx_conditional_count", n, note))

    info.jsx_depth = deepest[0]
    if deepest[1] is not None:
        info.marks.append(("component_jsx_depth", deepest[1], f"depth {deepest[0]}"))

    info.prop_count, prop_node = _declared_props(fn, types)
    if prop_node is not None and info.prop_count:
        info.marks.append(("component_prop_count", prop_node, f"{info.prop_count} prop{'s' if info.prop_count != 1 else ''}"))
    return info


# --- declared props ----------------------------------------------------------


def _type_declarations(nodes: list[Node]) -> dict[str, Node]:
    """Interfaces and type aliases declared anywhere in the file, by name. The last one of a name counts."""
    declared = [n for n in nodes if n.type in {"interface_declaration", "type_alias_declaration"}]
    declared.sort(key=lambda n: (n.end_byte, -n.start_byte))
    return {name: n for n in declared if (name := _text(n.child_by_field_name("name")))}


def _type_members(type_node: Node | None, types: dict[str, Node], depth: int = 0) -> int | None:
    """Members of an object-like type, or None when it doesn't resolve here."""
    if type_node is None or depth > _TYPE_DEPTH:
        return None
    t = type_node.type
    if t == "type_annotation":
        return _type_members(type_node.named_children[0] if type_node.named_children else None, types, depth)
    if t in {"object_type", "interface_body"}:
        return sum(1 for c in type_node.named_children if c.type in {"property_signature", "method_signature"})
    if t == "parenthesized_type":
        return _type_members(type_node.named_children[0] if type_node.named_children else None, types, depth + 1)
    if t == "intersection_type":
        parts = [_type_members(c, types, depth + 1) for c in type_node.named_children]
        known = [p for p in parts if p is not None]
        return sum(known) if known else None
    if t == "type_identifier":
        decl = types.get(_text(type_node))
        if decl is None:
            return None
        if decl.type == "interface_declaration":
            own = _type_members(decl.child_by_field_name("body"), types, depth + 1) or 0
            for clause in decl.named_children:
                if clause.type == "extends_type_clause":
                    for parent in clause.named_children:
                        own += _type_members(parent, types, depth + 1) or 0
            return own
        return _type_members(decl.child_by_field_name("value"), types, depth + 1)
    if t == "generic_type":
        # Props wrappers (`ParentProps<{...}>`, `PropsWithChildren<P>`): count the argument.
        args = type_node.child_by_field_name("type_arguments")
        if args is None:
            args = next((c for c in type_node.named_children if c.type == "type_arguments"), None)
        if args is not None and args.named_children:
            return _type_members(args.named_children[0], types, depth + 1)
        return _type_members(type_node.child_by_field_name("name"), types, depth + 1)
    return None


def _declarator_type(fn: Node) -> Node | None:
    """`const Card: FC<Props> = ...` → `Props`; also `Component<Props>` in Solid."""
    current = fn
    for _ in range(_WRAPPER_DEPTH):
        parent = current.parent
        if parent is None:
            return None
        if parent.type == "variable_declarator":
            annotation = parent.child_by_field_name("type")
            if annotation is None:
                return None
            inner = annotation.named_children[0] if annotation.named_children else None
            if inner is not None and inner.type == "generic_type":
                args = next((c for c in inner.named_children if c.type == "type_arguments"), None)
                if args is not None and args.named_children:
                    return args.named_children[0]
            return None
        current = parent
    return None


_MEMBER_READS = Query(Language(tree_sitter_typescript.language_tsx()), "(member_expression object: (identifier) @object property: (_) @property)")


def _declared_props(fn: Node, types: dict[str, Node]) -> tuple[int, Node | None]:
    params = fn.child_by_field_name("parameters")
    if params is None:
        # `props => ...` arrow with one bare parameter.
        single = fn.child_by_field_name("parameter")
        if single is None:
            return 0, None
        param, pattern, annotation = single, single, None
    else:
        named = [c for c in params.named_children if c.type != "comment"]
        if not named:
            return 0, None
        param = named[0]
        pattern = param.child_by_field_name("pattern") or param
        annotation = param.child_by_field_name("type")

    members = _type_members(annotation, types) if annotation is not None else None
    if members is None:
        declared = _declarator_type(fn)
        members = _type_members(declared, types) if declared is not None else None
    if members is not None:
        return members, param

    if pattern.type == "object_pattern":
        keys = [c for c in pattern.named_children if c.type in {
            "shorthand_property_identifier_pattern", "pair_pattern", "object_assignment_pattern",
        }]
        return len(keys), param

    if pattern.type == "identifier":
        name = _text(pattern)
        body = fn.child_by_field_name("body")
        seen = set()
        for _, read in QueryCursor(_MEMBER_READS).matches(body) if body is not None else ():
            obj = read["object"][0]
            if _text(obj) == name and obj.parent != body:  # `props => props.x` is the body itself
                seen.add(_text(read["property"][0]))
        return len(seen), param
    return 0, param
