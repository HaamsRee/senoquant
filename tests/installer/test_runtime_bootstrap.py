"""Cover installer activation, rollback and migration without network downloads."""

import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def installer_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "installer"))
    return importlib.import_module("runtime_bootstrap"), importlib.import_module("runtime_probe")


def test_model_cache_location_is_shared_across_runtime_generations(tmp_path, installer_modules):
    bootstrap, _ = installer_modules
    runtime = tmp_path / "runtime"
    first = bootstrap.app_environment(runtime / "envs" / "first", runtime)
    second = bootstrap.app_environment(runtime / "envs" / "second", runtime)

    assert first["SENOQUANT_MODEL_DIR"] == second["SENOQUANT_MODEL_DIR"] == str(runtime / "models")
    assert first["VIRTUAL_ENV"] != second["VIRTUAL_ENV"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows extended-length paths")
def test_runtime_cleanup_removes_deep_package_paths(tmp_path, installer_modules):
    bootstrap, _ = installer_modules
    runtime = tmp_path / "obsolete-runtime"
    extended = Path("\\\\?\\" + str(runtime))
    package = extended.joinpath(*("package-test-fixtures-" * 4 + str(index) for index in range(4)))
    package.mkdir(parents=True)
    (package / "input.pb").write_bytes(b"test data")

    bootstrap.remove_tree(runtime)

    assert not runtime.exists()


def test_failed_upgrade_keeps_active_environment_and_models(tmp_path, installer_modules, monkeypatch):
    bootstrap, _ = installer_modules
    runtime = tmp_path / "runtime"
    old = runtime / "envs" / "0123456789abcdef-123456789abc"
    old.mkdir(parents=True)
    (old / bootstrap.ENV_MARKER).touch()
    (runtime / "active").write_text(old.name, encoding="ascii")
    models = runtime / "models"
    models.mkdir()
    (models / "model.onnx").touch()

    bundle = tmp_path / "bundle"
    (bundle / "wheels").mkdir(parents=True)
    wheel = "senoquant-1.1-py3-none-any.whl"
    (bundle / "wheels" / wheel).touch()
    (bundle / "release.json").write_text(json.dumps({"wheel": wheel}), encoding="utf-8")
    for name in ("macos.txt", ".python-version", "runtime_bootstrap.py", "runtime_probe.py", "check_java.py",
                 "launch_napari.py"):
        (bundle / name).touch()

    def broken_command(command, **kwargs):
        raise subprocess.CalledProcessError(17, command)

    monkeypatch.setattr(bootstrap, "available", lambda *_: True)
    monkeypatch.setattr(bootstrap.subprocess, "run", broken_command)

    with pytest.raises(subprocess.CalledProcessError):
        bootstrap.ensure_environment(runtime, bundle, "macos", launch=False)
    assert bootstrap.ensure_environment(runtime, bundle, "macos", launch=True) == old
    assert (runtime / "active").read_text(encoding="ascii") == old.name
    assert list((runtime / "envs").iterdir()) == [old]
    assert (models / "model.onnx").is_file()


def test_same_version_migration_waits_for_old_processes_and_preserves_model_cache(
    tmp_path, installer_modules, monkeypatch,
):
    bootstrap, probe = installer_modules
    legacy = tmp_path / "env"
    (legacy / "conda-meta").mkdir(parents=True)
    (legacy / "models").mkdir()
    (legacy / "models" / "prior.onnx").write_bytes(b"prior")
    (legacy / "models" / "newer.onnx").write_bytes(b"older copy")
    (tmp_path / "installed_version").write_text("1.0.0b14", encoding="ascii")

    runtime = tmp_path / "runtime"
    models = runtime / "models"
    models.mkdir(parents=True)
    (models / "newer.onnx").write_bytes(b"new copy")
    active = runtime / "envs" / "aaaaaaaaaaaaaaaa-bbbbbbbbbbbb"
    active.mkdir(parents=True)
    (active / bootstrap.ENV_MARKER).touch()
    pending = active.with_name("cccccccccccccccc-dddddddddddd")
    pending.mkdir()
    (pending / bootstrap.ENV_MARKER).touch()
    unrelated = active.parent / "unrelated"
    unrelated.mkdir()

    monkeypatch.setattr(probe.sys, "prefix", str(active))
    monkeypatch.setattr(probe, "managed_process_running", lambda *_: True)
    probe.cleanup(tmp_path)
    assert legacy.is_dir()
    assert pending.is_dir()
    assert not (models / "prior.onnx").exists()

    monkeypatch.setattr(probe, "managed_process_running", lambda *_: False)
    probe.cleanup(tmp_path)
    assert not legacy.exists()
    assert not pending.exists()
    assert not (tmp_path / "installed_version").exists()
    assert (models / "prior.onnx").read_bytes() == b"prior"
    assert (models / "newer.onnx").read_bytes() == b"new copy"
    assert active.is_dir()
    assert unrelated.is_dir()


@pytest.mark.parametrize("exit_code", [0, 1])
def test_reuse_requires_a_working_managed_jvm(
    tmp_path, installer_modules, monkeypatch, exit_code,
):
    bootstrap, _ = installer_modules
    bundle = tmp_path / "SenoQuant app"
    runtime = tmp_path / "runtime"
    env = runtime / "envs" / "private"
    python = bootstrap.python_in(env)
    python.parent.mkdir(parents=True)
    python.touch()
    launcher = env / "senoquant-java" / "bin" / ("java.exe" if bootstrap.WINDOWS else "java")
    launcher.parent.mkdir(parents=True)
    launcher.touch()
    receipt = env / "java-launcher"
    receipt.write_text(str(launcher), encoding="utf-8")
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert "PYTHONPATH" not in kwargs["env"]
        return subprocess.CompletedProcess(command, exit_code)

    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    assert bootstrap.available(env, runtime, bundle) is (exit_code == 0)
    assert calls == [bootstrap.app_command(env, bundle / "runtime_probe.py", "check", str(launcher))]

    external = tmp_path / "external-java"
    external.touch()
    receipt.write_text(str(external), encoding="utf-8")
    assert not bootstrap.available(env, runtime, bundle)
    assert len(calls) == 1
