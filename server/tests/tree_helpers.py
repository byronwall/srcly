"""Tree nodes as a scan writes them, for tests that read them as models."""

from app.models import Node
from app.services import analysis, tree_json

analysis._tree_layout()  # sets up ``tree_json``, as a scan does


def serialize_tree(tree: Node) -> bytes:
    """The oracle for ``tree_json``: a tree exactly as FastAPI encodes it for ``response_model=Node``."""
    return tree.model_dump_json(by_alias=True).encode()


def file_node(path: str, language: str, file_info) -> Node:
    """The node a scan writes for an analyzer's result."""
    text, _ = tree_json.write_file(path.rsplit("/", 1)[-1], path, language, file_info, 0.0, 0)
    return Node.model_validate_json(text)
