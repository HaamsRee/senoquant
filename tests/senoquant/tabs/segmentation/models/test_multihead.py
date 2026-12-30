"""Regression tests for multi-head checkpoint loading and cached model reuse."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from senoquant.tabs.segmentation.models.default_3d_multihead import inference
from senoquant.tabs.segmentation.models.default_3d_multihead.config import PipelineConfig
from senoquant.tabs.segmentation.models.default_3d_multihead.model import MultiHead3DModel


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("shadow", [False, True])
def test_checkpoint_preserves_all_attention_weights(legacy, shadow):
    """All 24 gate parameters must reach their current names unchanged."""
    weights = {}
    expected = {}
    for gate in ("ag1", "ag2", "ag3"):
        for branch in ("g", "x"):
            for layer in ("0", "1"):
                for parameter in ("weight", "bias"):
                    suffix = f"{layer}.{parameter}"
                    key = f"{gate}.W{branch}.{suffix}"
                    source = f"{gate}.W_{branch}.{suffix}" if legacy else key
                    tensor = object()
                    expected[key] = tensor
                    if shadow:
                        weights[key] = object()
                        source = f"shadow.{source}"
                    weights[source] = tensor

    assert inference._checkpoint_weights({"model_state_dict": weights}) == expected


def test_checkpoint_only_translates_known_gate_prefixes():
    """Preserve unrelated names for the strict PyTorch check."""
    weights = {"ag4.W_g.0.weight": object(), "stem.W_x.0.bias": object()}
    assert inference._checkpoint_weights({"model_state_dict": weights}) == weights


@pytest.mark.parametrize("checkpoint", [{}, {"model_state_dict": {}}])
def test_checkpoint_requires_weights(checkpoint):
    with pytest.raises(ValueError, match="model_state_dict"):
        inference._checkpoint_weights(checkpoint)


def test_checkpoint_rejects_ambiguous_attention_weights():
    weights = {"ag1.W_g.0.weight": object(), "ag1.Wg.0.weight": object()}
    with pytest.raises(ValueError, match="Duplicate.*ag1.Wg.0.weight"):
        inference._checkpoint_weights({"model_state_dict": weights})


@pytest.fixture
def network(monkeypatch):
    """Exercise the loader with the suite's torch stub and a CPU-only network."""
    monkeypatch.setattr(inference.torch, "device", lambda name: SimpleNamespace(type=name))
    monkeypatch.setattr(inference.torch, "float16", object(), raising=False)
    net = Mock()
    net.to.return_value = net
    net.eval.return_value = net
    monkeypatch.setattr(inference, "TitanCellV18_3D", lambda: net)
    return net


def test_checkpoint_mismatch_stops_before_warmup(monkeypatch, network):
    """A partial shadow state must fail even if other weights are available."""
    weights = {"stem.0.weight": object(), "shadow.ag1.W_x.0.bias": object()}
    monkeypatch.setattr(inference.torch, "load", Mock(return_value={"model_state_dict": weights}))
    network.load_state_dict.side_effect = RuntimeError("Missing key stem.0.weight")
    with pytest.raises(RuntimeError, match="Missing key"):
        inference.InferenceEngine(PipelineConfig(verbose=False))
    network.load_state_dict.assert_called_once_with(
        {"ag1.Wx.0.bias": weights["shadow.ag1.W_x.0.bias"]}, strict=True
    )
    network.assert_not_called()


def test_reused_model_keeps_checkpoint_spacing_and_refreshes_settings(
    monkeypatch, tmp_path, network
):
    """Postprocessing and inference must share the same precise Z/Y/X ratios."""
    spacing = (1.8894802331924438, 1.0, 1.0)
    weights = {"stem.0.weight": object()}
    checkpoint = {"model_state_dict": weights, "anisotropy": list(spacing)}
    monkeypatch.setattr(inference.torch, "load", Mock(return_value=checkpoint))
    model = MultiHead3DModel(models_root=tmp_path)
    (model.model_dir / "best_model_v18.pth").touch()

    for diameter in (50.0, 100.0, 50.0):
        config = PipelineConfig(object_diameter_px=diameter, verbose=False)
        model._ensure_loaded(config)
        assert model._inference.cfg is model._instance.cfg is config
        assert config.anisotropy == spacing
        assert config.object_diameter_px == diameter
    network.load_state_dict.assert_called_once_with(weights, strict=True)
