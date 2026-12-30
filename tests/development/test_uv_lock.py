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


def test_wheel_pins_match_release_torch_stack() -> None:
    """Keep the published wheel and the two installer variants on one release."""
    root = Path(__file__).resolve().parents[2]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = [Requirement(dep) for dep in project["project"]["dependencies"]]
    pins = (root / "constraints.txt").read_text(encoding="utf-8").splitlines()
    for name in ("torch", "torchvision"):
        pin = next(line for line in pins if line.startswith(f"{name}=="))
        requirement = next(req for req in requirements if req.name == name)
        assert str(requirement) == pin
        version = pin.split("==")[1]
        for suffix in ("+cpu", "+cu128"):
            assert Version(version + suffix) in requirement.specifier
