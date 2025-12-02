"""
Application entrypoint for F1 Race Viewer.

This module creates a Qt application, sets up the main window,
and starts the event loop.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication

from .ui.main_window import MainWindow


def configure_fastf1_cache() -> None:
    """Configure FastF1 cache directory under the project root."""
    try:
        import fastf1  # type: ignore
    except ImportError:
        return

    cache_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "cache")
    os.makedirs(cache_dir, exist_ok=True)
    fastf1.Cache.enable_cache(cache_dir)


def _install_excepthook() -> None:
    """Install a global exception hook that logs uncaught exceptions.

    This helps diagnose crashes that happen inside the Qt event loop,
    which otherwise may only show a generic error dialog.
    """
    orig_hook = sys.excepthook

    def hook(exctype, value, tb):
        import traceback
        from datetime import datetime

        msg = "".join(traceback.format_exception(exctype, value, tb))
        timestamp = datetime.utcnow().isoformat()
        log_entry = f"[{timestamp}] Unhandled exception:\n{msg}\n"

        try:
            log_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "error.log"
            )
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(log_entry)
        except Exception:
            pass

        try:
            print(log_entry, file=sys.stderr)
        except Exception:
            pass

        # Delegate to the original hook so default behavior still applies
        orig_hook(exctype, value, tb)

    sys.excepthook = hook


def main() -> int:
    """Run the F1 Race Viewer application.

    Returns
    -------
    int
        Exit code for the process.
    """
    configure_fastf1_cache()

    _install_excepthook()

    app = QApplication(sys.argv)
    app.setApplicationName("F1 Race Viewer")

    window = MainWindow()
    window.show()

    # Ensure background threads are shut down even on Ctrl+C / normal quit
    try:
        app.aboutToQuit.connect(window._loader.shutdown)  # type: ignore[attr-defined]
    except Exception:
        # Best-effort; window closeEvent also performs shutdown
        pass

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())


