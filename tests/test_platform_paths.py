"""Default Mixed In Key database path discovery."""

from __future__ import annotations

from pathlib import Path

from mik_to_rekordbox import platform_paths


def test_macos_candidates_prefer_mik12(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(platform_paths.sys, "platform", "darwin")
    monkeypatch.setattr(platform_paths.Path, "home", classmethod(lambda cls: tmp_path))

    mik12 = tmp_path / "Library/MixedInKey/MIK12/store.mik12db"
    mik11 = tmp_path / "Library/Application Support/Mixedinkey/Collection11.mikdb"
    mik12.parent.mkdir(parents=True)
    mik11.parent.mkdir(parents=True)
    mik12.write_bytes(b"")
    mik11.write_bytes(b"")

    candidates = platform_paths.mik_db_candidates()
    assert candidates[0] == mik12
    assert mik11 in candidates
    assert platform_paths.default_mik_db() == mik12


def test_macos_falls_back_to_mik11(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(platform_paths.sys, "platform", "darwin")
    monkeypatch.setattr(platform_paths.Path, "home", classmethod(lambda cls: tmp_path))

    mik11 = tmp_path / "Library/Application Support/Mixedinkey/Collection11.mikdb"
    mik11.parent.mkdir(parents=True)
    mik11.write_bytes(b"")

    assert platform_paths.default_mik_db() == mik11
