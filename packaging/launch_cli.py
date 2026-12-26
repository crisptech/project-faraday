"""Entry point for the packaged command line (faraday-cli.exe)."""

import sys

from faraday import process_guard

if __name__ == "__main__":
    process_guard.protect()  # before anything else is loaded
    if sys.argv[1:2] == ["--secure-watchdog"]:  # started by faraday.secure_desktop
        from faraday.secure_desktop import watchdog
        sys.exit(watchdog(sys.argv[2:]))
    if sys.platform == "win32":
        import ctypes
        # Setup looks for this name (AppMutex) and asks to close Faraday first. It cannot close a protected program.
        ctypes.windll.kernel32.CreateMutexW(None, False, "PureTech.Faraday")
    from faraday.cli import main
    sys.exit(main())
