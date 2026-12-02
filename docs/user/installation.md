# Installation

SenoQuant targets Python 3.11 and is designed to run inside [napari](https://napari.org/stable/index.html).

## System requirements

Before installing, make sure your system meets these requirements:

- A 64-bit operating system.
- A stable internet connection for first-time setup and model downloads.
- Enough free disk space for the Python environment, dependencies, and cached models (several GB).

### Platform support

- **Windows installer**: x64 Windows, plus Windows ARM64 through x64 emulation on Windows 11 24H2 or later.
- **macOS installer**: Apple Silicon Macs running macOS 14 or later, using native `arm64`. Intel Macs and Rosetta are unsupported.
- **Linux x86_64**: Use the [manual uv installation](#manual-installation).

### Runtime notes

- **Manual installs** require Python 3.11.
- **Windows** can use GPU acceleration when a compatible PyTorch/CUDA setup is available.
- **Windows ARM64** uses CPU inference through the emulated x64 runtime; CUDA and NPU acceleration are not enabled.
- **Apple Silicon** acceleration depends on the model. For example, Cellpose can use MPS when available.

### Recommended hardware

These are practical recommendations for smooth use. They are not strict hard limits.

- **CPU**: 8 cores (or better) is recommended. 4 cores is workable for small 2D datasets.
- **System RAM**:
  - 16 GB minimum for light 2D work.
  - 32 GB recommended for routine multi-channel analysis.
  - 64 GB or more recommended for large 3D stacks and batch processing.
- **Discrete GPU (Windows/Linux, recommended)**:
  - NVIDIA GPU with CUDA support.
  - 8 GB VRAM recommended for most 2D workflows.
  - 12 GB or more VRAM recommended for larger images, 3D workflows, or high-throughput batch runs.
- **Storage**: SSD strongly recommended, with at least 50-100 GB free for environments, model cache, and outputs.

Reference build targets:

- **Good baseline workstation**: 8-core CPU, 32 GB RAM, NVIDIA RTX-class GPU with 8 GB VRAM.
- **Heavy 3D or high-throughput batch workstation**: 12+ core CPU, 64 GB RAM, NVIDIA RTX-class GPU with 12-24 GB VRAM.

## Installer (recommended)

### Windows

The **Windows installer** is the easiest and most reliable way to install SenoQuant on Windows.

1. Download the **Windows installer** (`.exe`) from the [latest GitHub Release](https://github.com/HaamsRee/senoquant/releases).
2. Run the installer and choose an install location (user profile locations like LocalAppData are recommended).
3. After installation completes, launch **SenoQuant** from the Start Menu or the desktop icon.

> **Note:** The installer uses bundled uv to set up a private Python environment, includes the Microsoft Visual C++ runtime, and downloads OpenJDK 21 automatically. On x64 Windows it installs CUDA-enabled PyTorch with CPU fallback.

On Windows ARM64, the same installer detects the host architecture and installs an x64 CPU runtime. Windows 11 runs this environment through x64 emulation. Windows 11 24H2 (build 26100) or later is required; native ARM64, CUDA, and NPU execution are not currently supported.

> The first launch of napari and the SenoQuant plugin will be slower as napari initializes. The first use of a model may also download several gigabytes from Hugging Face. The installer keeps these models in a private cache and carries them forward on upgrade.

#### Uninstall on Windows

Close SenoQuant, then open **Settings > Apps > Installed apps**, find **SenoQuant**, and select **Uninstall**. The uninstaller removes the installer-managed Python environment, its dependencies, downloaded models, and the installation log.

The uninstaller does not remove datasets, analysis exports, settings stored outside the install directory, or caches shared with other applications. If SenoQuant's managed Python process is still running, uninstall stops and asks you to close it first.

### macOS

The **macOS installer** provides a native PKG installer that sets up SenoQuant with all dependencies.

1. Download the **macOS installer** (`.pkg`) from the [latest GitHub Release](https://github.com/HaamsRee/senoquant/releases).
2. Double-click the PKG file and follow the installation prompts.
3. The app installs to `~/Applications/SenoQuant.app`.
4. Launch **SenoQuant** from Spotlight, Launchpad, or your Applications folder.

> **Note:** On first launch, a Terminal window opens showing installation progress. The initial setup uses bundled uv to install the pinned Python runtime and dependencies, and downloads OpenJDK 21. This may take **5-10 minutes** depending on your internet connection. Subsequent launches will be much faster.

> The Python environment, downloaded models, and logs are stored in `~/Library/Application Support/SenoQuant/`, while the app bundle remains at `~/Applications/SenoQuant.app`. Application upgrades retain downloaded models.

## Manual installation

To install a published release on Windows, macOS, or Linux, follow the [manual uv instructions](../developer/installation.md#install-a-published-release). For a source checkout, use the [development setup scripts](../developer/installation.md#automated-development-setup).

For CUDA acceleration on x64 Windows, use the [Windows installer](#windows) or select a CUDA build using the [PyTorch installation instructions](https://pytorch.org/get-started/locally/).
