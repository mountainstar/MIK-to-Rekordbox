"""Default filesystem locations for MIK and Rekordbox on each OS."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_MIK11_DB_NAME = "Collection11.mikdb"
_MIK12_DB_NAME = "store.mik12db"


def rekordbox_documents_dir() -> Path:
    return Path.home() / "Documents" / "rekordbox"


def default_rekordbox_xml() -> Path:
    return rekordbox_documents_dir() / "rekordbox.xml"


def default_output_xml() -> Path:
    return rekordbox_documents_dir() / "rekordbox_mik_sync.xml"


def _dedupe(paths: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def _mik12_candidates() -> list[Path]:
    home = Path.home()
    candidates: list[Path] = []

    if sys.platform == "darwin":
        candidates.append(home / "Library/MixedInKey/MIK12" / _MIK12_DB_NAME)
        mik_root = home / "Library/MixedInKey"
        if mik_root.is_dir():
            candidates.extend(sorted(mik_root.glob(f"MIK*/{_MIK12_DB_NAME}")))
    elif sys.platform == "win32":
        for env in ("LOCALAPPDATA", "APPDATA"):
            base = os.environ.get(env)
            if not base:
                continue
            root = Path(base)
            candidates.extend(
                [
                    root / "MixedInKey" / "MIK12" / _MIK12_DB_NAME,
                    root / "Mixedinkey" / "MIK12" / _MIK12_DB_NAME,
                    root / "Mixed In Key" / "MIK12" / _MIK12_DB_NAME,
                    root / "Mixed In Key 12" / _MIK12_DB_NAME,
                ]
            )
            mixed = root / "MixedInKey"
            if mixed.is_dir():
                candidates.extend(sorted(mixed.glob(f"MIK*/{_MIK12_DB_NAME}")))
    else:
        candidates.append(home / ".local/share/MixedInKey/MIK12" / _MIK12_DB_NAME)

    return _dedupe(candidates)


def _mik11_candidates() -> list[Path]:
    home = Path.home()
    candidates: list[Path] = []

    if sys.platform == "darwin":
        candidates.append(
            home / "Library/Application Support/Mixedinkey" / _MIK11_DB_NAME
        )
    elif sys.platform == "win32":
        for env in ("LOCALAPPDATA", "APPDATA"):
            base = os.environ.get(env)
            if not base:
                continue
            root = Path(base)
            candidates.extend(
                [
                    root / "Mixedinkey" / _MIK11_DB_NAME,
                    root / "Mixed In Key" / "Mixed In Key" / _MIK11_DB_NAME,
                    root / "Mixed In Key" / _MIK11_DB_NAME,
                ]
            )
    else:
        candidates.append(home / ".local/share/Mixedinkey" / _MIK11_DB_NAME)

    return _dedupe(candidates)


def mik_db_candidates() -> list[Path]:
    """Search MIK 12 first, then MIK 11, so a current install wins."""
    return _dedupe(_mik12_candidates() + _mik11_candidates())


def default_mik_db() -> Path:
    for path in mik_db_candidates():
        if path.exists():
            return path
    candidates = mik_db_candidates()
    return candidates[0] if candidates else Path(_MIK12_DB_NAME)


def rekordbox_quit_hint() -> str:
    if sys.platform == "win32":
        return "fully quit Rekordbox (close the app)"
    return "quit Rekordbox (Cmd+Q)"


# Import-time default for argparse / MikReader signatures (same pattern as before).
DEFAULT_MIK_DB = default_mik_db()
