import os
import tempfile
from pathlib import Path

os.environ.setdefault("PAYOUT_MATCH_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
