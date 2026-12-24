"""Entry point for the packaged Windows app (Faraday.exe)."""

import sys

from faraday import process_guard

if __name__ == "__main__":
    process_guard.protect()  # before anything else is loaded
    from faraday.qt.app import main
    sys.exit(main())
