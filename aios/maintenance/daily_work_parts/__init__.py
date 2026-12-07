"""GAGOS's daily work, in parts under its own file bound (2026-12-07).

``aios/maintenance/daily_work.py`` is the switchboard: it re-exports every name
here, and tests monkeypatch names on it. So a part reaches a name defined
elsewhere in the module, or one the tests replace, through it at call time
(``_dw.<name>``), and imports directly only what it needs at import time.
``DailyLedger`` is the union of the four ``ledger_*`` parts' classes.
"""

# The switchboard first: a part imported on its own would otherwise load before
# the module that re-exports it, and import it half-made.
from aios.maintenance import daily_work  # noqa: F401, E402
