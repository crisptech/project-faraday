"""Entry point for the packaged command line (faraday-cli.exe)."""

import sys

from faraday.cli import main

if __name__ == "__main__":
    sys.exit(main())
