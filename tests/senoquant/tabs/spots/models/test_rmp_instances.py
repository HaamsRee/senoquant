"""RMP instance identity, saturation recovery, and both Z margins."""

import numpy as np
import pytest
from scipy import ndimage as ndi

from senoquant.tabs.spots.models.rmp.axial import AxialLobe, _continuous_pair
from senoquant.tabs.spots.models.rmp.fit import fit_volume
from senoquant.tabs.spots.models.rmp.instances import (
    Core,
    _filter_edge_only_labels,
    assemble_instances,
)


def test_two_plane_stack_recovers_saturated_spot() -> None:
    """A two-plane plateau needs measured support because its center is clipped."""
    raw = np.zeros((2, 48, 48), dtype=np.float32)
    raw[:, 20:23, 20:23] = 1
    reference = ndi.gaussian_filter(raw, 0.45)
    response = np.clip(
        (reference - ndi.gaussian_filter(reference, (2, 3, 3))) * 10, 0, 1
    )

    labels, _ = fit_volume(raw, reference, response, 0.1, 5)

    assert labels[0, 21, 21] == labels[1, 21, 21] > 0
    assert len(np.unique(labels)) == 2


@pytest.mark.parametrize("reverse", [False, True])
def test_clipped_cores_require_interior_support(reverse: bool) -> None:
    """Keep saturated tails on either side of the sole interior plane."""
    raw = np.zeros((5, 24, 24), dtype=np.float32)
    raw[2:, 5:8, 5:8] = 1
    raw[3:, 15:18, 15:18] = 1
    seeds = np.array([(2, 6, 6), (3, 16, 16)])
    if reverse:
        raw = raw[::-1]
        seeds[:, 0] = len(raw) - 1 - seeds[:, 0]

    labels = assemble_instances(raw, raw, raw, 0.1, np.ones(3), 0.002, seeds, [])

    assert labels[2, 6, 6] == labels[0 if reverse else 4, 6, 6] > 0
    assert not labels[:, 15:18, 15:18].any()


@pytest.mark.parametrize("shape", [(9, 9), (1, 9, 9), (2, 9, 9), (3, 9, 9), (4, 9, 9)])
def test_margin_exemption(shape: tuple[int, ...]) -> None:
    labels = np.ones(shape, dtype=np.int32)
    _filter_edge_only_labels(labels)
    assert np.all(labels == 1)


@pytest.mark.parametrize("depth", [1, 2, 3, 4])
def test_short_stacks_retain_clipped_support(depth: int) -> None:
    raw = np.zeros((depth, 16, 16), dtype=np.float32)
    raw[-2:, 6:9, 6:9] = 1
    seeds = np.array([(depth - 1, 7, 7)])
    labels = assemble_instances(raw, raw, raw, 0.1, np.ones(3), 0.002, seeds, [])
    assert np.all(labels[-2:, 7, 7] > 0)


def test_margin_filter_requires_an_interior_id() -> None:
    """Two disconnected edge appearances do not validate one another."""
    labels = np.zeros((6, 3, 3), dtype=np.int32)
    labels[0, 1, 1] = labels[5, 1, 1] = 7
    labels[0, 1, 2] = labels[2, 1, 2] = labels[5, 1, 2] = 4
    labels[1, 2, 0] = 1
    labels[4, 0, 0] = 2
    labels[5, 2, 2] = 5

    _filter_edge_only_labels(labels)

    assert labels[0, 1, 2] == labels[2, 1, 2] == labels[5, 1, 2] == 4
    assert np.count_nonzero(labels) == 3


def test_refocus_on_both_sides_of_clipped_core() -> None:
    """Shallow saddles support one refocus on each side of saturation."""
    raw = np.zeros((13, 15, 15), dtype=np.float32)
    raw[5:8, 6:9, 6:9] = 1
    raw[3:5, 7, 7] = (0.4, 0.3)
    raw[8:10, 7, 7] = (0.3, 0.4)
    seeds = np.array([(3, 7, 7), (6, 7, 7), (9, 7, 7)])

    labels = assemble_instances(raw, raw, raw, 0.1, np.ones(3), 0.002, seeds, [])

    assert labels[3, 7, 7] == labels[6, 7, 7] == labels[9, 7, 7] > 0


@pytest.mark.parametrize("reverse", [False, True])
def test_supported_echo_at_either_endpoint(reverse: bool) -> None:
    """A weak axial echo can appear at either clipped endpoint."""
    reference = np.zeros((7, 9, 9), dtype=np.float32)
    reference[2:, 4, 4] = (0.8, 0.055, 0.095, 0.04, 0.15)
    if reverse:
        reference = reference[::-1]
    radius = np.full(3, 1.5)
    strong = AxialLobe(np.array([4 if reverse else 2, 4, 4]), radius, 0.8, 0.0)
    weak = AxialLobe(np.array([0 if reverse else 6, 4, 4]), radius, 0.15, 0.0)

    assert _continuous_pair(strong, weak, reference, np.ones(3), 0.001)
    assert _continuous_pair(weak, strong, reference, np.ones(3), 0.001)


@pytest.mark.parametrize("saddle, shared", [(0.45, True), (0.05, False)])
def test_axial_identity_depends_on_measured_saddle(saddle: float, shared: bool) -> None:
    """Two coaxial fits share one ID only when the axial signal supports it."""
    reference = np.zeros((10, 15, 15), dtype=np.float32)
    reference[2:7, 7, 7] = (0.8, 0.55, saddle, 0.5, 0.6)
    seeds = np.array([(2, 7, 7), (6, 7, 7)])
    widths = np.ones(3)
    cores = [Core(seeds[0], widths, 0.8), Core(seeds[1], widths, 0.6)]

    labels = assemble_instances(
        reference, reference, reference, 0.1, widths, 0.002, seeds, cores
    )

    first, second = labels[tuple(seeds.T)]
    assert first > 0 and second > 0
    assert (first == second) == shared
