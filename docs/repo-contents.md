# Repository Contents Guide

This document defines what should be committed for Faraday releases.

## Include in the repository

Commit the application source directory `faraday/` (including the vendored Lucide icons, IBM Plex fonts and EFF wordlist), the tests in `tests/` (including the throwaway vaults in `tests/fixtures/`, written by 1.0.0, 2.0.0 and 3.0, whose password is published in the tests), the build files in `packaging/`, the test workflow in `.github/workflows/`, the top-level docs (`README.md`, `SECURITY.md`, `CHANGELOG.md`, `LICENSE.txt`), the `docs/` folder (index, vault format, credits, this guide and `docs/screenshots/`), the asset directory `assets/`, and the project files `setup.py`, `requirements.txt`, `requirements-dev.txt`, `pytest.ini`, `dependencies.bat`, and `faraday.ps1`.

## Do not include in the repository

Do not commit generated or local-only content such as `__pycache__/`, `*.pyc`, `*.pyo`, `*.egg-info/`, `build/`, `dist/`, `vaults/`, `*.vault`, `*.vault.tmp`, `*.vault.attachments/`, `*.vault.backups/`, `*.vault.lock`, `*.faraday` archives, `.faraday_vault_history.json`, `.pytest_cache/`, `promo/`, `.vscode/`, `.idea/`, `.DS_Store`, and `Thumbs.db`.

`docs/ideas.md` is private planning content. It is not tracked and stays local.

## Pre-release check

Before publishing, verify that only source code, release docs, scripts, and required assets are staged, and that local vault data or build artifacts are excluded.

