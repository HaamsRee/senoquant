# Installation

SenoQuant targets Python 3.11 and is designed to run inside [napari](https://napari.org/stable/index.html).

## System requirements

Before installing, make sure your system meets these requirements:

- A 64-bit operating system.
- A stable internet connection for first-time setup and model downloads.
- Several GB of free disk space for SenoQuant and its downloaded models.

### Platform support

- **Windows installer** supports x64 Windows. On PCs with an ARM processor, use Windows 11 24H2 or later.
- **macOS installer**: Apple Silicon Macs running macOS 14 or later, using native `arm64`. Intel Macs and Rosetta are unsupported.
- **Linux x86_64**: Use the [manual uv installation](#manual-installation).

### Python and graphics

- **Manual installs** require Python 3.11.
- **Windows** can use GPU acceleration when a compatible PyTorch/CUDA setup is available.
- **Windows PCs with ARM processors** use the CPU for analysis.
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

Both installers manage OpenJDK 21 for Bio-Formats. You can leave your system Java and `JAVA_HOME` unchanged. If the managed JVM fails its startup check, SenoQuant tries to prepare a replacement environment. Stay online while setup runs.

### Windows

#### Install

1. Download **SenoQuant-Installer.exe** from the [latest GitHub release](https://github.com/HaamsRee/senoquant/releases).
2. Open the installer and follow the prompts.
3. Watch progress in the installer window. Select **Show details** to see what setup is doing.
4. When setup succeeds, select **Launch SenoQuant**. To open it later, use the Start menu or double-click the SenoQuant desktop icon if you chose **Create a desktop icon** during setup.

#### If installation fails

If you see **SenoQuant setup incomplete**, select **Open log** to see what went wrong. Check your internet connection and free disk space, then run the installer again. If it fails again, include the log when you [report the issue](https://github.com/HaamsRee/senoquant/issues).

#### Uninstall on Windows

1. Close SenoQuant.
2. Open **Settings > Apps > Installed apps**, find **SenoQuant**, and select **Uninstall**.
3. Watch progress in the uninstall window. Select **Show details** to see what is being removed.

Uninstall removes SenoQuant and its downloaded models. It removes the install folder if it is empty. Images and analysis results you saved alongside the app or in other folders are kept.

If you see **Removal incomplete**, select **Open log** for details. Close any SenoQuant windows that are still open, then try uninstalling again.

### macOS

The **macOS installer** provides a native PKG installer that sets up SenoQuant with all dependencies.

1. Download the **macOS installer** (`.pkg`) from the [latest GitHub Release](https://github.com/HaamsRee/senoquant/releases).
2. Double-click the PKG file and follow the installation prompts.
3. The app installs to `~/Applications/SenoQuant.app`.
4. Launch **SenoQuant** from Spotlight, Launchpad, or your Applications folder.

> The first time you open SenoQuant, a Terminal window shows setup progress. Leave it open until SenoQuant starts. Setup may take **5–10 minutes**, depending on your internet connection.

> The Python environment, downloaded models, and logs are stored in `~/Library/Application Support/SenoQuant/`, while the app bundle remains at `~/Applications/SenoQuant.app`. Application upgrades retain downloaded models.

If startup fails on macOS, use **Go → Go to Folder** in Finder to open `~/Library/Application Support/SenoQuant/` and check `launch.log`. Remove personal paths or credentials before sharing the log.

## Manual installation

To install a published release on Windows, macOS, or Linux, follow the [manual uv instructions](../developer/installation.md#install-a-published-release). For a source checkout, use the [development setup scripts](../developer/installation.md#automated-development-setup).

For CUDA acceleration on x64 Windows, use the [Windows installer](#windows) or select a CUDA build using the [PyTorch installation instructions](https://pytorch.org/get-started/locally/).
