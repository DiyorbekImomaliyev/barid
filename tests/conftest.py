"""Suite-wide test environment.

CLI output goes through Rich, which wraps at the terminal width and emits colour when it
detects CI. Assertions on CLI text would then depend on where the tests run (they pass
in a wide local terminal and fail on an 80-column runner). Pin a wide, colourless,
deterministic environment before any CLI module creates its console at import time.
"""

from __future__ import annotations

import os

os.environ["COLUMNS"] = "200"
os.environ["NO_COLOR"] = "1"
os.environ["TERM"] = "dumb"
os.environ.pop("FORCE_COLOR", None)
os.environ["DO_NOT_TRACK"] = "1"
os.environ["RELATE_AGENT_MODE"] = "0"
