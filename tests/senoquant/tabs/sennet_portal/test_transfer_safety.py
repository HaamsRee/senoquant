"""Regression cases for CLI errors, partial submissions and missing output."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from senoquant.tabs.sennet_portal.backend import SenNetDataset, SenNetPortalBackend


TASK_ID = "5724a523-11aa-11f1-a049-0e5b09a3151b"


@pytest.fixture
def portal(tmp_path, monkeypatch):
    backend = SenNetPortalBackend()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(backend, "_home_dir", lambda: home)
    monkeypatch.setattr(shutil, "which", lambda name: f"/test/bin/{name}")
    replies = {
        "globus whoami": (0, "tester"),
        "globus endpoint local-id": (0, "my-endpoint\n"),
        "globus endpoint show": (0, '{"gcp_connected": true}'),
        "sennet-clt transfer": (0, f"Task ID: {TASK_ID}"),
        "globus task show": (0, json.dumps({"task_id": TASK_ID, "status": "SUCCEEDED"})),
    }
    calls = []

    def run(args):
        calls.append(args)
        for command, (code, text) in replies.items():
            if args[:len(command.split())] == command.split():
                return subprocess.CompletedProcess(args, code, stdout=text, stderr="")
        pytest.fail(f"Unexpected CLI command: {args}")

    monkeypatch.setattr(backend, "_run_command", run)
    dataset = SenNetDataset("SNT1", "CODEX", "Published", "Public", "Example", ["/"], [])
    return backend, dataset, replies, calls


@pytest.mark.parametrize(
    ("command", "response", "message"),
    [
        ("globus whoami", (1, "not logged in"), "Login"),
        ("globus whoami", (0, "You are not logged in."), "Login"),
        ("globus whoami", (0, "  "), "Login"),
        ("globus endpoint local-id", (1, "No Globus Connect Personal installation found."), "Globus Connect Personal"),
        ("globus endpoint show", (0, '{"gcp_connected":false}'), "offline"),
        ("globus endpoint show", (0, "not JSON"), "endpoint"),
        ("globus endpoint show", (1, "permission denied"), "permission denied"),
        ("globus endpoint show", (0, '{"gcp_connected":true,"gcp_paused":true}'), "paused"),
    ],
)
def test_invalid_connection_stops_before_transfer(portal, tmp_path, command, response, message):
    backend, dataset, replies, calls = portal
    replies[command] = response
    with pytest.raises(RuntimeError, match=message):
        backend.download_datasets([dataset], tmp_path / "output")
    assert all(args[0] != "sennet-clt" for args in calls)
    assert not list(backend._home_dir().iterdir())


@pytest.mark.parametrize("response", [
    (0, "Transfer failure for endpoint with ID source-id\nGlobus declined transfer"),
    (0, "Globus transfer successfully initiated."),
    (0, f"Parent Task ID: {TASK_ID}"),
    (1, "access denied"),
])
def test_never_finalize_without_task_id(portal, tmp_path, response):
    backend, dataset, replies, calls = portal
    replies["sennet-clt transfer"] = response
    with pytest.raises(RuntimeError, match="Globus|transfer"):
        backend.download_datasets([dataset], tmp_path / "output")
    assert not backend._pending_downloads
    assert not list(tmp_path.rglob("sennet_dataset_metadata.json"))
    assert not Path(calls[-1][2]).exists()


def test_successful_task_requires_actual_output(portal, tmp_path):
    backend, dataset, _, _ = portal
    destination = backend._home_dir() / "output"
    old = destination / "SNT1" / "prior.tif"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous run")
    result = backend.download_datasets([dataset], destination)
    status = backend.download_tasks_status(result["task_ids"])
    assert status["all_complete"] and not status["all_succeeded"]
    assert "SNT1" in status["error"]
    assert old.read_bytes() == b"previous run"
    assert not list(tmp_path.rglob("sennet_dataset_metadata.json"))


def test_partial_submission_keeps_accepted_task_and_reports_failure(portal, tmp_path):
    backend, dataset, replies, _ = portal
    replies["sennet-clt transfer"] = (
        0, f"Task ID: {TASK_ID}\nTransfer failure for endpoint with ID other-endpoint"
    )
    result = backend.download_datasets([dataset], tmp_path / "output")
    assert result["task_ids"] == [TASK_ID]
    assert "other-endpoint" in result["warning"]
    status = backend.download_tasks_status(result["task_ids"])
    assert status["all_complete"] and not status["all_succeeded"]
    assert "other-endpoint" in status["error"]
    assert not list(tmp_path.rglob("sennet_dataset_metadata.json"))


def test_empty_dataset_fails_before_any_results_are_published(portal, tmp_path):
    backend, dataset, _, calls = portal
    second = SenNetDataset("SNT2", "CODEX", "Published", "Public", "Two", ["/"], [])
    target = tmp_path / "public"
    result = backend.download_datasets([dataset, second], target)
    root = backend._home_dir() / calls[-1][-1]
    (root / "SNT1").mkdir()
    (root / "SNT1/image.tif").write_bytes(b"received")
    (root / "SNT2").mkdir()
    (root / "SNT2/.DS_Store").write_bytes(b"hidden")
    (root / "SNT2/image.tif").touch()
    status = backend.download_tasks_status(result["task_ids"])
    assert status["overall_status"] == "FAILED"
    assert "SNT2" in status["error"]
    assert str(root) in status["error"]
    assert (root / "SNT1/image.tif").is_file()
    assert not list(target.iterdir())


def test_mismatched_receipt_keeps_monitoring_the_original_task(portal, tmp_path):
    backend, dataset, replies, _ = portal
    result = backend.download_datasets([dataset], tmp_path / "output")
    replies["globus task show"] = (0, '{"task_id":"other","status":"SUCCEEDED"}')
    with pytest.raises(RuntimeError, match="matching status"):
        backend.download_tasks_status(result["task_ids"])
    assert (TASK_ID,) in backend._pending_downloads


def test_destination_failure_is_terminal_and_keeps_staging(portal, tmp_path, monkeypatch):
    backend, dataset, _, calls = portal
    result = backend.download_datasets([dataset], tmp_path / "output")
    root = backend._home_dir() / calls[-1][-1]
    (root / "SNT1").mkdir()
    (root / "SNT1/file.tif").write_bytes(b"pixels")

    def fail(*args):
        raise OSError("Disk full")

    monkeypatch.setattr(backend, "_merge_directory", fail)
    status = backend.download_tasks_status(result["task_ids"])
    assert status["all_complete"] and not status["all_succeeded"]
    assert "Disk full" in status["error"] and str(root) in status["error"]
    assert (root / "SNT1/file.tif").read_bytes() == b"pixels"
    assert not list(tmp_path.rglob("sennet_dataset_metadata.json"))
