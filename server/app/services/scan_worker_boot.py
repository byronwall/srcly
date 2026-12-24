"""
What a scan worker needs, imported once in the fork server so every worker starts with it loaded.

Only ``scan_workers`` names this module (as the fork server's preload). Nothing else should import it.
"""

import gc

from app.services import analysis

analysis.load_analyzers()

# Workers are forked from here. Frozen objects are skipped by their collector, and their pages stay shared.
gc.freeze()
