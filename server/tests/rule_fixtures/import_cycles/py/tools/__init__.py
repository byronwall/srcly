# Found: paint.py's `from tools import brush_size` runs this file first, and this file imports paint.py.
from tools.brush import brush_size
from tools.paint import paint

__all__ = ["brush_size", "paint"]
