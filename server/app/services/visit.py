"""Visit only the tree-sitter nodes an analyzer counts.

Most nodes of a parse tree are punctuation and identifiers. Walking the tree in Python makes an object
for each, which was most of a scan's CPU time. A query lets tree-sitter's C code do the walk and hand
back the few nodes whose type the analyzer looks at.
"""

from typing import Iterable, List

from tree_sitter import Language, Node, Query, QueryCursor


def visit_query(language: Language, types: Iterable[str]) -> Query:
    """Matches every node whose type is in ``types``, keyword tokens (``any``, ``object``) included."""
    kinds = {(language.node_kind_for_id(i), language.node_kind_is_named(i)) for i in range(language.node_kind_count) if language.node_kind_is_visible(i)}
    wanted = frozenset(types)
    patterns = sorted(f"({kind})" if named else f'"{kind}"' for kind, named in kinds if kind in wanted)
    return Query(language, f"[{' '.join(patterns)}] @node")


def visited_nodes(root: Node, query: Query) -> List[Node]:
    """The nodes below ``root`` that ``query`` matches, parents before children, in source order."""
    # ``matches`` keeps source order; ``captures`` does not.
    return [found['node'][0] for _, found in QueryCursor(query).matches(root)]


def grammar_words(language: Language) -> frozenset[str]:
    """The language's keywords: words that can start or join code when another word follows (`async function`, `x as T`)."""
    return frozenset(
        kind for i in range(language.node_kind_count)
        if not language.node_kind_is_named(i) and (kind := language.node_kind_for_id(i)).isidentifier()
    )
