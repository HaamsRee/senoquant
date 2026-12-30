"""Protect existing batch results when writing the root settings file."""

from __future__ import annotations

from json import JSONDecodeError
from pathlib import Path

from senoquant import __version__
from senoquant.utils.path_io import exists, has_subdirectories, join, read_json, write_json
from senoquant.utils.settings_bundle import build_settings_bundle, parse_settings_bundle


def write_batch_settings_bundle(
    output_root: str | Path, batch_payload: dict, *, overwrite: bool
) -> str:
    """Check the prior release before a resumed batch can replace its record.

    Each input has a result directory. A settings file alone can also be a
    profile saved before a run, so it does not establish a previous analysis.
    """
    path = join(output_root, "senoquant_settings.json")
    if not overwrite and exists(path) and has_subdirectories(output_root):
        _check_previous_release(path)
    return write_json(path, build_settings_bundle(batch_job=batch_payload))


def _check_previous_release(path: str) -> None:
    """Require a matching recorded version when retaining earlier results."""
    try:
        previous = parse_settings_bundle(read_json(path)).get("senoquant_version")
    except (JSONDecodeError, UnicodeDecodeError):
        previous = None
    if previous == __version__:
        return
    if previous:
        reason = f"The existing batch records SenoQuant {previous}."
    else:
        reason = "The existing batch has no readable SenoQuant version."
    raise ValueError(
        f"{reason} Choose a new output folder for SenoQuant {__version__} "
        "to keep the existing results and settings together."
    )
