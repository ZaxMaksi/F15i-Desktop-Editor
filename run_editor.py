"""Convenience launcher for MOOER F15i Desktop Editor."""

from pathlib import Path
import sys

SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from f15i_app.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
