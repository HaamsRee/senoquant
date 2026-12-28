"""Provision the official Bio-Formats distribution and initialize its Java runtime."""

from __future__ import annotations

import hashlib
from http.client import HTTPException
import logging
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock
from typing import BinaryIO
from urllib.error import URLError
from urllib.request import urlopen


BIOFORMATS_VERSION = "8.5.0"
BIOFORMATS_SHA256 = "c6e60665d53a334b66e4d635340151f403dfe57a64704c573dd4c03b873befb9"
BIOFORMATS_URL = (
    f"https://github.com/ome/bioformats/releases/download/v{BIOFORMATS_VERSION}/bioformats_package.jar"
)
BIOFORMATS_FALLBACK_URL = (
    f"https://downloads.openmicroscopy.org/bio-formats/{BIOFORMATS_VERSION}/artifacts/bioformats_package.jar"
)
_LOGGER = logging.getLogger(__name__)
_START_LOCK = Lock()
_ready = False


class BioFormatsRuntimeError(RuntimeError):
    """The pinned Bio-Formats Java runtime could not be loaded."""


def _matches_digest(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == BIOFORMATS_SHA256
    except FileNotFoundError:
        return False


def _download_jar(target: BinaryIO) -> None:
    """Retry network failures using OME's other distribution of the same JAR."""
    try:
        with urlopen(BIOFORMATS_URL, timeout=60) as response:
            shutil.copyfileobj(response, target)
    except (URLError, TimeoutError, ConnectionError, HTTPException) as exc:
        _LOGGER.warning("Bio-Formats download from GitHub failed (%s), retrying via OME.", exc)
        target.seek(0)
        target.truncate()
        with urlopen(BIOFORMATS_FALLBACK_URL, timeout=60) as response:
            shutil.copyfileobj(response, target)


def _cache_jar() -> Path:
    from filelock import FileLock

    filename = f"bioformats_package-{BIOFORMATS_VERSION}.jar"
    # Managed and manual virtual environments own their Java files. A system
    # Python installation can use the current user's cache directory.
    cache_dir = Path(sys.prefix) / "senoquant-java"
    if sys.prefix == sys.base_prefix:
        cache_dir = Path.home() / ".cache" / "senoquant" / "java"
    cache_dir.mkdir(parents=True, exist_ok=True)
    jar = cache_dir / filename
    with FileLock(jar.with_suffix(".lock"), timeout=300):
        if _matches_digest(jar):
            return jar
        _LOGGER.info("Downloading Bio-Formats %s from OME to %s", BIOFORMATS_VERSION, jar)
        with NamedTemporaryFile(dir=cache_dir, suffix=".part", delete=False) as target:
            pending = Path(target.name)
            try:
                _download_jar(target)
                target.close()
                if not _matches_digest(pending):
                    raise BioFormatsRuntimeError(f"Bio-Formats {BIOFORMATS_VERSION} SHA-256 mismatch.")
                pending.replace(jar)
            finally:
                target.close()
                pending.unlink(missing_ok=True)
    return jar


def ensure_bioformats() -> None:
    """Load the pinned distribution before BioIO can resolve the old Maven endpoint."""
    global _ready
    with _START_LOCK:
        if _ready:
            return
        try:
            import scyjava

            jar = _cache_jar()
            scyjava.config.add_classpath(jar)
            scyjava.start_jvm()
            loaded_version = str(scyjava.jimport("loci.formats.FormatTools").VERSION)
            if loaded_version != BIOFORMATS_VERSION:
                raise BioFormatsRuntimeError(
                    f"Java loaded Bio-Formats {loaded_version}, expected {BIOFORMATS_VERSION}. "
                    "Restart Python or napari before loading another Bio-Formats distribution."
                )
        except BioFormatsRuntimeError:
            raise
        except Exception as exc:
            raise BioFormatsRuntimeError(f"Could not initialize Bio-Formats {BIOFORMATS_VERSION}: {exc}") from exc
        _ready = True


def verify_bioformats() -> None:
    """Read a calibrated fixture directly through Bio-Formats during setup."""
    import numpy as np
    from bioio_bioformats import Reader
    import tifffile

    ensure_bioformats()
    pixels = np.arange(2 * 3 * 8 * 16, dtype=np.uint16).reshape(2, 3, 8, 16)
    with TemporaryDirectory(prefix="senoquant-bioformats-") as directory:
        path = Path(directory) / "calibrated.ome.tiff"
        tifffile.imwrite(
            path, pixels, ome=True, photometric="minisblack",
            metadata={"axes": "CZYX", "PhysicalSizeX": 0.25, "PhysicalSizeY": 0.5,
                      "PhysicalSizeZ": 1.5, "Channel": {"Name": ["DNA", "Marker"]}},
        )
        try:
            image = Reader(path)
            if (not np.array_equal(image.data, pixels[np.newaxis])
                    or tuple(image.physical_pixel_sizes) != (1.5, 0.5, 0.25)
                    or tuple(image.channel_names) != ("DNA", "Marker")):
                raise ValueError("The pixels, physical sizes, or channel names differ from the fixture.")
        except Exception as exc:
            raise BioFormatsRuntimeError(f"Bio-Formats {BIOFORMATS_VERSION} image check failed: {exc}") from exc
    print(f"Bio-Formats {BIOFORMATS_VERSION} read calibrated OME-TIFF pixels and metadata.", flush=True)
