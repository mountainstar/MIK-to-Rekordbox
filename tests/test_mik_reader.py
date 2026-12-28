"""Tests for Mixed In Key 11 and 12 database readers."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mik_to_rekordbox.mik_reader import MikReader
from mik_to_rekordbox.paths import normalize_path


def _mik_nocase(left: str | None, right: str | None) -> int:
    a = (left or "").casefold()
    b = (right or "").casefold()
    return (a > b) - (a < b)


def _write_mik12_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.create_collation("MIK_NOCASE", _mik_nocase)
    conn.executescript(
        """
        CREATE TABLE collections (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            parent_id INTEGER,
            is_folder INTEGER NOT NULL DEFAULT 0,
            is_library INTEGER NOT NULL DEFAULT 0,
            emoji TEXT
        );
        CREATE TABLE songs (
            id INTEGER PRIMARY KEY,
            name TEXT,
            artist TEXT,
            album TEXT,
            genre TEXT,
            key TEXT,
            tempo REAL,
            bitrate INTEGER,
            sample_rate INTEGER,
            file_path TEXT,
            mac_bookmark BLOB
        );
        CREATE TABLE collection_songs (
            collection_id INTEGER NOT NULL,
            song_id INTEGER NOT NULL,
            sequence INTEGER,
            PRIMARY KEY (collection_id, song_id)
        );
        CREATE TABLE cue_points (
            id INTEGER PRIMARY KEY,
            song_id INTEGER NOT NULL,
            time REAL NOT NULL,
            name TEXT,
            energy_level INTEGER
        );
        CREATE INDEX idx_songs_name_nocase ON songs(name COLLATE MIK_NOCASE);
        """
    )
    conn.execute(
        "INSERT INTO collections (id, name, is_folder, is_library) VALUES (1, 'Library', 0, 1)"
    )
    conn.execute(
        "INSERT INTO collections (id, name, is_folder, is_library) VALUES (2, 'Warmup', 0, 0)"
    )
    conn.execute(
        "INSERT INTO collections (id, name, is_folder, is_library) VALUES (3, 'Crates', 1, 0)"
    )
    conn.execute(
        """
        INSERT INTO songs (id, name, artist, album, genre, key, tempo, bitrate, sample_rate, file_path)
        VALUES
            (10, 'Second', 'Artist B', 'Album B', 'House', '8A', 124.0, 320000, 44100, '/Music/b.mp3'),
            (11, 'First', 'Artist A', 'Album A', 'Techno', '9A', 128.0, 320000, 44100, '/Music/a.flac')
        """
    )
    conn.execute(
        "INSERT INTO collection_songs (collection_id, song_id, sequence) VALUES (1, 10, 1), (1, 11, 2)"
    )
    conn.execute(
        "INSERT INTO collection_songs (collection_id, song_id, sequence) VALUES (2, 11, 1), (2, 10, 2)"
    )
    conn.execute(
        "INSERT INTO cue_points (song_id, time, name, energy_level) VALUES (11, 12.5, NULL, 6)"
    )
    conn.commit()
    conn.close()


def _write_mik11_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE ZCOLLECTION (
            Z_PK INTEGER PRIMARY KEY,
            ZNAME TEXT,
            ZISFOLDER INTEGER,
            ZPARENTCOLLECTION INTEGER,
            ZEMOJI TEXT
        );
        CREATE TABLE ZSONG (
            Z_PK INTEGER PRIMARY KEY,
            ZBOOKMARKDATA BLOB,
            ZNAME TEXT,
            ZARTIST TEXT,
            ZALBUM TEXT,
            ZGENRE TEXT,
            ZKEY TEXT,
            ZTAGKEY TEXT,
            ZTEMPO REAL,
            ZBITRATE INTEGER,
            ZSAMPLERATE INTEGER
        );
        CREATE TABLE Z_1SONGS (
            Z_1COLLECTIONS INTEGER,
            Z_5SONGS INTEGER,
            Z_FOK_5SONGS INTEGER
        );
        CREATE TABLE ZCUEPOINT (
            ZSONG INTEGER,
            ZTIME REAL,
            ZENERGYLEVEL INTEGER,
            ZNAME TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO ZCOLLECTION (Z_PK, ZNAME, ZISFOLDER) VALUES (1, 'Library', 0)"
    )
    conn.execute(
        "INSERT INTO ZCOLLECTION (Z_PK, ZNAME, ZISFOLDER) VALUES (2, 'Peak', 0)"
    )
    conn.execute(
        """
        INSERT INTO ZSONG (
            Z_PK, ZBOOKMARKDATA, ZNAME, ZARTIST, ZALBUM, ZGENRE, ZKEY, ZTEMPO, ZBITRATE, ZSAMPLERATE
        ) VALUES (5, ?, 'Track', 'DJ', 'LP', 'House', '5A', 122.0, 320000, 44100)
        """,
        (b"bookmark /Users/dj/Music/peak.mp3 end",),
    )
    conn.execute(
        "INSERT INTO Z_1SONGS (Z_1COLLECTIONS, Z_5SONGS, Z_FOK_5SONGS) VALUES (2, 5, 1)"
    )
    conn.execute(
        "INSERT INTO ZCUEPOINT (ZSONG, ZTIME, ZENERGYLEVEL, ZNAME) VALUES (5, 8.0, 7, 'Drop')"
    )
    conn.commit()
    conn.close()


def test_mik12_lists_playlists_and_skips_library(tmp_path: Path) -> None:
    db = tmp_path / "store.mik12db"
    _write_mik12_db(db)
    reader = MikReader(db)
    names = [p.name for p in reader.list_playlists()]
    assert names == ["Warmup"]
    folders = [p.name for p in reader.list_playlists(include_folders=True) if p.is_folder]
    assert folders == ["Crates"]


def test_mik12_preserves_playlist_order_and_cues(tmp_path: Path) -> None:
    db = tmp_path / "store.mik12db"
    _write_mik12_db(db)
    tracks = MikReader(db).get_playlist_tracks("Warmup")
    assert tracks.paths == [
        normalize_path("/Music/a.flac"),
        normalize_path("/Music/b.mp3"),
    ]
    first = tracks.metadata[normalize_path("/Music/a.flac")]
    assert first.title == "First"
    assert first.key == "9A"
    assert first.bpm == 128.0
    cues = tracks.cues[normalize_path("/Music/a.flac")]
    assert len(cues) == 1
    assert cues[0].time_sec == 12.5
    assert cues[0].energy_level == 6


def test_mik12_reads_wal_database(tmp_path: Path) -> None:
    db = tmp_path / "store.mik12db"
    _write_mik12_db(db)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("INSERT INTO collections (id, name, is_folder, is_library) VALUES (4, 'Peak', 0, 0)")
    conn.commit()
    conn.close()

    names = [p.name for p in MikReader(db).list_playlists()]
    assert names == ["Peak", "Warmup"]


def test_mik11_reader_still_works(tmp_path: Path) -> None:
    db = tmp_path / "Collection11.mikdb"
    _write_mik11_db(db)
    reader = MikReader(db)
    assert [p.name for p in reader.list_playlists()] == ["Peak"]
    tracks = reader.get_playlist_tracks("Peak")
    assert tracks.paths == [normalize_path("/Users/dj/Music/peak.mp3")]
    cues = tracks.cues[normalize_path("/Users/dj/Music/peak.mp3")]
    assert cues[0].energy_level == 7
    assert cues[0].name == "Drop"
