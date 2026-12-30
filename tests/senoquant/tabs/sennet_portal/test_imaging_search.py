"""Search and response filtering must agree for both SenNet hierarchy formats."""

from __future__ import annotations

import json

import pytest

from senoquant.tabs.sennet_portal.backend import SenNetPortalBackend


@pytest.mark.parametrize("kind", ["PhenoCycler", "COMET", "CosMx Proteomics"])
def test_spatial_proteomics_search(monkeypatch, kind):
    backend = SenNetPortalBackend()
    hierarchy = [{"modality": "Spatial Proteomics", "analyte": "Protein", "dataset_type": kind}]

    def search(url, *, payload, token):
        body = json.dumps(payload["query"])
        assert "dataset_type_hierarchy.first_level.keyword" in body
        assert "dataset_type_hierarchy.modality.keyword" in body
        assert "Spatial Proteomics" in body and "Protein" in body
        assert kind in body
        if "aggs" in payload:
            return {"aggregations": {"dataset_types": {"buckets": [{"key": kind}]}}}
        assert "Published" in body
        hit = {"sennet_id": "SNT1", "dataset_type": kind, "dataset_type_hierarchy": hierarchy}
        return {"hits": {"hits": [{"_source": hit}]}}

    monkeypatch.setattr(backend, "_post_json", search)
    monkeypatch.setattr(backend, "_fetch_dataset_entity", lambda *a, **kw: {})
    monkeypatch.setattr(backend, "_organ_from_payload", lambda *a, **kw: "Unknown")
    rows = backend.search_datasets(max_results=1)
    assert [(r.sennet_id, r.dataset_type, r.compatible_paths) for r in rows] == [
        ("SNT1", kind, ["/"])
    ]


@pytest.mark.parametrize(("kind", "hierarchy", "expected"), [
    ("MIBI", [{"first_level": "Antibody-based imaging"}], True),
    ("MIBI", ["Antibody-based imaging"], True),
    ("New type", {"first_level": ["Antibody-based imaging"]}, True),
    ("PhenoCycler", {"modality": "Spatial Proteomics", "analyte": "Protein"}, True),
    ("GeoMx (NGS)", [{"modality": "Spatial Proteomics", "analyte": "Protein"}], False),
    ("Xenium", [{"modality": "Spatial Transcriptomics", "analyte": "RNA"}], False),
    ("PhenoCycler", [{"modality": "Spatial Proteomics", "analyte": "RNA"},
                     {"modality": "Other", "analyte": "Protein"}], False),
    ("PhenoCycler", None, False),
])
def test_filter_preserves_antibody_imaging_scope(kind, hierarchy, expected):
    row = {"dataset_type": kind, "dataset_type_hierarchy": hierarchy}
    assert SenNetPortalBackend()._is_antibody_based_imaging(row) is expected
