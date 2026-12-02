# SenoQuant macOS installer

Build on an Apple Silicon Mac running macOS 14 or later. Install uv `0.13.5` and an icon converter such as `librsvg`, then run the build from the repository root.

```bash
brew install librsvg
bash installer/macos/build_macos_installer.sh
```

The build creates `dist/macos-installer/SenoQuant-Installer.pkg` and `dist/macos-installer/SenoQuant.app`. The package installs the app in `~/Applications/`.

On first launch, Terminal shows the progress as bundled uv installs the pinned Python runtime and dependencies. Setup provisions Temurin OpenJDK 21 for BioFormats. The app keeps runtime data, downloaded models, and logs in `~/Library/Application Support/SenoQuant/`. Upgrades retain downloaded models.

For more details, see the [installer developer guide](../../docs/developer/installer.md).
