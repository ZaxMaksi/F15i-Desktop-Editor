"""Application entry point for MOOER F15i Desktop Editor."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from .main_window import DARK_THEME_QSS, MainWindow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MOOER F15i Desktop Editor")
    parser.add_argument(
        "--no-autoconnect",
        action="store_true",
        help="Start UI without automatically connecting to F15i",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Connect to built-in offline MockF15i emulator instead of physical hardware",
    )
    args, qt_args = parser.parse_known_args(argv)

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("MOOER F15i Desktop Editor")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_THEME_QSS)

    win = MainWindow(auto_connect=not args.no_autoconnect, demo_mode=args.demo)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
