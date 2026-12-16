"""Scoped file-library operations for MIDI, recordings, samples, and patches."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
try:
    import fcntl
except ImportError:  # Desktop Windows has no flock. os.link still prevents replacement.
    fcntl = None
import os
import re
import shutil
import tempfile
from typing import Any


SAFE_NAME = re.compile(r"[^A-Za-z0-9 _().-]+")
EXTENSIONS = {
    "midi": {".mid", ".midi"},
    "synth-midi": {".mid", ".midi"},
    "audio": {".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg"},
    "patch": {".fxp", ".fxb", ".srg", ".vstpreset"},
    "sample": {".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg"},
}


class LibraryError(ValueError):
    """Raised when a file operation leaves the Groovebox data roots."""


def safe_filename(value: str, fallback: str = "Untitled") -> str:
    name = Path(value).name.strip().replace("\0", "")
    name = SAFE_NAME.sub("-", name).strip(" .-")
    return name[:120] or fallback


@dataclass
class Library:
    data_root: Path

    def __post_init__(self) -> None:
        self.roots = {
            "midi": self.data_root / "midi",
            "synth-midi": self.data_root / "synth-midi",
            "audio": self.data_root / "recordings",
            "patch": self.data_root / "patches",
            "sample": self.data_root / "samples",
        }
        for root in self.roots.values():
            root.mkdir(parents=True, exist_ok=True)

    def root(self, kind: str) -> Path:
        if kind not in self.roots:
            raise LibraryError(f"Unknown library kind: {kind}")
        return self.roots[kind]

    def resolve(self, kind: str, item_id: str) -> Path:
        if safe_filename(item_id) != item_id:
            raise LibraryError("Invalid library item name")
        item = self.root(kind) / item_id
        if item.is_symlink() or item.parent.is_symlink():
            raise LibraryError("Linked library files are not allowed")
        path = item.resolve()
        if path.parent != self.root(kind).resolve():
            raise LibraryError("Library path escapes its data root")
        return path

    def list(self, kind: str) -> list[dict[str, Any]]:
        root = self.root(kind)
        allowed = EXTENSIONS[kind]
        result = []
        for path in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
            if not path.is_symlink() and path.is_file() and path.suffix.lower() in allowed:
                stat = path.stat()
                result.append({
                    "id": path.name,
                    "name": path.stem,
                    "extension": path.suffix.lower(),
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                })
        return result

    def rename(self, kind: str, item_id: str, new_name: str) -> Path:
        source = self.resolve(kind, item_id)
        if not source.is_file():
            raise LibraryError("Library item does not exist")
        stem = safe_filename(new_name)
        destination = source.with_name(stem + source.suffix.lower())
        if destination.exists():
            raise LibraryError("A library item with that name already exists")
        source.rename(destination)
        return destination

    def duplicate(self, kind: str, item_id: str) -> Path:
        source = self.resolve(kind, item_id)
        if not source.is_file():
            raise LibraryError("Library item does not exist")
        index = 1
        while True:
            suffix = " copy" if index == 1 else f" copy {index}"
            destination = source.with_name(f"{source.stem}{suffix}{source.suffix}")
            if not destination.exists():
                shutil.copy2(source, destination)
                return destination
            index += 1

    def delete(self, kind: str, item_id: str) -> None:
        path = self.resolve(kind, item_id)
        if not path.is_file():
            raise LibraryError("Library item does not exist")
        path.unlink()

    def store(self, kind: str, filename: str, content: bytes) -> Path:
        self.root(kind)
        name = safe_filename(filename)
        extension = Path(name).suffix.lower()
        if extension not in EXTENSIONS[kind]:
            raise LibraryError(f"Unsupported {kind} file extension: {extension or '(none)'}")
        destination = self.resolve(kind, name)
        if kind == "sample":
            return self.store_sample(name, content)
        temporary = destination.with_suffix(destination.suffix + ".upload")
        temporary.write_bytes(content)
        temporary.replace(destination)
        return destination

    def store_sample(self, filename: str, content: bytes, *, reuse_identical: bool = False) -> Path:
        """Publish without replacing a sample used by another kit, even on retry."""
        if Path(filename).name != filename or "\\" in filename or filename.startswith("."):
            raise LibraryError("Invalid sample name")
        extension = Path(filename).suffix.lower()
        if extension not in EXTENSIONS["sample"]:
            raise LibraryError("Unsupported sample type")
        stem = safe_filename(Path(filename).stem)
        root = self.root("sample")
        if root.is_symlink():
            raise LibraryError("Linked sample folders are not allowed")
        directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW) if fcntl else None
        try:
            if directory is not None:
                fcntl.flock(directory, fcntl.LOCK_EX)
            existing = {p.name.casefold(): p for p in root.iterdir()}
            index = 0
            while True:
                suffix = (f" ({index})" if index else "") + extension
                name = stem[:120 - len(suffix)] + suffix
                previous = existing.get(name.casefold())
                if previous is None:
                    break
                if previous.is_symlink():
                    raise LibraryError("Linked samples are not allowed")
                if (reuse_identical and previous.is_file() and previous.stat().st_size == len(content)
                        and previous.read_bytes() == content):
                    return previous
                index += 1
            destination = self.resolve("sample", name)
            with tempfile.NamedTemporaryFile(dir=root, suffix=".upload", delete=False) as output:
                temporary = Path(output.name)
                try:
                    output.write(content)
                    output.flush()
                    os.fsync(output.fileno())
                    os.link(temporary, destination)
                finally:
                    temporary.unlink(missing_ok=True)
            if directory is not None:
                os.fsync(directory)
            return destination
        finally:
            if directory is not None:
                os.close(directory)
