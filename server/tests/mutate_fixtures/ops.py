# Every srcly mutate operator, once (tests/test_mutate.py lists the mutants it must give).
def pick(a, b, flag, xs):
    """Doc."""
    if a < 0:
        return -1
    if a >= b and flag:
        return a
    else:
        xs.append(a)
    while b > a:
        b -= 1
    for x in xs:
        a += x

    def nested():
        if a:
            return 1
        return 0

    return (flag or a == b) + nested()
