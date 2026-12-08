"""
``srcly mutate --at <file>:<symbol> -- <test command>``: a mutation pass on one function.

The one place srcly runs a test command (R15's exception, ``docs/mutation.md``). A person or an
agent starts it on one symbol; no scan, finding, ``explain`` or ranking ever runs it.

- ``mutants``: mutants from the branch markers inside the symbol, and the control.
- ``run``: the scratch copy, the run loop, the outcomes and the report.
- ``runners``: the cold runner (any command) and the warm Vitest and pytest adapters.
"""
