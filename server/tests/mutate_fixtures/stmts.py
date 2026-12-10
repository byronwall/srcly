# The statement and literal operators (tests/test_mutate.py lists the mutants each line must give).
import re

_BARE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*")
_LIMIT = 3
_UNUSED = "never read"


async def save(store, key, items, log, span):
    """Doc."""
    log.info("saving %s", key)
    span.outcome = "started"
    if key is None:
        raise ValueError("no key")
    await store.flush()
    fresh = await store.read(key)
    store.write(key, items, overwrite=True, timeout=30)
    try:
        store.commit()
    except KeyError:
        store.rollback()
        raise
    except OSError:
        log.warning("ignored")
    if not _BARE.fullmatch(key) or len(items) > _LIMIT:
        return "bad"
    return any(i.ok for i in items) and fresh != "" and key not in store
