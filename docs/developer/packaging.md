# Packaging and releases

SenoQuant is a setuptools-based Python package with a separate compiled
extension for StarDist NMS and 3D label rendering. The project provides
native installers for Windows and macOS.

## Core package

- Metadata lives in `pyproject.toml`.
- Version is centralized in `pyproject.toml` and read by all build systems.
- The plugin exposes napari entry points via `src/senoquant/napari.yaml`.

## Native installers

The native installers bundle uv, the SenoQuant wheel, and hash-checked runtime dependency manifests.

- **Windows.** The Inno Setup `.exe` includes pinned x64 Python and the Visual C++ runtime. Setup installs the Python dependencies and provisions OpenJDK 21. [Windows installer](installer.md#windows-installer)
- **macOS.** The Apple Silicon `.pkg` installs the app in `~/Applications`. First launch provisions pinned Python, its dependencies, and OpenJDK 21. [macOS installer](installer.md#macos-installer)

GitHub Actions builds and smoke-tests both installers before attaching them to releases.

## StarDist extension

Source for the compiled extension lives in `stardist_ext/`.
The extension publishes CPython 3.11 and 3.12 wheels on PyPI. The documented SenoQuant development and installer workflows use Python 3.11. [StarDist extension release files](https://pypi.org/project/senoquant-stardist-ext/0.1.4/#files)

With a C/C++ compiler available, build the extension from the repository root and install the wheel into the development environment. In the install command, replace `WHEEL_FILENAME` with the generated filename.

```bash
uv build --wheel --out-dir wheelhouse ./stardist_ext
uv pip install --python .venv ./wheelhouse/WHEEL_FILENAME
```

Use `uv run --no-sync` to test the local wheel in `.venv`.

The main package depends on `senoquant-stardist-ext`, so distribution
pipelines should ensure wheels are built for target platforms and uploaded
to PyPI.
