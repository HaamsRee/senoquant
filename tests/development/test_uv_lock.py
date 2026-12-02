"""Keep the uv development lock aligned with the shared release pins."""

from pathlib import Path
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


def test_uv_lock_preserves_release_pins() -> None:
    root = Path(__file__).resolve().parents[2]
    constraints = (root / "constraints.txt").read_text(encoding="utf-8")
    pinned = {}
    for line in constraints.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            requirement = Requirement(line)
            pinned[canonicalize_name(requirement.name)] = requirement.specifier

    with (root / "uv.lock").open("rb") as handle:
        locked = tomllib.load(handle)
    drift = [
        f"{package['name']}=={package['version']} does not match {pinned[package['name']]}"
        for package in locked["package"]
        if package["name"] in pinned and Version(package["version"]) not in pinned[package["name"]]
    ]
    assert not drift, "\n".join(drift)
