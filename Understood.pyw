"""Double-click to start Understood without a console window."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from understood.__main__ import main  # noqa: E402

main()
