"""
fox_squirrel.disk_capacity_preflight
====================================

Purpose
-------
Phase 2 of a run: before anything is fetched, estimate how much disk the
curated plan will need and refuse to begin a run the receiving volume cannot
hold.

Design
------
**Duration, not file size.**  ``filesize`` lives in a video's *format*
dictionaries, which only a full per-video extraction yields: five hundred
round trips before the first download, and an engraved invitation to the bot
check.  ``duration`` is present in the flat entries enumeration already
returned, at no further cost.  So::

    estimated_bytes(item) = duration_s * rate_bytes_per_second

**Calibration makes it more than a guess.**  The ledger records the finished
size of every item taken.  The rate used is the *median* of the most recent
measurements in the current mode -- the median, so that one two-hour set among
four hundred three-minute tracks cannot move it -- blended with the seed while
fewer than ``CALIBRATION_MIN_SAMPLES`` exist, and the seed alone before any
exist.  Audio and video samples are never mixed.

**Unknown durations.**  A live stream or premiere may report none.  Such
items are charged at the median known duration, or ten minutes if nothing is
known, and the report counts them, so that the estimate is never silently low.

**A peak, not a sum.**  ::

    required = sum * headroom + largest * transient_multiple + floor

The second term covers transient occupancy: merged formats arrive as separate
video and audio files that coexist until muxed.  The floor exists because a
filesystem driven to zero begins corrupting things.  With several workers the
transient term is multiplied by the worker count, since each may hold its own
pair of streams at once.

**Free space** is read with ``shutil.disk_usage``, which on POSIX derives it
from ``f_bavail`` (blocks available to an unprivileged process) and on Windows
from ``GetDiskFreeSpaceExW``'s caller-available figure.  Where the scratch
directory lies on another volume, the two are budgeted separately.  Two
conditions are reported but not enforced: FAT32's 4 GiB ceiling per file
(common on USB drives), and the possibility that a network mount reports
whatever its server chooses.

Sources
-------
  * Magpie 7.0.0 README, "The capacity preflight, and why it can be trusted".
  * Python ``shutil.disk_usage`` documentation; POSIX ``statvfs(3)``
    (``f_bavail`` versus ``f_bfree``); Win32 ``GetDiskFreeSpaceExW``
    (``lpFreeBytesAvailableToCaller``).
  * Microsoft, FAT32 file-size limit of 4 GiB minus one byte.
"""

from __future__ import annotations

import os
import shutil
import statistics
from dataclasses import dataclass, field
from typing import Iterable

from .harvest_settings import (CALIBRATION_MIN_DURATION_S, CALIBRATION_MIN_SAMPLES,
                               CALIBRATION_SAMPLE_SIZE, HarvestSettings)
from .seed_cache_ledger import SeedCacheLedger

#: Charge for an item of unknown duration when nothing else is known.
_FALLBACK_DURATION_S = 600.0

_FAT32_LIMIT = 4 * 1024 ** 3


@dataclass(frozen=True)
class CalibratedRate:
    """The byte rate used, and how it was arrived at."""

    value: float
    samples: int
    source: str          # 'seed', 'blend' or 'measured'


def calibrated_rate(ledger: SeedCacheLedger, settings: HarvestSettings,
                    mode: str | None = None) -> CalibratedRate:
    """Return the rate for ``mode`` (default: the settings' mode)."""
    mode = mode or settings.mode
    seed = settings.rate_seed() if mode == settings.mode else \
        settings.__class__(destination="", mode=mode).rate_seed()
    measured, samples = ledger.median_rate(mode, CALIBRATION_SAMPLE_SIZE,
                                           CALIBRATION_MIN_DURATION_S)
    if not measured:
        return CalibratedRate(seed, 0, "seed")
    if samples >= CALIBRATION_MIN_SAMPLES:
        return CalibratedRate(measured, samples, "measured")
    weight = samples / CALIBRATION_MIN_SAMPLES
    return CalibratedRate(weight * measured + (1 - weight) * seed, samples, "blend")


@dataclass
class CapacityFinding:
    """The preflight's arithmetic and verdict."""

    items: int = 0
    unknown_duration: int = 0
    estimated_bytes: float = 0.0
    largest_bytes: float = 0.0
    required_bytes: float = 0.0
    free_bytes: int | None = None
    scratch_required_bytes: float | None = None
    scratch_free_bytes: int | None = None
    rate: CalibratedRate | None = None
    ok: bool = True
    notes: list[str] = field(default_factory=list)


def _volume_of(path: str) -> str:
    """A token identifying the volume holding ``path``."""
    try:
        return str(os.stat(path).st_dev)
    except OSError:
        return os.path.splitdrive(os.path.abspath(path))[0] or path


def _is_fat32(path: str) -> bool:
    """Best-effort FAT32 detection; False when it cannot be told."""
    try:
        if os.name == "nt":
            import ctypes  # Windows only; imported lazily
            name = ctypes.create_unicode_buffer(32)
            root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
            ok = ctypes.windll.kernel32.GetVolumeInformationW(
                root, None, 0, None, None, None, name, len(name))
            return bool(ok) and name.value.upper() in ("FAT32", "FAT")
        with open("/proc/mounts", encoding="utf-8") as mounts:
            best, kind = "", ""
            target = os.path.realpath(path)
            for line in mounts:
                parts = line.split()
                if len(parts) >= 3 and target.startswith(parts[1]) and len(parts[1]) > len(best):
                    best, kind = parts[1], parts[2]
            return kind in ("vfat", "msdos")
    except Exception:  # noqa: BLE001 -- purely advisory
        return False


def assess(durations: Iterable[float | None], settings: HarvestSettings,
           rate: CalibratedRate, free_bytes: int | None = None,
           scratch_free_bytes: int | None = None) -> CapacityFinding:
    """Do the arithmetic for the given item durations.

    ``free_bytes`` and ``scratch_free_bytes`` are injectable for tests; when
    omitted they are read from the disk.
    """
    found = CapacityFinding(rate=rate)
    durations = list(durations)
    known = [d for d in durations if d]
    fill = statistics.median(known) if known else _FALLBACK_DURATION_S
    estimates = []
    for duration in durations:
        if not duration:
            found.unknown_duration += 1
        estimates.append((duration or fill) * rate.value)
    found.items = len(estimates)
    found.estimated_bytes = sum(estimates)
    found.largest_bytes = max(estimates, default=0.0)
    transient = found.largest_bytes * settings.capacity_transient_multiple * max(1, settings.workers)
    steady = found.estimated_bytes * settings.capacity_headroom + settings.capacity_floor_bytes

    if free_bytes is None:
        try:
            free_bytes = shutil.disk_usage(settings.destination).free
        except OSError as exc:
            found.notes.append(f"could not read free space: {exc}")
    found.free_bytes = free_bytes

    separate_scratch = bool(settings.temp_dir) and \
        _volume_of(settings.temp_dir) != _volume_of(settings.destination)
    if separate_scratch:
        found.required_bytes = steady
        found.scratch_required_bytes = transient + settings.capacity_floor_bytes
        if scratch_free_bytes is None:
            try:
                scratch_free_bytes = shutil.disk_usage(settings.temp_dir).free
            except OSError as exc:
                found.notes.append(f"could not read scratch free space: {exc}")
        found.scratch_free_bytes = scratch_free_bytes
    else:
        found.required_bytes = steady + transient

    if found.free_bytes is not None and found.free_bytes < found.required_bytes:
        found.ok = False
    if (found.scratch_required_bytes is not None and found.scratch_free_bytes is not None
            and found.scratch_free_bytes < found.scratch_required_bytes):
        found.ok = False
    if found.largest_bytes >= _FAT32_LIMIT and _is_fat32(settings.destination):
        found.notes.append("the destination looks like FAT32, which cannot hold a "
                           "file of 4 GiB or more; the longest items may fail")
    if not settings.capacity_enforce and not found.ok:
        found.notes.append("capacity enforcement is off; proceeding regardless")
        found.ok = True
    return found


def human_bytes(count: float | None) -> str:
    """Render bytes in binary units to one decimal place."""
    if count is None:
        return "unknown"
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TiB"  # pragma: no cover


def describe(found: CapacityFinding) -> list[str]:
    """Report lines for a finding."""
    rate = found.rate
    lines = [
        f"Items to fetch:      {found.items}"
        + (f" ({found.unknown_duration} of unknown length)" if found.unknown_duration else ""),
        f"Estimated size:      {human_bytes(found.estimated_bytes)}"
        + (f" at {human_bytes(rate.value)}/s ({rate.source}, {rate.samples} samples)" if rate else ""),
        f"Required with margin: {human_bytes(found.required_bytes)}",
        f"Free on destination: {human_bytes(found.free_bytes)}",
    ]
    if found.scratch_required_bytes is not None:
        lines.append(f"Scratch required/free: {human_bytes(found.scratch_required_bytes)}"
                     f" / {human_bytes(found.scratch_free_bytes)}")
    lines += [f"Note: {n}" for n in found.notes]
    lines.append("Capacity: OK" if found.ok else "Capacity: NOT ENOUGH SPACE")
    return lines
