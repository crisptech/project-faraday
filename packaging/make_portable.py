"""Zip a built Faraday folder as the portable edition: make_portable.py <app folder> <zip>."""

import os
import sys
import zipfile

NOTE = """This file makes Faraday portable: settings, the PIN and the access log are kept
in the "data" folder next to Faraday.exe instead of in your Windows profile.
Delete this file to use the normal place. Your vaults stay wherever you save them.
"""


def main(app: str, dest: str) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for folder, _dirs, files in os.walk(app):
            for name in files:
                path = os.path.join(folder, name)
                z.write(path, os.path.join("Faraday", os.path.relpath(path, app)))
        z.writestr("Faraday/portable.txt", NOTE.replace("\n", "\r\n"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
