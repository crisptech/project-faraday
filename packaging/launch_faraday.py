"""Entry point for the packaged Windows app (Faraday.exe)."""

import sys

from faraday import process_guard

if __name__ == "__main__":
    process_guard.protect()  # before anything else is loaded
    if sys.argv[1:2] == ["--secure-prompt"]:  # started by faraday.secure_desktop
        from faraday.qt.secure_prompt import main as prompt_main
        sys.exit(prompt_main(sys.argv[2:]))
    from faraday.qt.app import main
    sys.exit(main())
