# A key made only of constants picks what is read: it is no origin of the
# value. A key with a name in it keeps the name, and a `Literal` type is made
# of its constants.
from typing import Literal

Mode = Literal["on", "off"]


def picks(rows, table):
    return [
        rows[1],
        rows[-1],
        rows[1:3],
        rows[::-1],
        table[0, "a"],
        table[["a", "b"]],
    ]


def chosen(rows, i: int) -> object:
    return rows[i]


def windowed(rows, i: int) -> object:
    return rows[i:-1]


Forward = Literal["forward"]
