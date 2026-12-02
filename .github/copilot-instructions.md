# SenoQuant Developer Guide for AI Agents

## Project Overview

SenoQuant is a napari plugin for spatial quantification of senescence markers in tissue imaging. It's a Qt-based tabbed UI with segmentation (StarDist/Cellpose ONNX models), spot detection, and quantification features.

**Key stack:** Python 3.11, napari, QtPy, BioIO readers, ONNX Runtime, `scikit-image`, `scipy`

## Architecture

### Tab-Based UI Structure

The main widget (`src/senoquant/_widget.py`) composes eight tabs.

- **SenNet Portal** → dataset discovery and downloads
- **Segmentation** → nuclear/cytoplasmic segmentation
- **Spots** → spot detection with RMP and U-FISH
- **Prediction** → model-defined controls and output layers
- **Quantification** → feature extraction (markers, spots, ROI)
- **Visualization** → visualization and inspection tools
- **Batch** → automated processing pipeline
- **Settings** → save and load Segmentation, Spots, and Batch settings bundles

Each tab follows **frontend/backend split**:
- `frontend.py` → Qt UI (QWidget construction, signals)
- `backend.py` → pure Python logic (model discovery, processing)

### Plugin-Based Model Discovery

**Segmentation models:** `src/senoquant/tabs/segmentation/models/<model_name>/`
- `details.json` → metadata (name, version, tasks, UI settings schema)
- `model.py` → runnable subclass of `SenoQuantSegmentationModel`
- The backend scans model folders for manifests and loads the implementation when needed.

**Spot detectors:** `src/senoquant/tabs/spots/models/<detector_name>/`
- `details.json` describes the detector and `model.py` defines a `SenoQuantSpotDetector` subclass.

**Quantification features:** `src/senoquant/tabs/quantification/features/<feature>/`
- Subclass `SenoQuantFeature`, define `feature_type` and `order`
- Registry built via dynamic import scanning (`get_feature_registry()`)

### Batch Processing Pipeline

[`BatchBackend.process_folder()`](../src/senoquant/tabs/batch/backend.py) orchestrates these steps.

1. Enumerate input files + resolve channel names to indices
2. Run segmentation tasks (nuclear/cytoplasmic) if enabled
3. Run spot detection for selected channels
4. Build lightweight `BatchViewer` shim → run quantification
5. Write masks and quantification outputs to disk
6. Persist the effective batch job in `senoquant_settings.json`

Batch config is serialized/deserialized via `BatchJobConfig` dataclasses in [config.py](../src/senoquant/tabs/batch/config.py).

### BioIO Reader Integration

Reader in [`src/senoquant/reader/core.py`](../src/senoquant/reader/core.py):
- Uses `BioImage.determine_plugin()` to validate files
- Creates napari layers for the selected scenes and their channels, using OME colors when available and a default colormap cycle as a fallback.
- Supports multi-scene files when BioIO detects multiple scenes

## Development Workflows

### Environment Setup
Use uv 0.13.5 and run your platform setup script from `scripts/development/`. The script provisions OpenJDK 21 in the virtual environment.
```bash
uv sync --locked --managed-python --system-certs
uv run --no-sync python scripts/development/runtime/check_java.py
uv run --locked python scripts/development/runtime/launch_napari.py --with senoquant
```

### Testing
```bash
uv run --locked python -m pytest -q
```
- Pytest config: `pytest.ini` (coverage settings, pythonpath=src)
- Test fixtures: `tests/conftest.py` provides stubs for headless GUI dependencies.

### StarDist ONNX Conversion
Use a separate uv environment for TensorFlow and tf2onnx. See `docs/developer/stardist-onnx.md` for the conversion workflow.

### Building StarDist Extension
The compiled NMS extension lives in `stardist_ext/`:
```bash
uv build --wheel --out-dir wheelhouse ./stardist_ext
uv pip install --python .venv ./wheelhouse/senoquant_stardist_ext-*.whl
```
Use `uv run --no-sync` to exercise the local wheel. Release CI builds wheels via `cibuildwheel` in `.github/workflows/publish-stardist-ext.yml`.

## Code Conventions

### File Paths
- Always use `pathlib.Path` (not string paths)
- Model directories use `Path(__file__).parent / model_name` pattern

### Settings Schema in details.json
```json
{
  "settings": [
    {
      "key": "object_diameter_px",
      "label": "Object diameter (px)",
      "type": "float",
      "decimals": 1,
      "min": 1.0, "max": 500.0, "default": 30.0,
      "enabled_by": "other_key",
      "disabled_by": "another_key"
    }
  ]
}
```

### Dataclass Usage
- Heavy use of `@dataclass(slots=True)` for config objects (batch, quantification features)
- Use the Batch config serialization helpers for settings bundles.

### Frontend Signal Patterns
- Frontend workers use Qt signals to relay results and errors from background work.

### Layer Name Conventions
- Segmentation outputs use `<image>_<model>_nuc_labels` or `<image>_<model>_cyto_labels`.
- Spot outputs use `<image>_<detector>_spot_labels`.

## Common Pitfalls

1. **BioIO reader failures on large files:** Install dedicated plugins (`bioio-ome-tiff`, `bioio-nd2`, etc.) instead of relying on generic readers
2. **ONNX conversion dependencies:** Use the separate environment in `docs/developer/stardist-onnx.md`.
3. **Headless testing:** Import stubs in `conftest.py` handle missing Qt/napari; don't import GUI modules at top level in tests
4. **Model not discovered:** Check folder name matches expectations; ensure `details.json` exists
5. **Batch quantification failures:** Verify `BatchViewer` shim has correct layer names matching quantification feature expectations

## Adding New Features

### New Segmentation Model
1. Create `src/senoquant/tabs/segmentation/models/<model_name>/`
2. Add `details.json` with tasks (`nuclear`/`cytoplasmic` support)
3. Add `model.py` with a `SenoQuantSegmentationModel` subclass.
4. Implement `run()` to return a result dictionary with a `masks` entry.

### New Quantification Feature
1. Create module under `features/<feature_name>/`
2. Define `<Feature>Data(FeatureData)` dataclass
3. Create `<Feature>Feature(SenoQuantFeature)` class:
   - Set `feature_type` string (UI label)
   - Set `order` int (registry position)
   - Implement `build(context: FeatureUIContext)` → Qt widget
   - Implement `export(feature_config, temp_dir, ...)` → write files
4. Add new `FeatureData` subclass to serialization helpers in `batch/config.py`

## Documentation
- User docs: `docs/user/*.md` (installation, quickstart, segmentation, quantification, batch)
- Developer docs: `docs/developer/*.md` (architecture, models, contributing)
- Preview the docs with `uv run --locked --group docs mkdocs serve`.
- CI publishes to GitHub Pages via `.github/workflows/docs.yml`
