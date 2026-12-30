# Development and manual installation

## Automated development setup

Install [uv 0.13.5](https://docs.astral.sh/uv/getting-started/installation/). The setup scripts sync the locked Python environment, download Eclipse Temurin OpenJDK `21.0.13.1+2` and OME's Bio-Formats `8.5.0` JAR, and verify both through JPype by reading a calibrated image. Setup checks the SHA-256 digests and reuses the files cached in the virtual environment.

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

The Windows x64 reference in `tests/development/scientific_baseline_windows_x64.json` records the Conda-based development environment at commit `3448773` with Python 3.11.18. The fixtures exercise 2D and anisotropic 3D OME-TIFF loading, real StarDist and U-FISH inference, and marker and spot CSV exports. New reports identify the application release in `senoquant_version` and record readers, calibration, actual ONNX execution providers, checkpoint hashes, label masks and geometry, and table contents. CSV fixture paths are relative to the fixture directory.

Compare on the same platform and backend. The Windows reference uses CPU inference with Java 11.0.33 and OME-TIFF metadata after BioFormats failed to load a Java dependency. Use `--managed-java` to exercise the launcher's JDK 21 and `--expect-bioformats` to require BioFormats as the metadata source. The comparison checks pixels, calibration, model hashes, masks, and exports against the reference. The reference retains PyTorch 2.5.1, so the upgrade to 2.8.0 produces a package difference even when the scientific outputs agree. The first uncached run can download the pinned ONNX files.

```bash
uv run --locked python -m scripts.development.scientific_baseline .codex-cache/science-uv.json --managed-java --expect-bioformats --compare tests/development/scientific_baseline_windows_x64.json
```

Default downloads from `HaamsRee/senoquant-models` use revision `6fb2fa5c7cde4d174a25be4e2f560b35685ff437`. An explicit revision or a custom `SENOQUANT_MODEL_REPO` can select other weights.

## Install a published release

Install [uv 0.13.5](https://docs.astral.sh/uv/getting-started/installation/) and create a directory for the installation. Choose a version from the [PyPI release history](https://pypi.org/project/senoquant/#history) and put that release's `constraints.txt` from its [GitHub tag](https://github.com/HaamsRee/senoquant/tags) in the installation directory.

### Create the environment

In the installation directory, run the following commands. Replace `VERSION` with the PyPI version you chose.

```bash
uv venv --managed-python --python 3.11.17
uv pip install --python .venv --system-certs --constraint constraints.txt pip pip-system-certs "napari[all]" "senoquant==VERSION"
```

On Windows ARM64, use `--python cpython-3.11.17-windows-x86_64` in the first command. This uses the x64 environment through Windows 11 24H2 emulation.

`--system-certs` enables system trust for uv downloads. `pip-system-certs` enables system trust when Python starts, including for downloads made by SenoQuant. SenoQuant checks that certificate and hostname verification are enabled.

On Windows, manual installations use the x64 [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170#visual-c-v14-redistributable). For CUDA acceleration on x64 Windows, use the [Windows installer](../user/installation.md#windows) or choose a CUDA build using the [PyTorch installation instructions](https://pytorch.org/get-started/locally/).

### Set up Java for BioFormats

Install [Temurin OpenJDK 21](https://adoptium.net/installation/) for the architecture of your Python environment. In the shell you use to launch SenoQuant, set `JAVA_HOME` to the JDK directory and put its `bin` directory first on `PATH`.

SenoQuant downloads and verifies the official Bio-Formats JAR on the first read that uses it in a manual installation. This downloads about 54 MB once per environment. Subsequent reads use the cached JAR.

```powershell
# Windows PowerShell. Use your installed JDK path.
$env:JAVA_HOME = 'C:\path\to\jdk-21'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
```

```bash
# macOS
export JAVA_HOME="$(/usr/libexec/java_home -v 21)"
export PATH="$JAVA_HOME/bin:$PATH"
```

```bash
# Linux. Use your installed JDK path.
export JAVA_HOME=/path/to/jdk-21
export PATH="$JAVA_HOME/bin:$PATH"
```

### Launch a published release

From the installation directory, run the following command in the shell you configured for Java. It selects your JDK and loads ONNX Runtime before napari starts.

```bash
uv run --no-project --python .venv python -c "import onnxruntime, scyjava; scyjava.config.set_java_constraints(fetch='never', version='21'); from napari.__main__ import main; main()" --with senoquant
```

The first use of a model can download several GB from Hugging Face. Keep the terminal open while napari runs to see its status and messages.
