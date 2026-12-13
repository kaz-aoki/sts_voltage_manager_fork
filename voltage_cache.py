"""Single reader per local user and crate. No SNMP writes."""
import fcntl
import json
import math
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

MAX_AGE = 10
WALK = ("snmpbulkwalk", "-Cr20")
CURRENT = "outputMeasurementCurrent"
LIMIT = "outputSupervisionMaxTerminalVoltage"
STATUS = "outputStatus"


def fresh(start):
    return bool(start and 0 <= time.monotonic() - start <= MAX_AGE)


def parse(oid, line):
    key, _, value = line.partition(" = ")
    ch = key.rsplit(".", 1)[-1]
    if not re.fullmatch(r"u\d+", ch) or not key.endswith(oid + "." + ch):
        raise ValueError("unexpected key")
    value = value.strip()
    if oid == STATUS:
        if not re.match(r"BITS:\s+[0-9A-Fa-f]{2}\b", value):
            raise ValueError("invalid status")
        return ch, value
    if oid in ("outputSwitch", "outputUserConfig"):
        match = re.fullmatch(r"(?:INTEGER:\s*)?(?:\w+\((-?\d+)\)|(-?\d+))", value)
        if not match:
            raise ValueError("invalid integer")
        return ch, match[1] or match[2]
    fields = value.split()
    if len(fields) < 2 or fields[-1] != ("A" if oid == CURRENT else "V"):
        raise ValueError("invalid unit")
    if not math.isfinite(float(fields[-2])):
        raise ValueError("invalid reading")
    return ch, fields[-2]


def collect(ip, objects, names):
    started = time.monotonic()
    sample = dict(start=started, timestamp=time.time(), pid=os.getpid(), reader=" ".join(WALK),
                  data={}, errors={}, missing={})
    for oid in objects:
        values = sample["data"][oid] = {}
        precision = "+0.12" if oid == CURRENT else "10.8"
        try:
            result = subprocess.run(
                [*WALK, "-Op", precision, "-v", "2c", "-m", "+WIENER-CRATE-MIB",
                 "-c", "guru", ip, oid], capture_output=True, timeout=5,
                text=True, errors="replace")
            if result.returncode:
                sample["errors"][oid] = "snmpbulkwalk exit %d" % result.returncode
                continue
            for line in result.stdout.splitlines():
                if not line.strip():
                    continue
                try:
                    ch, value = parse(oid, line)
                    values[ch] = value
                except ValueError:
                    sample["errors"][oid] = "invalid response"
        except subprocess.TimeoutExpired:
            sample["errors"][oid] = "timeout"
        except OSError as exc:
            sample["errors"][oid] = type(exc).__name__
        finally:
            missing = [ch for ch, name in names.items()
                       if name != "000" and ch not in values
                       and not (oid in (LIMIT, "outputUserConfig") and name.endswith("_HV"))]
            if missing:
                sample["missing"][oid] = missing
    sample["duration"] = round(time.monotonic() - started, 3)
    return sample


def publish(path, sample):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        try:
            json.dump(sample, tmp, allow_nan=False)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def follow(directory, ip, read, accept, running, interval):
    base = directory / ("sts-readings-" + ip)
    path = Path(str(base) + ".json")
    with open(str(base) + ".lock", "a") as lock:
        owner = False
        previous = None
        while running():
            if not owner:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    owner = True
                except BlockingIOError:
                    pass
            try:
                if owner:
                    sample = read()
                    publish(path, sample)
                else:
                    sample = json.loads(path.read_text())
                if sample["start"] != previous:
                    accept(sample)
                    previous = sample["start"]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                # No independent polling on cache failure. Consumers expire old data.
                if owner or not isinstance(exc, FileNotFoundError):
                    print("SNMP cache:", exc, flush=True)
            time.sleep(interval if owner else 0.2)
