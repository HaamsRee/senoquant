# Segmentation

The Segmentation tab provides two sections for segmenting nuclei and cytoplasm in your images.

## Interface overview

### Nuclear segmentation section

**Controls:**

- **Nuclear layer** (dropdown): Select the image layer containing nuclear staining.
- **Model** (dropdown): Choose a nuclear segmentation model.
- **Settings** (dynamic panel): Model-specific parameters that update based on selected model.
- **Run** (button): Execute nuclear segmentation on the selected image.

### Cytoplasmic segmentation section

**Controls:**

- **Cytoplasmic layer** (dropdown): Select the image layer containing cytoplasmic staining.
- **Nuclear layer** (dropdown): Optional nuclear segmentation mask (required for some models).
- **Model** (dropdown): Choose a cytoplasmic segmentation model.
- **Settings** (dynamic panel): Model-specific parameters.
- **Run** (button): Execute cytoplasmic segmentation.

## Available models

### Nuclear segmentation models

| Model | Description | Dimensionality |
| --- | --- | --- |
| `default_2d` | Fine-tuned StarDist model for 2D nuclei. | 2D |
| `default_3d_stardist` | Fine-tuned StarDist model for 3D nuclei. | 3D |
| `default_3d_multihead` | Multi-head 3D nuclear segmentation model. | 3D |
| `cpsam` | Cellpose SAM model for nuclei. | 2D/3D |

### Cytoplasmic segmentation models

| Model | Description | Input requirements | Use case |
| --- | --- | --- | --- |
| `cpsam` | Cellpose SAM cytoplasmic. | Cytoplasm image (nuclear optional). | General cytoplasm segmentation. |
| `nuclear_dilation` | Dilates nuclear masks. | Nuclear mask only. | Weak or missing cytoplasmic staining. |
| `perinuclear_rings` | For ring-shaped regions. | Nuclear mask only. | Perinuclear marker analysis. |

## Output layers

- Nuclear segmentation outputs `<image layer>_<model>_nuc_labels`.
- Cytoplasmic segmentation outputs `<image layer>_<model>_cyto_labels`.

## Preloading models

SenoQuant instantiates discovered segmentation models when the tab loads.
This reduces first-run latency for model execution.
If a StarDist model cannot be found or downloaded, the run error shows the
expected ONNX file path and the download error. A trusted copy of the named
ONNX file can be placed at that path for machines without repository access.

## Settings reference

This section mirrors the model metadata in the plugin. Use it as a guide for choosing the right model and tuning its parameters.

### default_2d (StarDist 2D)

**Best for:** 2D nuclei with clear boundaries (single z-slice or 2D projections).

**How it works:** StarDist predicts star-convex polygons around nuclei and uses non-maximum suppression to separate instances.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Object diameter (px)** | float | 30.0 | 1.0 - 500.0 | Expected diameter of nuclei in pixels. Adjust as needed. |
| **Prob threshold** | float | 0.496 | 0.0 - 1.0 | Confidence threshold for accepting nuclei. Lower detects more, higher is stricter. |
| **NMS threshold** | float | 0.3 | 0.0 - 1.0 | Non-maximum suppression threshold for separating instances. Lower splits more. |

### default_3d_stardist (StarDist 3D)

**Best for:** 3D stacks where nuclei extend across multiple z-planes.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Object diameter (px)** | float | 30.0 | 1.0 - 500.0 | Expected diameter of nuclei in pixels. Adjust as needed. |
| **Prob threshold** | float | 0.445 | 0.0 - 1.0 | Confidence threshold for accepting nuclei. Lower detects more, higher is stricter. |
| **NMS threshold** | float | 0.3 | 0.0 - 1.0 | Non-maximum suppression threshold for separating instances. Lower splits more. |

### default_3d_multihead (3D nuclear model with a custom architecture)

**Best for:** 3D stacks where nuclei extend across multiple z-planes.

The model loads all trained attention weights and keeps the checkpoint's
relative voxel spacing across images in a batch. Earlier versions could leave
some weights at their initial values, so reanalyzing a stack can change its
nuclear masks and counts. Keep the original masks for comparisons with past
results and use the same SenoQuant version throughout a study.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Object diameter (px)** | float | 100.0 | 0.0 - 300.0 | Average nuclear diameter used to derive the internal postprocessing parameters. |
| **Mask threshold** | float | 0.55 | 0.0 - 1.0 | Base probability threshold for the foreground mask. |
| **High mask threshold** | float | 0.92 | 0.5 - 1.0 | Threshold for counting high-confidence voxels inside each instance. |
| **Min high-mask fraction** | float | 0.08 | 0.0 - 1.0 | Minimum fraction of high-confidence voxels required to keep an instance. |

### cpsam (Cellpose SAM)

**Best for:** General purpose nuclear/cytoplasmic segmentation.

**How it works:** Cellpose with SAM encoder.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Object diameter (px)** | float | 30.0 | 0.1 - 1000.0 | Expected diameter of cells or nuclei. |
| **Flow threshold** | float | 0.4 | 0.0 - 2.0 | Maximum allowed flow error; lower is stricter, higher accepts more masks. |
| **Cellprob threshold** | float | 0.0 | -6.0 - 6.0 | Threshold on cell probability; Higher = accept fewer masks. |
| **Number of iterations** | int | 0 | 0 - 9999 | Iterations of dynamic simulation (0 = automatic; For larger/longer cells, try a higher value like 2000). |

For CPSAM, dimensionality is auto-detected from the selected image (`2D` vs `3D`) and normalization is always enabled internally.

### nuclear_dilation (Cytoplasmic)

**Best for:** Approximating cytoplasm when you only have nuclear masks.

**How it works:** Binary dilation expands nuclear labels outward by a fixed number of pixels.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Dilation (px)** | int | 5 | 1 - 100 | Pixels to dilate outward from each nuclear mask. |

### perinuclear_rings (Cytoplasmic)

**Best for:** Perinuclear marker quantification (eg., nuclear envelope).

**How it works:** Erodes nuclei inward and dilates outward to form a ring mask.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Inner erosion (px)** | int | 2 | 1 - 50 | Pixels to erode inward from the nuclear boundary. |
| **Outer dilation (px)** | int | 5 | 0 - 50 | Pixels to dilate outward from the nuclear boundary (`0` means no outward dilation). |

> **Note:** The minimum inner erosion is set to 1 pixel as needed by the logic to associate across segmentation masks in Quantification.
