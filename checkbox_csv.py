"""CSV snapshots of the displayed sensor checkboxes. No hardware access."""
import csv
import os
from pathlib import Path
import tempfile

FIELDS = ("HV", "P", "N")
HEADER = ("sensor", *FIELDS)


def read_marks(path, required=()):
    selected = set()
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != list(HEADER):
            raise ValueError("Expected CSV header: sensor,HV,P,N")
        for row in rows:
            if not row:
                continue
            row = [v.strip() for v in row]
            if len(row) != 4 or not row[0] or any(v not in ("0", "1") for v in row[1:]):
                raise ValueError(f"Line {rows.line_num}: expected a sensor and three 0/1 values.")
            sensor = row[0]
            if sensor in seen:
                raise ValueError(f"Line {rows.line_num}: duplicate sensor {sensor}.")
            seen.add(sensor)
            selected.update((sensor, field) for field, v in zip(FIELDS, row[1:]) if v == "1")
    missing = set(required) - seen
    if missing:
        raise ValueError("Missing modules: " + ", ".join(sorted(missing)))
    return selected


def save(path, snapshot, *, overwrite=False):
    """Publish a complete CSV in one step. By default never replace a file."""
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="",
                                     dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(HEADER)
            for sensor, values in snapshot.items():
                writer.writerow([sensor] + [int(values[k]) for k in FIELDS])
            stream.close()
            if overwrite:
                if path.is_symlink():
                    raise ValueError("Choose a regular file instead of a symbolic link.")
                if path.exists():
                    temp.chmod(path.stat().st_mode & 0o777)
                os.replace(temp, path)
            else:
                os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)
