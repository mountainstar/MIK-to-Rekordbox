"""Read playlists and track order from Mixed In Key's Collection database."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .paths import extract_mik_path, normalize_path
from .platform_paths import DEFAULT_MIK_DB


@dataclass(frozen=True)
class MikPlaylist:
    id: int
    name: str
    is_folder: bool
    parent_id: int | None
    emoji: str | None


@dataclass(frozen=True)
class MikCue:
    time_sec: float
    energy_level: int | None = None
    name: str | None = None


@dataclass(frozen=True)
class MikTrackMeta:
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    genre: str | None = None
    key: str | None = None
    bpm: float | None = None
    bitrate: int | None = None
    sample_rate: int | None = None


@dataclass(frozen=True)
class MikPlaylistTracks:
    playlist: MikPlaylist
    paths: list[str]
    metadata: dict[str, MikTrackMeta] = field(default_factory=dict)
    cues: dict[str, list[MikCue]] = field(default_factory=dict)


def _mik_nocase(left: str | None, right: str | None) -> int:
    """SQLite collation used by Mixed In Key 12 indexes."""
    a = (left or "").casefold()
    b = (right or "").casefold()
    return (a > b) - (a < b)


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    return {row[0] for row in rows}


def _detect_schema(conn: sqlite3.Connection) -> str:
    tables = _table_names(conn)
    if {"songs", "collections", "collection_songs"} <= tables:
        return "mik12"
    if {"ZSONG", "ZCOLLECTION"} <= tables:
        return "mik11"
    raise ValueError(
        "Unrecognized Mixed In Key database schema. "
        "Expected MIK 12 (songs/collections) or MIK 11 (ZSONG/ZCOLLECTION)."
    )


def _snapshot_mik_db(src: Path) -> tuple[tempfile.TemporaryDirectory[str], Path]:
    """Copy the live store so SQLite can read it without writing beside MIK's file."""
    tmp = tempfile.TemporaryDirectory(prefix="mik-db-")
    dest = Path(tmp.name) / src.name
    shutil.copy2(src, dest)
    wal = Path(str(src) + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        shutil.copy2(wal, Path(str(dest) + "-wal"))
    return tmp, dest


class MikReader:
    def __init__(self, db_path: Path | str = DEFAULT_MIK_DB) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            raise FileNotFoundError(f"Mixed In Key database not found: {self.db_path}")
        self._snapshot: tempfile.TemporaryDirectory[str] | None = None
        self._snapshot_path: Path | None = None

    def _ensure_snapshot(self) -> Path:
        if self._snapshot_path is None:
            self._snapshot, self._snapshot_path = _snapshot_mik_db(self.db_path)
        return self._snapshot_path

    def _connect(self) -> sqlite3.Connection:
        # Read a private copy: MIK's WAL store may refuse a read-only open when
        # SQLite cannot create the -shm file next to the live database.
        path = self._ensure_snapshot()
        conn = sqlite3.connect(path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.create_collation("MIK_NOCASE", _mik_nocase)
        return conn

    def list_playlists(self, *, include_folders: bool = False) -> list[MikPlaylist]:
        with self._connect() as conn:
            schema = _detect_schema(conn)
            if schema == "mik12":
                return self._list_playlists_mik12(conn, include_folders=include_folders)
            return self._list_playlists_mik11(conn, include_folders=include_folders)

    def _list_playlists_mik11(
        self, conn: sqlite3.Connection, *, include_folders: bool
    ) -> list[MikPlaylist]:
        rows = conn.execute(
            """
            SELECT Z_PK, ZNAME, ZISFOLDER, ZPARENTCOLLECTION, ZEMOJI
            FROM ZCOLLECTION
            ORDER BY ZISFOLDER DESC, ZNAME COLLATE NOCASE
            """
        ).fetchall()
        playlists: list[MikPlaylist] = []
        for row in rows:
            if row["Z_PK"] == 1:
                continue
            is_folder = bool(row["ZISFOLDER"])
            if is_folder and not include_folders:
                continue
            playlists.append(
                MikPlaylist(
                    id=row["Z_PK"],
                    name=row["ZNAME"] or "",
                    is_folder=is_folder,
                    parent_id=row["ZPARENTCOLLECTION"],
                    emoji=row["ZEMOJI"],
                )
            )
        return playlists

    def _list_playlists_mik12(
        self, conn: sqlite3.Connection, *, include_folders: bool
    ) -> list[MikPlaylist]:
        rows = conn.execute(
            """
            SELECT id, name, is_folder, parent_id, emoji, is_library
            FROM collections
            ORDER BY is_folder DESC, name COLLATE NOCASE
            """
        ).fetchall()
        playlists: list[MikPlaylist] = []
        for row in rows:
            if row["is_library"]:
                continue
            is_folder = bool(row["is_folder"])
            if is_folder and not include_folders:
                continue
            playlists.append(
                MikPlaylist(
                    id=row["id"],
                    name=row["name"] or "",
                    is_folder=is_folder,
                    parent_id=row["parent_id"],
                    emoji=row["emoji"],
                )
            )
        return playlists

    def get_playlist_by_name(self, name: str) -> MikPlaylist | None:
        target = name.casefold()
        for playlist in self.list_playlists(include_folders=True):
            if playlist.name.casefold() == target:
                return playlist
        return None

    def get_playlist_tracks(self, playlist: MikPlaylist | str) -> MikPlaylistTracks:
        if isinstance(playlist, str):
            found = self.get_playlist_by_name(playlist)
            if found is None:
                raise ValueError(f"MIK playlist not found: {playlist!r}")
            if found.is_folder:
                raise ValueError(f"{playlist!r} is a folder, not a playlist")
            playlist = found
        if playlist.is_folder:
            raise ValueError(f"{playlist.name!r} is a folder, not a playlist")

        with self._connect() as conn:
            schema = _detect_schema(conn)
            if schema == "mik12":
                rows, cues_by_song = self._playlist_rows_mik12(conn, playlist.id)
                return self._tracks_from_mik12_rows(playlist, rows, cues_by_song)
            rows, cues_by_song = self._playlist_rows_mik11(conn, playlist.id)
            return self._tracks_from_mik11_rows(playlist, rows, cues_by_song)

    def _playlist_rows_mik11(
        self, conn: sqlite3.Connection, playlist_id: int
    ) -> tuple[list[sqlite3.Row], dict[int, list[MikCue]]]:
        rows = conn.execute(
            """
            SELECT
                s.Z_PK,
                s.ZBOOKMARKDATA,
                s.ZNAME,
                s.ZARTIST,
                s.ZALBUM,
                s.ZGENRE,
                s.ZKEY,
                s.ZTAGKEY,
                s.ZTEMPO,
                s.ZBITRATE,
                s.ZSAMPLERATE
            FROM Z_1SONGS j
            JOIN ZSONG s ON j.Z_5SONGS = s.Z_PK
            WHERE j.Z_1COLLECTIONS = ?
            ORDER BY j.Z_FOK_5SONGS
            """,
            (playlist_id,),
        ).fetchall()
        song_ids = [row["Z_PK"] for row in rows]
        cues_by_song = self._cues_for_songs(
            conn,
            song_ids,
            """
            SELECT ZSONG AS song_id, ZTIME AS time, ZENERGYLEVEL AS energy_level, ZNAME AS name
            FROM ZCUEPOINT
            WHERE ZSONG IN ({placeholders})
            ORDER BY ZTIME
            """,
        )
        return rows, cues_by_song

    def _playlist_rows_mik12(
        self, conn: sqlite3.Connection, playlist_id: int
    ) -> tuple[list[sqlite3.Row], dict[int, list[MikCue]]]:
        rows = conn.execute(
            """
            SELECT
                s.id,
                s.file_path,
                s.mac_bookmark,
                s.name,
                s.artist,
                s.album,
                s.genre,
                s.key,
                s.tempo,
                s.bitrate,
                s.sample_rate
            FROM collection_songs cs
            JOIN songs s ON cs.song_id = s.id
            WHERE cs.collection_id = ?
            ORDER BY cs.sequence IS NULL, cs.sequence, s.id
            """,
            (playlist_id,),
        ).fetchall()
        song_ids = [row["id"] for row in rows]
        cues_by_song = self._cues_for_songs(
            conn,
            song_ids,
            """
            SELECT song_id, time, energy_level, name
            FROM cue_points
            WHERE song_id IN ({placeholders})
            ORDER BY time
            """,
        )
        return rows, cues_by_song

    def _cues_for_songs(
        self,
        conn: sqlite3.Connection,
        song_ids: list[int],
        query_template: str,
    ) -> dict[int, list[MikCue]]:
        cues_by_song: dict[int, list[MikCue]] = {sid: [] for sid in song_ids}
        if not song_ids:
            return cues_by_song
        placeholders = ",".join("?" * len(song_ids))
        cue_rows = conn.execute(
            query_template.format(placeholders=placeholders),
            song_ids,
        ).fetchall()
        for cue in cue_rows:
            sid = cue["song_id"]
            if sid is None or sid not in cues_by_song:
                continue
            energy = cue["energy_level"]
            cues_by_song[sid].append(
                MikCue(
                    time_sec=float(cue["time"] or 0.0),
                    energy_level=int(energy) if energy is not None else None,
                    name=cue["name"] or None,
                )
            )
        return cues_by_song

    def _tracks_from_mik11_rows(
        self,
        playlist: MikPlaylist,
        rows: list[sqlite3.Row],
        cues_by_song: dict[int, list[MikCue]],
    ) -> MikPlaylistTracks:
        paths: list[str] = []
        metadata: dict[str, MikTrackMeta] = {}
        cues: dict[str, list[MikCue]] = {}
        for row in rows:
            path = extract_mik_path(row["ZBOOKMARKDATA"])
            if not path:
                continue
            paths.append(path)
            bpm = row["ZTEMPO"]
            metadata[path] = MikTrackMeta(
                title=row["ZNAME"] or None,
                artist=row["ZARTIST"] or None,
                album=row["ZALBUM"] or None,
                genre=row["ZGENRE"] or None,
                key=(row["ZKEY"] or row["ZTAGKEY"] or None),
                bpm=float(bpm) if bpm is not None else None,
                bitrate=int(row["ZBITRATE"]) if row["ZBITRATE"] is not None else None,
                sample_rate=(
                    int(row["ZSAMPLERATE"]) if row["ZSAMPLERATE"] is not None else None
                ),
            )
            cues[path] = list(cues_by_song.get(row["Z_PK"], []))
        return MikPlaylistTracks(
            playlist=playlist, paths=paths, metadata=metadata, cues=cues
        )

    def _tracks_from_mik12_rows(
        self,
        playlist: MikPlaylist,
        rows: list[sqlite3.Row],
        cues_by_song: dict[int, list[MikCue]],
    ) -> MikPlaylistTracks:
        paths: list[str] = []
        metadata: dict[str, MikTrackMeta] = {}
        cues: dict[str, list[MikCue]] = {}
        for row in rows:
            path = _mik12_song_path(row["file_path"], row["mac_bookmark"])
            if not path:
                continue
            paths.append(path)
            bpm = row["tempo"]
            metadata[path] = MikTrackMeta(
                title=row["name"] or None,
                artist=row["artist"] or None,
                album=row["album"] or None,
                genre=row["genre"] or None,
                key=row["key"] or None,
                bpm=float(bpm) if bpm is not None else None,
                bitrate=int(row["bitrate"]) if row["bitrate"] is not None else None,
                sample_rate=(
                    int(row["sample_rate"]) if row["sample_rate"] is not None else None
                ),
            )
            cues[path] = list(cues_by_song.get(row["id"], []))
        return MikPlaylistTracks(
            playlist=playlist, paths=paths, metadata=metadata, cues=cues
        )


def _mik12_song_path(file_path: str | None, bookmark: bytes | None) -> str | None:
    if file_path:
        cleaned = str(file_path).strip()
        if cleaned:
            return normalize_path(cleaned)
    return extract_mik_path(bookmark)
