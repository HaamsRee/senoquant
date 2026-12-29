# Spots

The Spots tab provides spot detection and colocalization visualization for analyzing fluorescent spots in your images.

## Interface overview

### Spot detection section

**Controls:**

- **Image layer** (dropdown): Select the image layer containing spots to detect.
- **Detector** (dropdown): Choose a spot detection algorithm.
- **Settings** (dynamic panel): Detector-specific parameters.
- **Minimum diameter** (spin box): Minimum spot diameter in pixels (`0` = no minimum filter).
- **Maximum diameter** (spin box): Maximum spot diameter in pixels (`0` = no maximum filter).
- **Run** (button): Execute spot detection on the selected image.

**Diameter filtering behavior:**
After detection, connected components are filtered against diameter-derived thresholds:

- For 2D labels, thresholds are converted to effective area: `A = pi * (d / 2)^2`.
- For 3D labels, thresholds are converted to effective volume: `V = (4/3) * pi * (d / 2)^3`.

Components with pixel/voxel counts outside the computed range are removed.

### Colocalization section

**Controls:**

- **Labels A** (dropdown): First labels layer.
- **Labels B** (dropdown): Second labels layer.
- **Visualize** (button): Compute intersection and visualize overlaps.

**Output:**
Creates a Points layer named `{labels_A}_{labels_B}_colocalization` with yellow ring markers at overlap locations.

## Available detectors

| Detector | Algorithm | Description |
| --- | --- | --- |
| `rmp` | Rotational Morphological Processing (RMP) | Spot extraction with rotating images and thin structuring elements. Compatible with 2D and 3D images. |
| `RMP PST` | RMP proposals with an optical point-spread fit | Experimental compact-spot detection for single-channel 2D images and 3D stacks. |
| `ufish` | [U-FISH](https://github.com/u-science-lab/U-FISH) | Spot extraction with a compact deep learning model for 2D and 3D images. |

## Output layers

- Spot detection outputs `<image layer>_<detector>_spot_labels`.

## Detector settings

### RMP PST

Select **RMP PST** to test an independent optical fit without changing the original RMP detector. The detector measures nearby optical background and prefers compact spots over ring-like or elongated structures. In 3D it also uses neighboring slices to distinguish real spots from out-of-focus repeats.

- **Spot diameter:** 5 px by default.
- **Manual threshold:** 0.100 by default. At 0, there is no manual score cutoff on positive responses; the spot and artifact checks still apply. Higher settings are more selective, and 1 returns no labels. This is not a raw fluorescence threshold.
- **Auto threshold:** Off by default. When enabled, use Otsu on the normalized candidate response.
- **Finding spots:** A single progress indicator covers denoising, candidate generation, and fitting.

Select the **RMP PST** labels layer and hover over a spot to see its ID and equivalent diameter in pixels. The diameter is calculated from its labeled area in 2D or voxel volume in 3D. It appears in the status bar and in the hover tooltip when napari layer tooltips are enabled.

For stacks with more than two planes, RMP PST excludes spots whose first labeled plane is one of the last two Z planes. This avoids boundary duplicates but can also omit a real spot that starts at the edge. In 2D there is no axial exclusion or across-slice evidence.

### rmp

Source: `src/senoquant/tabs/spots/models/rmp/details.json` and `src/senoquant/tabs/spots/models/rmp/model.py`.  

Method reference: [Rotational Morphological Processing for spot detection](https://link.springer.com/article/10.1186/1471-2105-11-373).

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Spot diameter (px)** | int | 6 | 3 - 9999 | Expected spot diameter used by the extraction structuring element. |
| **Auto threshold** | bool | false | n/a | Uses Otsu thresholding on the normalized response. |
| **Manual threshold** | float | 0.100 | 0.0 - 1.0 | Minimum normalized RMP response near a reference core, not raw intensity or a percentage of objects. Disabled when auto-thresholding is enabled. A value of 1 excludes all compact-mode seeds. |
| **Exclude spot halos** | bool | true | n/a | Grow central lobes and reject supported optical-ring fragments. Disable to use the legacy spot-calling path. |
| **3D compact cores** | bool | true | n/a | Use reference-supported compact 3D instances and shared parent-ring context. Requires **Exclude spot halos**; 2D inputs use the noncompact core path. |

Compact mode uses measured image valleys to distinguish nearby lateral and axial
signals; proximity to a brighter source alone does not decide rejection. A local
maximum on a diffraction ring is not sufficient evidence of an independent spot.
An above-threshold RMP response displaced by one axis-adjacent voxel can support
only its uniquely nearest measured reference peak, not a neighboring peak.

**Stack-end exclusion:** in 3D compact mode, an identity whose first occupied
slice lies in the final two Z planes is removed. An earlier identity keeps its
valid terminal tail. This is an explicit exclusion policy, not proof that an
edge source is a duplicate: genuine spots beginning there are also excluded,
and stacks containing only one or two Z planes produce no compact detections.

Saved settings can override these defaults. After changing settings, rerun
detection and inspect only the newest labels layer: older labels are not
automatically replaced. These detector options do not apply DAPI gating;
colocalization is a separate workflow.

Synthetic regressions and selected native-volume controls cover ring fragments,
dim neighbors, close pairs and axial identities, but are not exhaustive
biological ground truth. See the [validation notes](../developer/rmp-spot-detection-validation.md).

RMP simplifications:
- Angle spacing is fixed internally to `5` degrees.
- Wavelet denoising is always enabled (both before and after top-hat extraction).

### ufish

Source: `src/senoquant/tabs/spots/models/ufish/details.json` and `src/senoquant/tabs/spots/models/ufish/model.py`.

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Spot size** | float | 1.0 | 0.25 - 4.0 | Spot-scale control. `1.0` is default, `>1` biases detection toward larger spots, `<1` toward smaller spots. |
| **Threshold** | float | 0.5 | 0.0 - 1.0 | Foreground threshold on the enhanced response (lower = more spots). |

UFISH simplification:
- Wavelet denoising is always enabled before enhancement/segmentation.
