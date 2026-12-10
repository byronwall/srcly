# Found: `from kit import beta` loads beta.py (the package's __init__ does not), and beta.py imports alpha.py back.
from kit import beta

X = 1


def total() -> int:
    return beta.Y + X
