"""Read-only local file inventory."""

import hashlib
import json
import os
import re
import stat
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from PIL import Image

from davo.utils.prnt import progress_bar

_DATES = re.compile(r"(?<!\d)\d{4}(?:-\d{2}-\d{2}|/\d{2}/\d{2}|\d{4})(?!\d)")
_VIDEO = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".mts", ".m2ts", ".webm"}


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "inventory",
        help="dump local file metadata as JSONL",
        epilog="Example: davo file inventory /Volumes/Unsorted -o files.jsonl",
    )
    parser.add_argument("path", type=Path)
    parser.add_argument("-o", "--out", type=Path, required=True)
    parser.add_argument(
        "-5",
        "--md5",
        action="store_true",
        help="hash file contents for comparison with compatible S3 ETags",
    )
    parser.set_defaults(func=lambda args: sys.exit(run(args)))


def _path_dates(path):
    hints = []
    for match in _DATES.finditer(path):
        raw = match.group()
        try:
            parsed = date.fromisoformat(raw.replace("/", "-"))
        except ValueError:
            continue
        hints.append({"date": parsed.isoformat(), "raw": raw})
    return hints


def _media(path, record):
    dates = record["media_dates"] = {}
    if path.suffix.lower() in _VIDEO:
        from pymediainfo import MediaInfo

        tracks = MediaInfo.parse(str(path)).tracks
        video = next(
            (track for track in tracks if track.track_type == "Video"), None
        )
        if video is None:
            raise ValueError("no video metadata")
        for field in ("width", "height", "duration"):
            value = getattr(video, field)
            if value is not None:
                record["duration_ms" if field == "duration" else field] = value
        for track in tracks:
            for field in ("recorded_date", "encoded_date", "tagged_date"):
                value = getattr(track, field)
                if value:
                    dates.setdefault(
                        f"mediainfo.{track.track_type}.{field}", value
                    )
    elif path.suffix.lower() in Image.registered_extensions():
        with Image.open(path) as image:
            record["width"], record["height"] = image.size
            exif = image.getexif()
            if exif.get(272):
                record["camera_model"] = str(exif[272])
            fields = exif.get_ifd(34665)
            for tag, name in (
                (306, "DateTime"),
                (36867, "DateTimeOriginal"),
                (36868, "DateTimeDigitized"),
                (36881, "OffsetTimeOriginal"),
            ):
                value = fields.get(tag, exif.get(tag))
                if value is not None:
                    dates[f"exif.{name}"] = str(value)


class _Progress:
    def __init__(self):
        self.start = time.monotonic()
        self.last = self.start - 30
        self.tty = sys.stderr.isatty()

    def show(self, message, final=False):
        now = time.monotonic()
        if not final and now - self.last < (0.2 if self.tty else 10):
            return
        self.last = now
        print(
            ("\r\033[K" if self.tty else "") + message,
            end="\r" if self.tty and not final else "\n",
            file=sys.stderr,
            flush=True,
        )


def _hash(path, expected, advance):
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if _signature(before) != _signature(expected):
            raise OSError("file changed since inventory")
        digest = hashlib.md5(usedforsecurity=False)
        while block := stream.read(1024 * 1024):
            digest.update(block)
            advance(len(block))
        if _signature(path.lstat()) != _signature(before):
            raise OSError("file changed while hashing")
    return digest.hexdigest()


def _signature(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def run(args):
    try:
        return _run(args)
    except KeyboardInterrupt:
        print("\nInventory interrupted", file=sys.stderr)
        return 130
    except OSError as exc:
        print(f"Inventory: {exc}", file=sys.stderr)
        return 1


def _run(args):
    root = args.path.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    target = args.out.resolve()
    progress = _Progress()
    files = []
    errors = 0

    def walk_error(exc):
        nonlocal errors
        errors += 1
        print(str(exc), file=sys.stderr)

    with args.out.open("x", encoding="utf-8") as output:
        for folder, _, names in os.walk(root, onerror=walk_error):
            for name in names:
                path = Path(folder) / name
                if path == target:
                    continue
                try:
                    info = path.lstat()
                except OSError:
                    info = None
                if info is None or stat.S_ISREG(info.st_mode):
                    files.append((path, info))
                    progress.show(f"Scanning: {len(files)} files found")
        total_bytes = sum(info.st_size for _, info in files if info)
        completed_bytes = hashed_bytes = completed = 0
        hash_seconds = metadata_seconds = 0.0

        def report(current=0, active_hash_seconds=0):
            elapsed = time.monotonic() - progress.start
            remaining_bytes = max(0, total_bytes - completed_bytes - current)
            eta = None
            if completed:
                eta = metadata_seconds / completed * (len(files) - completed)
                if args.md5 and remaining_bytes:
                    eta = (
                        eta
                        + remaining_bytes
                        * (hash_seconds + active_hash_seconds)
                        / hashed_bytes
                        if hashed_bytes
                        else None
                    )
            estimate = (
                str(timedelta(seconds=int(eta))) if eta is not None else "—"
            )
            ready, total = completed, len(files)
            if args.md5 and total_bytes:
                ready, total = (
                    min(total_bytes, completed_bytes + current),
                    total_bytes,
                )
            extra = (
                f"  Files: {completed}/{len(files)}"
                f"  Elapsed: {timedelta(seconds=int(elapsed))}"
                f"  ETA: {estimate}"
            )
            progress.show(progress_bar(ready, total, extra=extra))

        for path, info in files:
            started = time.monotonic()
            relative = path.relative_to(root).as_posix()
            record = {"path": relative, "path_dates": _path_dates(relative)}
            issues = {}
            try:
                if info is None:
                    raise OSError("could not stat file during scan")
                record["size_bytes"] = info.st_size
                record["mtime"] = datetime.fromtimestamp(
                    info.st_mtime, UTC
                ).isoformat()
                if hasattr(info, "st_birthtime"):
                    record["birthtime"] = datetime.fromtimestamp(
                        info.st_birthtime, UTC
                    ).isoformat()
                with path.open("rb"):
                    _media(path, record)
            except (
                OSError,
                ValueError,
                RuntimeError,
                TypeError,
                SyntaxError,
            ) as exc:
                issues["metadata"] = str(exc)
                if (
                    isinstance(exc, (PermissionError, FileNotFoundError))
                    or info is None
                ):
                    errors += 1
            metadata_seconds += time.monotonic() - started

            if args.md5 and info is not None:
                current = 0
                started = time.monotonic()

                def advance(length):
                    nonlocal current, hashed_bytes
                    current += length
                    hashed_bytes += length
                    report(current, time.monotonic() - started)

                try:
                    record["md5"] = _hash(path, info, advance)
                except OSError as exc:
                    issues["md5"] = str(exc)
                    errors += 1
                hash_seconds += time.monotonic() - started
            if issues:
                record["errors"] = issues
            output.write(
                json.dumps(record, ensure_ascii=False)
                .encode("utf-8", errors="backslashreplace")
                .decode("utf-8")
                + "\n"
            )
            completed += 1
            completed_bytes += info.st_size if info is not None else 0
            report()

    elapsed = timedelta(seconds=int(time.monotonic() - progress.start))
    progress.show(
        f"Inventory: {completed} records, {errors} read/scan errors, "
        f"elapsed {elapsed}",
        final=True,
    )
    return int(bool(errors))
