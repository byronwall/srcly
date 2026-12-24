"""The ``srcly`` command.

A scan's worker processes import the command's own module again (``multiprocessing`` does that to find
``__main__``). ``app.run`` takes about 0.7 s to import, in every worker, so it is imported only here.
"""


def main() -> None:
    from app.run import main as run

    run()
