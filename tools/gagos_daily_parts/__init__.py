"""GAGOS's daily pipeline, in parts under its own file bound.

``tools/gagos_daily.py`` is the switchboard: it re-exports every name here, and
tests monkeypatch names on it. So a part reaches a name defined elsewhere in
the pipeline, or one the tests replace, through it at call time
(``_g.<name>``), and imports directly only what it needs at import time.
"""

# The switchboard first: a part imported on its own would otherwise load before
# the module that re-exports it, and import it half-made.
from tools import gagos_daily  # noqa: F401, E402
