"""Bounded, strict JSON and atomic output writes."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
import stat
from contextlib import contextmanager


def canonical(value) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode()


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@contextmanager
def regular_input(path):
    # Open nonblocking and inspect the opened descriptor to avoid a FIFO
    # blocking before the size limit or a race between path check and open.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("input must be a regular file")
        with os.fdopen(fd, "rb") as stream:
            fd = None
            yield stream
    finally:
        if fd is not None:
            os.close(fd)


def file_hash(path: Path, max_bytes: int) -> str:
    algorithm = hashlib.sha256()
    count = 0
    with regular_input(path) as stream:
        while block := stream.read(1024 * 1024):
            count += len(block)
            if count > max_bytes:
                raise ValueError("input exceeds declared byte limit")
            algorithm.update(block)
    return algorithm.hexdigest()


def strict_loads(data: bytes):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid(constant):
        raise ValueError(f"invalid JSON constant {constant}")

    return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)


def read_json(path: Path, max_bytes: int = 20_000_000):
    with regular_input(path) as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("JSON exceeds declared byte limit")
    return strict_loads(data)


def atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name is not None and os.path.exists(name):
            os.unlink(name)


def write_json(path: Path, value) -> None:
    atomic_write(path, canonical(value))
