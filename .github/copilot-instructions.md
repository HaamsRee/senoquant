# SenoQuant Developer Guide for AI Agents

## Project Overview

SenoQuant is a napari plugin for spatial quantification of senescence markers in tissue imaging. It's a Qt-based tabbed UI with segmentation (StarDist/Cellpose ONNX models), spot detection, and quantification features.

**Key stack:** Python 3.11, napari, QtPy, BioIO readers, ONNX Runtime, `scikit-image`, `scipy`

## Architecture

### Tab-Based UI Structure

The main widget (`src/senoquant/_widget.py`) composes 7 tabs:
- **Segmentation** → nuclear/cytoplasmic segmentation
- **Spots** → spot detection (udwt, rmp models)
- **Prediction** → prediction models for senescence analysis
- **Quantification** → feature extraction (markers, spots, ROI)
- **Visualization** → visualization and inspection tools
- **Batch** → automated processing pipeline
- **Settings** → model preloading preferences

Each tab follows **frontend/backend split**:
- `frontend.py` → Qt UI (QWidget construction, signals)
- `backend.py` → pure Python logic (model discovery, processing)

### Plugin-Based Model Discovery

**Segmentation models:** `src/senoquant/tabs/segmentation/models/<model_name>/`
- `details.json` → metadata (name, version, tasks, UI settings schema)
- `model.py` (optional) → subclass of `SenoQuantSegmentationModel`
- Discovered at runtime by scanning folders; first subclass is instantiated

**Spot detectors:** `src/senoquant/tabs/spots/models/<detector_name>/`
- Same pattern: `details.json` + optional `model.py` (subclass `SenoQuantSpotDetector`)

**Quantification features:** `src/senoquant/tabs/quantification/features/<feature>/`
- Subclass `SenoQuantFeature`, define `feature_type` and `order`
- Registry built via dynamic import scanning (`get_feature_registry()`)

### Batch Processing Pipeline

[`BatchBackend.run_job()`](../src/senoquant/tabs/batch/backend.py) orchestrates:
1. Enumerate input files + resolve channel names to indices
2. Run segmentation tasks (nuclear/cytoplasmic) if enabled
3. Run spot detection for selected channels
4. Build lightweight `BatchViewer` shim → run quantification
5. Write masks and quantification outputs to disk

Batch config is serialized/deserialized via `BatchJobConfig` dataclasses in [config.py](../src/senoquant/tabs/batch/config.py).

### BioIO Reader Integration

Reader in [`src/senoquant/reader/core.py`](../src/senoquant/reader/core.py):
- Uses `BioImage.determine_plugin()` to validate files
- Iterates scenes + channels → creates napari layers with fixed colormap cycle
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
      "type": "float",  // "int", "float", or "bool"
      "decimals": 1,
      "min": 1.0, "max": 500.0, "default": 30.0,
      "enabled_by": ["other_key"],  // Optional conditional visibility
      "disabled_by": ["another_key"]
    }
  ]
}
```

### Dataclass Usage
- Heavy use of `@dataclass(slots=True)` for config objects (batch, quantification features)
- Serialization via `asdict()` → JSON for batch job persistence

### Frontend Signal Patterns
- Use Qt signals for backend → frontend communication
- Backend classes emit signals when processing completes or errors occur
- Frontend connects signals in `__init__` to update UI state

### Layer Name Conventions
- Segmentation outputs: `"Nuclear Mask"`, `"Cytoplasmic Mask"`
- Spot labels: `spot_label_name(channel_name)` → `"{channel_name} spots"`

## Common Pitfalls

1. **BioIO reader failures on large files:** Install dedicated plugins (`bioio-ome-tiff`, `bioio-nd2`, etc.) instead of relying on generic readers
2. **Protobuf version conflicts:** Always reinstall protobuf AFTER TensorFlow when doing ONNX conversion
3. **Headless testing:** Import stubs in `conftest.py` handle missing Qt/napari; don't import GUI modules at top level in tests
4. **Model not discovered:** Check folder name matches expectations; ensure `details.json` exists
5. **Batch quantification failures:** Verify `BatchViewer` shim has correct layer names matching quantification feature expectations

## Adding New Features

### New Segmentation Model
1. Create `src/senoquant/tabs/segmentation/models/<model_name>/`
2. Add `details.json` with tasks (`nuclear`/`cytoplasmic` support)
3. Optionally add `model.py` with `SenoQuantSegmentationModel` subclass
4. Implement `predict()` method returning labeled mask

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
- Docs built with MkDocs Material: `mkdocs serve` for local preview
- CI publishes to GitHub Pages via `.github/workflows/docs.yml`
