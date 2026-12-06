from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    from streamlit.web import cli

    app_path = Path(__file__).with_name("ui_app.py")
    sys.argv = ["streamlit", "run", str(app_path), "--server.headless=true"]
    raise SystemExit(cli.main())
