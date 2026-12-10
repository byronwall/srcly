# Found: area and units import each other when they load. report.py is not in the cycle: it imports area inside a function.
from shapes.report import report
from shapes.units import scale


def area(w: float, h: float) -> float:
    return scale(w * h)


def summary() -> str:
    return report()
