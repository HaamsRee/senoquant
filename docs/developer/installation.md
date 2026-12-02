# Development and manual installation

## Automated development setup

Install [uv 0.13.5](https://docs.astral.sh/uv/getting-started/installation/). The setup scripts sync the locked Python environment, download Eclipse Temurin OpenJDK `21.0.13.1+2` for the Python architecture, and verify it through JPype. Setup checks the archive's SHA-256 digest and reuses the JDK cached inside the virtual environment on subsequent runs.

From the repository root, run the script for your platform.

```powershell
.\scripts\development\setup_windows.ps1
```

```bash
# Apple Silicon macOS
bash scripts/development/setup_macos.sh

# Linux x86_64
bash scripts/development/setup_linux.sh
```

The default environment is `.venv` in the checkout. To use another path for setup and subsequent commands, set `UV_PROJECT_ENVIRONMENT` before running the script.

Windows ARM64 requires Windows 11 24H2 or newer. The Windows script selects x64 Python and x64 Java through emulation. Set `$env:UV_PYTHON_ARCH = 'x86_64'` in PowerShell before running subsequent uv commands.

```bash
uv run --locked python -m pytest -q
uv run --locked python scripts/development/runtime/launch_napari.py --with senoquant
```

The development launcher selects the managed JDK for BioFormats and initializes ONNX Runtime before Qt on Windows. It sets `JAVA_HOME` and `PATH` for its own process.

## Development installation

To install without the setup scripts, use the same prerequisites and run these commands from the repository root. On Windows ARM64, add `--python cpython-3.11.17-windows-x86_64` to the sync command or use the Windows setup script.

```bash
uv sync --locked --managed-python --system-certs
uv run --no-sync python scripts/development/runtime/check_java.py
```

The `dev` group includes napari and the `test` group. CI installs the `test` group and the editable project for headless tests. The lock preserves the versions in `constraints.txt`. Update the lock and the release constraints together for intentional dependency upgrades.

## Scientific baseline

The Windows x64 reference in `tests/development/scientific_baseline_windows_x64.json` was captured with Python 3.11.18 from the pre-migration Conda environment at commit `3448773`. The fixtures exercise 2D and anisotropic 3D OME-TIFF loading, real StarDist and U-FISH inference, and marker and spot CSV exports. The report records readers, calibration, actual ONNX execution providers, checkpoint hashes, label masks and geometry, and table contents. CSV fixture paths are relative to the fixture directory.

Compare on the same platform and backend. The Windows reference uses CPU inference. SciJava selected Java 11.0.33, and the reader used OME-TIFF metadata after BioFormats failed to load a Java dependency. Use `--managed-java` to exercise the launcher's JDK 21 and allow the intentional Java version difference while comparing the scientific outputs. The first uncached run can download the pinned ONNX files.

```bash
uv run --locked python -m scripts.development.scientific_baseline .codex-cache/science-uv.json --managed-java --compare tests/development/scientific_baseline_windows_x64.json
```

Default downloads from `HaamsRee/senoquant-models` use revision `6fb2fa5c7cde4d174a25be4e2f560b35685ff437`. An explicit revision or a custom `SENOQUANT_MODEL_REPO` can select other weights.

## Install a published release

These commands install the package from PyPI in a separate environment.

## Create an environment

In your terminal (Command Prompt/PowerShell on Windows, Terminal on macOS/Linux), create and activate a new conda environment with Python 3.11.

```bash
conda create -n senoquant -c conda-forge python=3.11 "pip>=26.2.2" "conda-forge::ca-certificates>=2026.10.19" "conda-forge::certifi>=2026.10.19"
conda activate senoquant
```

You should see `(senoquant)` at the beginning of your terminal prompt, indicating that the environment is active.

## Install uv and napari

For `1.0.0b14`, download the release's [constraints.txt](https://raw.githubusercontent.com/HaamsRee/senoquant/senoquant-v1.0.0-beta14/constraints.txt) into your current directory before continuing. Use this file with every installation command below to retain the shared scientific dependency versions.

We strongly recommend using `uv` instead of `pip` because standard pip often has difficulty solving complex dependencies. `uv` is also *much* faster.

```bash
python -m pip install --constraint constraints.txt uv
uv pip install --system-certs --constraint constraints.txt pip-system-certs
uv pip install --system-certs --constraint constraints.txt "napari[all]"
```

> **Note:** `pip-system-certs` enables Python to use your system's certificate store for SSL verification. This helps avoid certificate errors when downloading packages or models, especially on corporate networks or systems with custom certificate authorities.
> The bundled installers also run `uv` with `--system-certs` and clear `SSL_CERT_FILE` / `SSL_CERT_DIR` inside the micromamba child process so package downloads use the OS trust store during post-install setup.

Alternatively, using standard `pip`:

```bash
python -m pip install --constraint constraints.txt "napari[all]"
```

## Install SenoQuant

```bash
uv pip install --system-certs --constraint constraints.txt "senoquant==1.0.0b14"
```

SenoQuant requires `pip-system-certs`, which is installed as a runtime dependency.
Restart Python/napari after installing it. The plugin checks system-trust
initialization before loading and stops with an error if the default SSL context
is unavailable or certificate/hostname verification is disabled. This also applies
to offline use.

Alternatively, using standard `pip` (not recommended. This might be fine for napari, but often fails for SenoQuant):

```bash
python -m pip install --constraint constraints.txt "senoquant==1.0.0b14"
```

> **Warning (Windows):** Installing via `pip`/`uv` may not pull a GPU-enabled PyTorch build on Windows. If you need GPU acceleration, use the [Windows installer](../user/installation.md#windows) instead. Or, troubleshoot PyTorch installation manually by following the [official PyTorch instructions](https://pytorch.org/get-started/locally/).

### BioFormats (Java) setup

SenoQuant uses format-specific BioIO readers (for example `bioio-czi`, `bioio-ome-tiff`, and `bioio-ome-zarr`) for fast data loading and uses BioFormats via `bioio-bioformats` for metadata extraction when available. BioFormats requires Java. The bundled installers install OpenJDK, JPype, and scyjava into their dedicated environments; manual conda installs should include `openjdk`, `jpype1`, and `scyjava`.

If you get a `JVMNotFoundException` when reading images, set `JAVA_HOME` manually:

- **macOS/Linux:** `export JAVA_HOME=$CONDA_PREFIX`
- **Windows:** `set JAVA_HOME=%CONDA_PREFIX%\Library`

### Optional dependencies

- `uv pip install --system-certs --constraint constraints.txt "senoquant[all]==1.0.0b14"` for full stack.

## Launch

Start napari from your terminal:

```bash
napari --with senoquant
```

> The first launch of napari and the SenoQuant plugin will be slower as napari initializes and SenoQuant downloads model files (a few GBs) from Hugging Face. Subsequent launches will be faster as models are cached locally.

> Make sure the terminal remains open while using napari to keep it running. The terminal also displays useful info/warning/error messages.
