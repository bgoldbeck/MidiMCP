"""Sound effects on disk, with immutable revisions like songs.

Layout under the data directory::

    sfx/<sfxId>/revisions/000001.json   {"patch": {...}, "info": {...}}
    sfx/<sfxId>/exports/                 exported WAV/MP3 files and variation packs
    sfx-renders/<hash>.wav               render cache keyed by patch content + engine

Each revision file is created with an exclusive atomic write, so two writers can
never both claim the same revision; ``expectedRevision`` is checked under a
per-effect lock before writing.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from midimcp.model.score import is_valid_identifier
from midimcp.sfx.model import SFX_SCHEMA_VERSION, SfxPatch
from midimcp.store.errors import CorruptProject, RevisionConflict, RevisionNotFound, StoreError
from midimcp.store.files import pretty_json_bytes, read_json, write_exclusive


class SfxNotFound(StoreError):
    code = "SFX_NOT_FOUND"


class SfxExists(StoreError):
    code = "SFX_EXISTS"


class InvalidSfxId(StoreError):
    code = "INVALID_SFX_ID"


@dataclass(frozen=True)
class SfxRevisionInfo:
    revision: int
    author: str
    summary: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "author": self.author,
            "summary": self.summary,
            "createdAt": self.created_at,
        }


@dataclass(frozen=True)
class SfxSnapshot:
    patch: SfxPatch
    info: SfxRevisionInfo

    @property
    def revision(self) -> int:
        return self.info.revision


class SfxStore:
    def __init__(self, data_dir: Path | str) -> None:
        self.root = Path(data_dir) / "sfx"
        self.root.mkdir(parents=True, exist_ok=True)
        self.render_dir = Path(data_dir) / "sfx-renders"
        self.render_dir.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    # ------------------------------------------------------------ paths

    def sfx_dir(self, sfx_id: str) -> Path:
        if not is_valid_identifier(sfx_id):
            raise InvalidSfxId(f"{sfx_id!r} is not a valid sound effect id")
        return self.root / sfx_id

    def exports_dir(self, sfx_id: str) -> Path:
        directory = self._existing(sfx_id) / "exports"
        directory.mkdir(exist_ok=True)
        return directory

    def _lock(self, sfx_id: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(sfx_id, threading.RLock())

    def _existing(self, sfx_id: str) -> Path:
        directory = self.sfx_dir(sfx_id)
        if not (directory / "revisions").is_dir():
            raise SfxNotFound(f"no sound effect {sfx_id!r}; see list_sfx")
        return directory

    def exists(self, sfx_id: str) -> bool:
        return is_valid_identifier(sfx_id) and (self.root / sfx_id / "revisions").is_dir()

    @staticmethod
    def _revision_files(directory: Path) -> list[tuple[int, Path]]:
        found = []
        for path in (directory / "revisions").glob("*.json"):
            if path.stem.isdigit():
                found.append((int(path.stem), path))
        return sorted(found)

    # ------------------------------------------------------------ writes

    def _write(self, directory: Path, patch: SfxPatch, author: str, summary: str) -> SfxSnapshot:
        info = SfxRevisionInfo(
            revision=patch.revision,
            author=author,
            summary=summary,
            created_at=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        )
        body = {"patch": patch.to_json_dict(), "info": info.to_dict()}
        path = directory / "revisions" / f"{patch.revision:06d}.json"
        try:
            write_exclusive(path, pretty_json_bytes(body))
        except FileExistsError:
            raise RevisionConflict(patch.sfx_id, patch.revision - 1, patch.revision) from None
        return SfxSnapshot(patch, info)

    def create(self, patch: SfxPatch, *, author: str, summary: str) -> SfxSnapshot:
        directory = self.sfx_dir(patch.sfx_id)
        with self._lock(patch.sfx_id):
            if self.exists(patch.sfx_id):
                raise SfxExists(f"sound effect {patch.sfx_id!r} already exists")
            (directory / "revisions").mkdir(parents=True, exist_ok=True)
            return self._write(directory, patch.model_copy(update={"revision": 1}), author, summary)

    def commit(
        self, patch: SfxPatch, *, expected_revision: int, author: str, summary: str
    ) -> SfxSnapshot:
        with self._lock(patch.sfx_id):
            head = self.load(patch.sfx_id)
            if head.revision != expected_revision:
                raise RevisionConflict(patch.sfx_id, expected_revision, head.revision)
            new = patch.model_copy(
                update={"revision": head.revision + 1, "schema_version": SFX_SCHEMA_VERSION}
            )
            return self._write(self._existing(patch.sfx_id), new, author, summary)

    # ------------------------------------------------------------ reads

    def _read(self, path: Path, sfx_id: str) -> SfxSnapshot:
        try:
            raw = read_json(path)
            patch = SfxPatch.model_validate(raw["patch"])
            info = raw["info"]
            return SfxSnapshot(
                patch,
                SfxRevisionInfo(
                    revision=int(info["revision"]),
                    author=str(info["author"]),
                    summary=str(info["summary"]),
                    created_at=str(info["createdAt"]),
                ),
            )
        except (OSError, ValueError, KeyError, ValidationError) as exc:
            raise CorruptProject(f"{path.name} of sound effect {sfx_id!r} is unreadable") from exc

    def load(self, sfx_id: str, revision: int | None = None) -> SfxSnapshot:
        files = self._revision_files(self._existing(sfx_id))
        if not files:
            raise SfxNotFound(f"sound effect {sfx_id!r} has no revisions")
        if revision is None:
            return self._read(files[-1][1], sfx_id)
        for number, path in files:
            if number == revision:
                return self._read(path, sfx_id)
        raise RevisionNotFound(f"sound effect {sfx_id!r} has no revision {revision}")

    def list_revisions(self, sfx_id: str) -> list[dict[str, Any]]:
        files = self._revision_files(self._existing(sfx_id))
        return [self._read(path, sfx_id).info.to_dict() for _, path in reversed(files)]

    def list(self) -> list[SfxSnapshot]:
        found = []
        for directory in sorted(self.root.iterdir()):
            if directory.is_dir() and self.exists(directory.name):
                try:
                    found.append(self.load(directory.name))
                except StoreError:
                    continue
        return found
