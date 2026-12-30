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
SenoQuant counts all pixels or voxels with the same label ID, including regions separated by a gap in Z.

- For 2D labels, thresholds are converted to effective area: `A = pi * (d / 2)^2`.
- For 3D labels, thresholds are converted to effective volume: `V = (4/3) * pi * (d / 2)^3`.

SenoQuant removes labels whose counts fall outside the range. [Batch](batch.md#spot-detection-section) applies these limits before saving spot labels and running quantification. Hover over an RMP spot in **Spots** to see its **Detected diameter (px)**.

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
| `rmp` | Rotational Morphological Processing (RMP) | Finds candidate peaks and fits their intensity profiles to distinguish spots from nearby bright rings in 2D and 3D. |
| `ufish` | [U-FISH](https://github.com/u-science-lab/U-FISH) | Spot extraction with a compact deep learning model for 2D and 3D images. |

## Output layers

- Spot detection outputs `<image layer>_<detector>_spot_labels`.

## Detector settings

### rmp

Source: `src/senoquant/tabs/spots/models/rmp/details.json` and `src/senoquant/tabs/spots/models/rmp/model.py`.  

Method reference: [Rotational Morphological Processing for spot detection](https://link.springer.com/article/10.1186/1471-2105-11-373).

| Setting | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| **Spot diameter (px)** | int | 5 | 3 - 9999 | Expected spot diameter used for extraction and to limit the fitted width in the image plane. |
| **Threshold** | float | 0.10 | 0.00 - 1.00 | Only normalized responses above this value qualify for fitting. Use the arrows for steps of 0.10 or type a value to two decimal places. |
| **Auto threshold** | bool | false | n/a | Uses Otsu's method to choose one threshold for the whole image or Z stack. Batch recalculates it for each channel in each image. |

After a run with **Auto threshold** enabled in **Spots**, **Threshold** shows the exact cutoff RMP used. Turn off **Auto threshold** to reuse or adjust it. Both modes use the same normalized scale.

In stacks of five or more planes, RMP excludes the first two and last two planes when fitting spot centers. Spots can extend into those planes. Shorter stacks use every plane.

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
