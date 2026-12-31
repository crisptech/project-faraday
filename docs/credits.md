# Credits

## Desktop app (PySide6)

The Qt GUI bundles SVG icons from **Lucide** v0.460.0 (https://lucide.dev), ISC License.
They live in `faraday/qt/resources/icons/lucide/` with the license text in
`LICENSE-lucide.txt`. Icons are recoloured at runtime to match the theme.

The typefaces are **IBM Plex Sans** and **IBM Plex Mono** (https://github.com/IBM/plex),
SIL Open Font License 1.1. They live in `faraday/qt/resources/fonts/` with the license text in
`LICENSE-IBM-Plex.txt`.

Windows Hello is reached through **PyWinRT** (`winrt-Windows.Security.Credentials`), MIT License.

QR codes are read by **zxing-cpp** (https://github.com/zxing-cpp/zxing-cpp), Apache License 2.0.

The app icon, a wire mesh around a solid core, is drawn in code (`faraday/qt/icons.py`, `brand_pixmap`).

## Passphrase wordlist

`faraday/generator/eff_large_wordlist.txt` is the EFF Large Wordlist, CC BY 3.0 US
(see `faraday/generator/WORDLIST_ATTRIBUTION.md`).
