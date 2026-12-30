"""Capture or compare SenoQuant outputs on deterministic microscopy fixtures."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
import tempfile
from pathlib import Path
from types import SimpleNamespace

from napari.layers import Image, Labels
import numpy as np
import onnxruntime
import scyjava
import tifffile

from senoquant.reader.core import get_reader
from senoquant.tabs.quantification.features.base import FeatureConfig
from senoquant.tabs.quantification.features.marker.config import (
    MarkerChannelConfig,
    MarkerFeatureData,
    MarkerSegmentationConfig,
)
from senoquant.tabs.quantification.features.marker.export import export_marker
from senoquant.tabs.quantification.features.spots.config import (
    SpotsChannelConfig,
    SpotsFeatureData,
    SpotsSegmentationConfig,
)
from senoquant.tabs.quantification.features.spots.export import export_spots
from senoquant.tabs.segmentation.models.default_2d.model import StarDistOnnxModel as StarDist2D
from senoquant.tabs.segmentation.models.default_3d_stardist.model import StarDistOnnxModel as StarDist3D
from senoquant.tabs.spots.models.ufish.model import UFishDetector
from senoquant.tabs.spots.ufish_utils.core import _UFISH_STATE


def write_fixture(path: Path, ndim: int) -> np.ndarray:
    """Write two OME-TIFF channels with known pixels and anisotropic calibration."""
    shape = (96, 96) if ndim == 2 else (13, 96, 96)
    y, x = np.ogrid[:96, :96]
    z = 0 if ndim == 2 else np.ogrid[:13, :1, :1][0]
    rng = np.random.default_rng(428 + ndim)
    nuclei = rng.integers(500, 1000, size=shape).astype(np.float64)
    marker = rng.integers(200, 450, size=shape).astype(np.float64)
    for cy, cx, cz, radius in ((25, 28, 5, 10), (49, 65, 7, 12), (72, 31, 6, 9)):
        z_distance = 0 if ndim == 2 else ((z - cz) / 4) ** 2
        distance = ((y - cy) / radius) ** 2 + ((x - cx) / radius) ** 2 + z_distance
        nuclei += 25000 * np.maximum(0, 1 - distance) ** 0.4
        for dy, dx in ((-3, 2), (4, -2)):
            spot = ((y - cy - dy) / 1.2) ** 2 + ((x - cx - dx) / 1.2) ** 2
            spot_z = 0 if ndim == 2 else ((z - cz) / 0.9) ** 2
            marker += 28000 * np.exp(-(spot + spot_z) / 2)

    pixels = np.stack((nuclei, marker)).astype(np.uint16)
    calibration = {"PhysicalSizeX": 0.43, "PhysicalSizeY": 0.43}
    if ndim == 3:
        calibration["PhysicalSizeZ"] = 1.29
    tifffile.imwrite(
        path,
        pixels,
        ome=True,
        photometric="minisblack",
        metadata={
            "axes": "CYX" if ndim == 2 else "CZYX",
            "Channel": {"Name": ["Nuclei", "Marker"]},
            **calibration,
        },
    )
    return pixels


def summarize_labels(labels: np.ndarray) -> dict:
    """Record objects independent of the numeric order of label IDs."""
    flat = labels.ravel()
    ids, first_indices = np.unique(flat, return_index=True)
    ordered_ids = ids[np.argsort(first_indices)]
    ordered_ids = ordered_ids[ordered_ids != 0]
    canonical = np.zeros(labels.shape, dtype="<i4")
    objects = []
    for index, label in enumerate(ordered_ids, start=1):
        mask = labels == label
        canonical[mask] = index
        points = np.argwhere(mask)
        objects.append({"pixels": len(points), "centroid": points.mean(axis=0).tolist()})
    if not objects:
        raise RuntimeError("The scientific fixture produced no objects.")
    return {
        "count": len(objects),
        "objects": objects,
        "mask_sha256": hashlib.sha256(canonical.tobytes()).hexdigest(),
    }


def read_table(path: Path, fixture_dir: Path) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    if "file_path" in rows[0]:
        column = rows[0].index("file_path")
        for row in rows[1:]:
            row[column] = Path(row[column]).relative_to(fixture_dir).as_posix()
    return rows


def export_tables(output_dir: Path, image: Image, cells: Labels, spots: Labels) -> dict:
    """Run the production marker and spot CSV exporters."""
    viewer = SimpleNamespace(layers=[image, cells, spots])
    marker = MarkerFeatureData(
        segmentations=[MarkerSegmentationConfig(label=cells.name)],
        channels=[MarkerChannelConfig(name="Marker", channel=image.name)],
    )
    puncta = SpotsFeatureData(
        segmentations=[SpotsSegmentationConfig(label=cells.name)],
        channels=[
            SpotsChannelConfig(name="Marker", channel=image.name, spots_segmentation=spots.name)
        ],
    )
    tables = {}
    for name, feature_data, export in (
        ("Markers", marker, export_marker),
        ("Spots", puncta, export_spots),
    ):
        feature = FeatureConfig(name=name, type_name=name, data=feature_data)
        paths = export(feature, output_dir, viewer=viewer, export_format="csv")
        tables.update({
            path.name: read_table(path, output_dir) for path in paths if path.suffix == ".csv"
        })
    if not tables or not all(len(rows) > 1 for rows in tables.values()):
        raise RuntimeError("Expected populated quantification CSV files.")
    return tables


def capture_fixture(root: Path, ndim: int) -> dict:
    fixture_dir = root / f"{ndim}d"
    fixture_dir.mkdir()
    path = fixture_dir / "fixture.ome.tiff"
    expected = write_fixture(path, ndim)
    reader = get_reader(str(path))
    if reader is None:
        raise RuntimeError(f"SenoQuant has no reader for {path.suffix}.")
    layers = [Image(data, **options) for data, options, _ in reader(str(path))]
    nuclei, marker = layers
    for index, layer in enumerate(layers):
        np.testing.assert_array_equal(np.asarray(layer.data), expected[index])
    metadata = nuclei.metadata
    if metadata["channel_names"] != ["Nuclei", "Marker"]:
        raise RuntimeError(f"Unexpected OME channel names: {metadata['channel_names']}.")

    segmentation = StarDist2D() if ndim == 2 else StarDist3D()
    masks = segmentation.run(task="nuclear", layer=nuclei, settings={"prob_thresh": 0.35})["masks"]
    spots = UFishDetector().run(layer=marker, settings={"threshold": 0.4})["mask"]
    cells_layer = Labels(masks, name="Nuclei", metadata=metadata)
    spots_layer = Labels(spots, name="Puncta", metadata=metadata)
    with segmentation._resolve_model_path(ndim).open("rb") as checkpoint:
        stardist_hash = hashlib.file_digest(checkpoint, "sha256").hexdigest()
    with Path(_UFISH_STATE.weights_path).open("rb") as checkpoint:
        ufish_hash = hashlib.file_digest(checkpoint, "sha256").hexdigest()
    return {
        "shape": list(masks.shape),
        "channel_names": metadata["channel_names"],
        "physical_pixel_sizes": metadata["physical_pixel_sizes"],
        "data_reader": metadata["data_reader"],
        "metadata_reader": metadata["metadata_reader"],
        "stardist_providers": segmentation._get_session(ndim).get_providers(),
        "ufish_providers": _UFISH_STATE.model.ort_session.get_providers(),
        "stardist_sha256": stardist_hash,
        "ufish_sha256": ufish_hash,
        "nuclei": summarize_labels(masks),
        "spots": summarize_labels(spots),
        "tables": export_tables(fixture_dir, marker, cells_layer, spots_layer),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compare", type=Path, help="Compare scientific results with this capture.")
    parser.add_argument(
        "--managed-java", action="store_true", help="Use the JDK selected by the uv launcher.",
    )
    parser.add_argument(
        "--expect-bioformats", action="store_true",
        help="Require Bio-Formats metadata and allow that reader change against a legacy capture.",
    )
    args = parser.parse_args()
    if args.managed_java:
        from scripts.development.runtime.check_java import configure_java

        configure_java()

    packages = (
        "bioio", "bioio-bioformats", "jpype1", "napari", "numpy", "pandas",
        "scipy", "scikit-image", "scyjava", "senoquant-stardist-ext", "tifffile", "torch",
    )
    with tempfile.TemporaryDirectory(prefix="senoquant-baseline-") as directory:
        captures = {f"{ndim}d": capture_fixture(Path(directory), ndim) for ndim in (2, 3)}
    result = {
        "senoquant_version": importlib.metadata.version("senoquant"),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "java": (
            str(scyjava.jimport("java.lang.System").getProperty("java.version"))
            if scyjava.jvm_started() else None
        ),
        "packages": {
            **{name: importlib.metadata.version(name) for name in packages},
            "onnxruntime": onnxruntime.__version__,
        },
        "scientific_results": captures,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.managed_java and not (result["java"] or "").startswith("21."):
        raise SystemExit(f"Expected managed Java 21, got {result['java']}.")
    if args.expect_bioformats:
        for dimension, capture in captures.items():
            if capture["metadata_reader"] != "bioio_bioformats.reader.Reader":
                raise SystemExit(f"Expected Bio-Formats metadata for {dimension}, got {capture['metadata_reader']}.")
    if args.compare:
        expected = json.loads(args.compare.read_text(encoding="utf-8"))
        differences = [
            key for key in ("platform", "architecture", "packages")
            if result[key] != expected[key]
        ]
        if not args.managed_java and result["java"] != expected["java"]:
            differences.append("java")
        differences.extend(
            f"{dimension}.{key}"
            for dimension, capture in captures.items()
            for key, value in capture.items()
            if not (args.expect_bioformats and key == "metadata_reader")
            and value != expected["scientific_results"][dimension][key]
        )
        if differences:
            raise SystemExit("Scientific baseline differs: " + ", ".join(differences))
        print(f"Scientific results match the baseline (Java {expected['java']} to {result['java']}).")


if __name__ == "__main__":
    main()
