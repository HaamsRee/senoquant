# Contributing

Thank you for your interest in contributing to SenoQuant. This guide helps you set up a development environment and follow the project workflow.

## Development setup

### Environment creation

Use the setup script for your operating system from the repository root:

```powershell
# Windows
.\scripts\development\setup_windows.ps1
```

```bash
# macOS
bash scripts/development/setup_macos.sh

# Linux
bash scripts/development/setup_linux.sh
```

The scripts sync the locked uv environment, install SenoQuant in editable mode, and provision OpenJDK 21. See the [development installation guide](installation.md#automated-development-setup) for platform support and Windows ARM64 behavior.

### Verify installation

Launch napari with the plugin enabled.

```bash
uv run --locked python scripts/development/runtime/launch_napari.py --with senoquant
```

Verify that the SenoQuant dock widget opens.

## Testing

### Running tests

The project uses `pytest` with an 80% coverage requirement.

```bash
uv run --locked python -m pytest -q
```

### Test configuration

- **Config file**: `pytest.ini` specifies coverage thresholds and test discovery.
- **Fixtures**: `tests/conftest.py` provides stubs for headless GUI dependencies (DummySignal and mock napari layers).
- **Coverage**: Tests require at least 80% line coverage for the sources included by `.coveragerc`.

### Writing tests

When adding new functionality:

1. **Create test modules** in the corresponding `tests/` subdirectory.
2. **Use fixtures** from `conftest.py` for napari layer mocks.
3. **Leverage `tmp_path`** for isolated file operations.
4. **Mock external dependencies** (BioIO and Qt signals) where appropriate.

Example test structure:

```python
def test_new_feature(tmp_path):
    # Arrange.
    test_file = tmp_path / "test.tif"
    test_file.write_bytes(b"fake data")

    # Act.
    result = my_function(test_file)

    # Assert.
    assert result is not None
```

### Headless testing

Tests run without a display server.

- Qt dependencies are stubbed in `conftest.py`.
- Avoid importing GUI modules at top level in test files.
- Use the existing Qt stubs and widget smoke tests for headless UI wiring checks.

## Documentation

### Building documentation locally

Serve documentation locally for live preview.

```bash
uv run --locked --group docs mkdocs serve
```

Visit `http://127.0.0.1:8000` to view the docs.

Build the static site.

```bash
uv run --locked --group docs mkdocs build
```

Build strictly before publishing changes.

```bash
uv run --locked --group docs mkdocs build --strict
```

### Versioned documentation

Published documentation is versioned with `mike`.

- Pushes to `main` or `master` publish the `dev` documentation version.
- Published GitHub releases deploy a named docs version, update the `latest` alias, and make `latest` the default route. The workflow strips the `senoquant-v` prefix from application release tags.
- The version selector shows `dev` above ordinary release versions. The newest release is marked with the `latest` alias in the selector.
- Manual runs of the Docs workflow can backfill a version or move aliases through the workflow inputs.

Use `uv run --locked --group docs mike serve` to preview the version selector locally.
Do not use `mkdocs gh-deploy`; it bypasses the version manifest and aliases managed by `mike`.

### Documentation structure

- **User guide** (`docs/user/`): End-user documentation for each plugin tab.
- **Developer guide** (`docs/developer/`): Architecture, models, features, and contribution details.
- **API reference** (`docs/api/`): The checked-in index selects the objects that mkdocstrings renders from source docstrings.

### Writing documentation

- Use **Markdown** with Material for MkDocs extensions.
- Include **code examples** with proper syntax highlighting.
- Add **screenshots** to `docs/assets/` for UI documentation.
- Use repository-relative paths in code spans, or link to a GitHub source URL when citing a specific line.

## Code conventions

### Style guidelines

- **Type hints**: Use modern Python 3.11+ type annotations.
- **Docstrings**: Use NumPy style for public APIs.
- **Imports**: Use absolute imports from `senoquant`.
- **File paths**: Use `pathlib.Path` instead of string paths.

### Architecture patterns

- **Frontend/backend split**: Each tab has `frontend.py` (Qt UI) and `backend.py` (pure logic).
- **Settings schema**: For segmentation/spots, keep `details.json` compatible with `src/senoquant/utils/model_details.schema.json`.
- **Model discovery**:
  - Segmentation/spots use `models/<name>/details.json` + `model.py`.
  - Prediction uses `models/<name>/model.py` (no `details.json` required).
- **Dataclasses**: Use `@dataclass(slots=True)` for config objects.

### Naming conventions

- **Segmentation outputs**: `<image>_<model>_nuc_labels` or `<image>_<model>_cyto_labels`.
- **Spot outputs**: `<image>_<detector>_spot_labels`.
- **Private methods**: Prefix with `_` (for example, `_compute_internal()`).
- **Signals**: Qt signals use past tense (for example, `segmentation_completed` and `error_occurred`).

## Dependencies

### Core dependencies

- **napari and Qt**: The locked development environment and the native installers use napari with PyQt6. The package's `all` extra also installs napari.
- **BioIO**: Format-agnostic image reader with 50+ plugins.
- **ONNX Runtime**: For StarDist model inference.

### Optional dependencies

Defined in `pyproject.toml`:

- `.[all]`: Full stack including napari and optional dependencies.

## Extending SenoQuant

### Segmentation model

1. **Create folder**: `src/senoquant/tabs/segmentation/models/my_model/`.
2. **Add metadata**: `details.json` with model info, tasks, and settings.
3. **Implement logic**: `model.py` subclassing `SenoQuantSegmentationModel`.
4. **Test**: Verify the model appears in the Segmentation tab dropdown.

See [Models & Detectors](models.md) for the detailed guide.

### Spot detector

Use the same pattern as segmentation models under `src/senoquant/tabs/spots/models/`.

### Prediction model

1. **Create folder**: `src/senoquant/tabs/prediction/models/my_model/`.
2. **Implement logic**: `model.py` subclassing `SenoQuantPredictionModel`.
3. **Provide UI hooks**: implement `build_widget()` + `collect_widget_settings()`.
4. **Return layers**: implement `run()` to return napari-compatible layer specs.

See [Prediction models](prediction.md) for the detailed guide.

### Quantification feature

1. **Create module**: `src/senoquant/tabs/quantification/features/my_feature/`.
2. **Define data class**: Subclass `FeatureData` for configuration state.
3. **Implement feature**: Subclass `SenoQuantFeature` with `build()` and `export()` methods.
4. **Register**: Add to `FEATURE_DATA_FACTORY` in `features/__init__.py`.
5. **Batch settings bundles**: Update batch feature serialize/deserialize cases in `src/senoquant/tabs/batch/config.py`.

See [Quantification features](quantification-features.md) for the detailed guide.

### Visualization plot

1. **Create module**: `src/senoquant/tabs/visualization/plots/my_plot.py`.
2. **Define plot class**: Subclass `SenoQuantPlot` with `plot_type` and `order`.
3. **Implement output**: Write files in `plot(temp_dir, input_path, export_format, ...)`.
4. **Register typed data**: Add custom `PlotData` class to `PLOT_DATA_FACTORY` when needed.
5. **Test**: Add handler and backend tests under `tests/senoquant/tabs/visualization/`.

See [Visualization tab](visualization.md) for implementation details.

### New tab

Create a new tab package under `src/senoquant/tabs/`, export it from `src/senoquant/tabs/__init__.py`, and wire it into `src/senoquant/_widget.py`.

See [Adding tabs](adding-tabs.md) for the full wiring checklist.

## Submitting changes

### Pull request checklist

- [ ] Tests pass locally (`uv run --locked python -m pytest -q`).
- [ ] Code follows style conventions.
- [ ] New features have test coverage.
- [ ] Documentation is updated (user docs, docstrings, and developer guides).
- [ ] No breaking changes to the batch config format (maintain backward compatibility).

### Commit messages

Use descriptive commit messages.

```text
Improve U-FISH spot detector threshold behavior

- Adjust threshold handling for edge cases.
- Update detector settings help text.
- Add regression tests for low-signal images.
```

## Common pitfalls

1. **Converter dependency conflicts**: Use the separate environment in the [StarDist ONNX guide](stardist-onnx.md).
2. **Headless testing**: `conftest.py` stubs handle missing Qt/napari; avoid top-level GUI imports in test files.
3. **Model not discovered**:
   - Segmentation/Spots: check folder naming and confirm `details.json` exists.
   - Prediction: check folder naming and confirm `model.py` defines a `SenoQuantPredictionModel` subclass.
4. **Batch quantification failures**: Verify the `BatchViewer` shim has correct layer names.

## Getting help

- **GitHub issues**: Report bugs or request features.
- **Discussions**: Ask questions or share use cases.
- **Documentation**: Consult the user and developer guides.

## License

SenoQuant is released under the BSD 3-Clause License. By contributing, you agree to license your contributions under the same license.
