"""Validate a staged installer runtime and retire previous app-owned runtimes."""

import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from runtime_bootstrap import ENV_MARKER, ENVIRONMENT_NAME, WINDOWS, redirected, remove_tree, report_stage


def verify_windows_crt() -> None:
    import ctypes
    from ctypes import wintypes

    get_module_path = ctypes.WinDLL("kernel32", use_last_error=True).GetModuleFileNameW
    get_module_path.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    get_module_path.restype = wintypes.DWORD
    python_dir = Path(sys.base_prefix)
    # Native wheels can load their own OpenMP DLL from a package-specific directory.
    for name in ("msvcp140.dll", "vcruntime140.dll"):
        local_dll = python_dir / name
        module = ctypes.WinDLL(name)
        path = ctypes.create_unicode_buffer(32768)
        length = get_module_path(module._handle, path, len(path))
        if not 0 < length < len(path) or not local_dll.is_file() or not local_dll.samefile(path.value):
            raise RuntimeError(f"Expected the bundled {name} at {local_dll}, found {path.value!r}.")
    print(f"[SenoQuant] Loaded the bundled Microsoft Visual C++ runtime from {python_dir}.", flush=True)


def check(java: Path) -> None:
    """Preflight the active environment without starting napari or modifying it."""
    from importlib.util import find_spec

    from check_java import configure_java, verify_loaded_java
    import scyjava

    for package in ("napari", "senoquant", "onnxruntime", "pip_system_certs"):
        if find_spec(package) is None:
            raise RuntimeError(f"Missing runtime dependency: {package}")
    home = configure_java(install=False)
    if java.resolve() != (home / "bin" / ("java.exe" if WINDOWS else "java")).resolve():
        raise RuntimeError(f"Unexpected Java launcher: {java}")
    # A separate JVM leaves Bio-Formats free to set the classpath during app launch.
    scyjava.start_jvm()
    verify_loaded_java(home)


def verify(profile: str) -> None:
    import sysconfig

    import numpy as np
    from onnx import TensorProto, helper
    import onnxruntime as ort
    import napari
    import senoquant
    import torch
    from qtpy import QtWidgets  # noqa: F401

    from check_java import configure_java, verify_java_and_bioformats

    if WINDOWS:
        verify_windows_crt()
    report_stage("Setting up Java and checking Bio-Formats...")
    java_home = configure_java()
    verify_java_and_bioformats(java_home)
    java = java_home / "bin" / ("java.exe" if WINDOWS else "java")
    (Path(sys.prefix) / "java-launcher").write_text(str(java) + "\n", encoding="utf-8")
    report_stage("Verifying ONNX Runtime...")
    if "CPUExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("ONNX Runtime CPU execution is unavailable.")
    tensor = [helper.make_tensor_value_info(name, TensorProto.FLOAT, [1]) for name in ("x", "y")]
    graph = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "smoke", tensor[:1], tensor[1:])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=9)
    session = ort.InferenceSession(model.SerializeToString(), providers=["CPUExecutionProvider"])
    np.testing.assert_array_equal(session.run(None, {"x": np.array([1], dtype=np.float32)})[0], [1])
    architecture = sysconfig.get_platform().rsplit("-", 1)[-1].lower()
    expected_arch = "amd64" if WINDOWS else "arm64"
    expected_cuda = "12.8" if profile == "windows-cu128" else None
    if architecture != expected_arch or torch.version.cuda != expected_cuda:
        raise RuntimeError(f"Unexpected {profile} runtime: {architecture}, torch {torch.__version__}.")
    if profile == "windows-cu128" and "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("The Windows x64 CUDA build of ONNX Runtime is missing.")
    print(f"[SenoQuant] Verified napari {napari.__version__}, SenoQuant {senoquant.__version__}, "
          f"PyTorch {torch.__version__}, and ONNX Runtime {ort.__version__}.", flush=True)


def managed_process_running(*roots: Path) -> bool:
    import psutil

    parent_ids = {os.getpid(), *(process.pid for process in psutil.Process().parents())}
    for process in psutil.process_iter(("exe", "cmdline")):
        if process.pid in parent_ids:
            continue
        info = process.info
        invocation = info["cmdline"] or ()
        for value in (info["exe"], *invocation[:1]):
            if value and Path(value).is_absolute() and any(Path(value).is_relative_to(root) for root in roots):
                return True
    return False


def preserve_models(source: Path, destination: Path) -> None:
    if not source.is_dir():
        return
    if redirected(source) or redirected(destination):
        raise RuntimeError("Model cache is redirected. Leaving the previous runtime in place.")
    if not destination.exists():
        # Move the entire tree together, including relative Hugging Face cache links.
        source.rename(destination)
        return
    # A new cache may exist if an old launcher was open during the initial upgrade.
    # Keep new files and only add missing legacy entries. Never traverse a redirected directory.
    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir() and not redirected(item) and not redirected(target) and target.is_dir():
            preserve_models(item, target)
        elif not target.exists() and not redirected(target):
            item.rename(target)


def cleanup(app_data: Path) -> None:
    runtime = app_data / "runtime"
    legacy = app_data / "env"
    if managed_process_running(runtime, legacy, app_data / "tools/python"):
        return
    if not redirected(legacy) and (legacy / "conda-meta").is_dir() and not redirected(legacy / "conda-meta"):
        retire_legacy(app_data, runtime, legacy)
    active = Path(sys.prefix)
    for candidate in (runtime / "envs").iterdir():
        if (candidate != active and ENVIRONMENT_NAME.fullmatch(candidate.name)
                and not redirected(candidate) and (candidate / ENV_MARKER).is_file()):
            remove_tree(candidate)


def retire_legacy(app_data: Path, runtime: Path, legacy: Path) -> None:
    preserve_models(legacy / "models", runtime / "models")
    # Retire the old tree before deleting files so a failed removal cannot be reused as an environment.
    retired = runtime / f"retired-{uuid4().hex[:12]}"
    legacy.rename(retired)
    tools = app_data / "tools"
    if not redirected(tools):
        old_tools = ("micromamba.exe", "micromamba.tar.bz2", "Library/bin/micromamba.exe") if WINDOWS else (
            "osx-arm64/micromamba", "micromamba",
        )
        for name in old_tools:
            tool = tools / name
            if not any(redirected(tools / parent) for parent in Path(name).parents):
                tool.unlink(missing_ok=True)
        info = tools / "info"
        if WINDOWS and not redirected(info) and (info / "index.json").is_file():
            if json.loads((info / "index.json").read_text(encoding="utf-8")).get("name") == "micromamba":
                remove_tree(info)
    for filename in ("installed_version", "installed_arch"):
        (app_data / filename).unlink(missing_ok=True)
    remove_tree(retired)
    print("[SenoQuant] Retired the previous installer environment.", flush=True)


if __name__ == "__main__":
    mode, target = sys.argv[1:]
    if mode == "check":
        check(Path(target))
    elif mode == "verify":
        verify(target)
    else:
        try:
            cleanup(Path(target))
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"[SenoQuant] Previous runtime cleanup deferred: {exc}", file=sys.stderr)
