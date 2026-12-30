# Installers

SenoQuant ships a per-user Windows `.exe` and an Apple Silicon macOS `.pkg`. Both package the SenoQuant wheel, uv, and hash-checked dependency manifests. Installation requires Internet access for Python dependencies and Temurin OpenJDK 21. Models download on first use.

## Build inputs

- `installer/prepare_runtime.py` builds the wheel with uv, verifies the bundled uv binary, and generates a dependency manifest for each supported runtime.
- `pyproject.toml` defines the application version and runtime requirements. `.python-version` pins CPython. `constraints.txt` pins the release dependencies, including the napari stack, NumPy, ONNX Runtime, PyTorch, and the StarDist extension.
- The Windows manifests name and hash the exact PyTorch, torchvision, and torchaudio wheels for CUDA 12.8 and CPU. Both use PyTorch 2.8.0, torchvision 0.23.0 and torchaudio 2.8.0. The Apple Silicon manifest uses native macOS wheels and targets macOS 14 or later.
- `scripts/development/runtime/` supplies the shared Temurin archive pins and napari launcher. The Windows launcher loads ONNX Runtime before Qt. All platforms select the managed JDK for JPype and BioFormats.

Install uv `0.13.5` on the build machine and run the platform commands below from the checkout. The scripts obtain the pinned Python automatically. Bundled uv uses the operating-system certificate store for downloads, and `pip-system-certs` provides system trust inside Python.

## Windows installer

Install ImageMagick and Inno Setup 6.7.4. Build the payload and compile the installer from PowerShell.

```powershell
.\installer\windows\build_windows_installer.ps1
& 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe' .\installer\windows\senoquant.iss
```

The payload is staged at `dist/windows-installer/senoquant/`. The installer is written to `installer/windows/Output/SenoQuant-Installer.exe`. The package retains its application ID, Start Menu shortcut, optional desktop shortcut, and default `%LOCALAPPDATA%\SenoQuant` install location.

The payload includes the exact x64 Python installed by uv on the build machine. Windows setup uses its concrete interpreter path because Inno Setup's process protection blocks traversal of uv's patch-upgrade junction. `post_install.ps1` uses bundled uv to create the private environment and sync the pinned dependencies. Inno Setup shows the worker's stages and live output under **Show details**. **Launch SenoQuant** is available when the worker succeeds and an active runtime exists. A bootstrap failure displays **SenoQuant setup incomplete** and exits with code `70`, including in silent setup. The **Open log** button opens the worker log in `%TEMP%`. The PowerShell transcript is also available at `post_install.log` in the application directory.

| Host | Python | Inference |
| --- | --- | --- |
| x64 Windows | x64 | CUDA 12.8 with CPU fallback |
| ARM64 Windows 11 24H2 or later | x64 emulation | CPU |

On x64, check `nvidia-smi` and use the managed interpreter to check `torch.cuda.is_available()` if GPU inference is unavailable. The managed PyTorch installation includes its CUDA runtime. If StarDist fails to load, confirm `senoquant-stardist-ext` is installed in the active environment.

Both Windows profiles use the x64 Microsoft Visual C++ runtime. The builder downloads a pinned Microsoft redistributable archive, checks its SHA-256 hash, and copies the release CRT and OpenMP DLLs beside the bundled Python executable. Setup verifies which DLLs the Python process loaded. The DLLs live in the application directory and are removed with the installer payload on uninstall. [Microsoft app-local redistribution documentation](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files#install-individual-redistributable-files)

The uninstaller shows the process check, runtime cleanup, and native app-file removal in its progress window. It checks processes started by the bundled base interpreter and stops before native app-file removal if the cleanup worker fails. The failure dialog links to the removal log in `%TEMP%`, which survives uninstall. Silent removal also returns a nonzero exit code on worker failure. Successful cleanup removes the managed runtime, model cache, setup transcript, and bytecode listed in the bundled Python cache manifest. The install folder is removed once empty. Files users saved alongside the app and datasets or exports outside runtime storage are preserved.

Setup and removal use the shared `progress_worker.iss` launcher to collect PowerShell output and keep **Show details** interactive while the worker runs. The native Windows installer tests check that the button opens and closes the panel before either worker exits.

## macOS installer

Build on a native Apple Silicon Mac. Install an icon converter, such as `librsvg`, before building.

```bash
brew install librsvg
bash installer/macos/build_macos_installer.sh
```

The build produces `dist/macos-installer/SenoQuant.app` and `dist/macos-installer/SenoQuant-Installer.pkg`. The package installs the app into `~/Applications/`. Opening it from Finder starts Terminal to show provisioning progress. The bundled uv downloads the exact Apple Silicon Python and installs the runtime in `~/Library/Application Support/SenoQuant/`.

For launch failures, check `~/Library/Application Support/SenoQuant/launch.log`. To run setup on its own, use the `post_install.sh` script in the app's Resources directory.

```bash
bash "$HOME/Applications/SenoQuant.app/Contents/Resources/post_install.sh"
```

## Upgrades and validation

Each runtime lives under `runtime/envs/` in the installer-managed data directory. The `runtime/active` file identifies the active environment. Both installers download the pinned Bio-Formats 8.5.0 JAR from OME's GitHub release. If that connection fails, setup retries from `downloads.openmicroscopy.org`. The same SHA-256 check applies to both sources. A mismatch stops setup. Setup validates Python imports, reads a calibrated image through BioFormats on the managed JVM, and runs an ONNX CPU inference before switching the active environment. If a replacement fails during launch, the launcher can use the previous verified uv environment. Upgrades carry forward the previous installer's model files into `runtime/models/`. Setup waits to retire old files until their Python processes have closed.

Each launcher checks the managed JVM in a separate process, verifies Java 21 and its home, then starts napari with the same pinned JVM library. Bio-Formats supplies its classpath when the reader starts. If the check fails, the installer provisions and verifies a new environment before activating it.

Run `launch_senoquant.ps1 -SmokeTest` on Windows or `launch_senoquant.sh --smoke-test` on macOS. Both modes load the SenoQuant widget in a hidden napari viewer and verify calibrated OME-TIFF pixels, channel names and physical sizes. CI launches twice with an invalid inherited `JAVA_HOME` and checks that the active environment stays the same.

The installer workflows build on pull requests that touch installer inputs, on manual dispatch, and on release publication. Windows CI runs the `.exe` on x64 and ARM64 and checks uninstall. The smoke test uses Qt's software OpenGL renderer for Qt, PyOpenGL and VisPy inside the disposable Windows environment. This setup applies only to CI. macOS CI expands the `.pkg` and provisions its packaged runtime on Apple Silicon. The release workflows attach the packages after these checks pass.

The Windows x64 installer baseline is in `tests/installer/scientific_baseline_windows_x64.json`. It was recorded with the legacy bootstrap from commit `848d504`, using the packaged CUDA 12.1 wheels on an RTX 3090. It captures 2D and 3D OME-TIFF calibration, model hashes, StarDist masks, U-FISH spot locations, and CSV exports. Both models selected ONNX CUDA with CPU fallback. A direct BioFormats check of the fixture failed in the baseline, and the application used its TIFF fallback.

From the repository root, run the fixture against the installed runtime. On Windows, set `$app` to the application install directory first.

```powershell
$generation = (Get-Content -LiteralPath "$app\runtime\active" -Raw).Trim()
$env:SENOQUANT_MODEL_DIR = "$app\runtime\models"
& "$app\runtime\envs\$generation\Scripts\python.exe" -m scripts.development.scientific_baseline `
    .codex-cache\installer-science.json --managed-java --expect-bioformats `
    --compare tests\installer\scientific_baseline_windows_x64.json
```

The comparison includes the package versions and execution providers. On the current CUDA 12.8 installer it reports a package difference against the historical CUDA 12.1 capture. Review any differences in masks and exported measurements separately. Keep the original capture for comparison. The development fixtures and a CPU inference smoke test cover the CPU path separately.
