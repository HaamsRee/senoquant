"""Download-transfer mixin for the SenNet Portal backend."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
from typing import Sequence

from senoquant.utils.path_io import is_remote, normalize_uri

from .command import SenNetPortalCommandMixin
from .models import SenNetDataset
from .transfer_finalize import SenNetPortalTransferFinalizeMixin
from .transfer_status import aggregate_task_status, submission_result


class SenNetPortalTransferMixin(SenNetPortalCommandMixin, SenNetPortalTransferFinalizeMixin):
    """Mixin containing SenNet CLT transfer and filesystem merge logic."""

    def download_datasets(
        self,
        datasets: Sequence[SenNetDataset],
        destination: str | Path,
    ) -> dict[str, object]:
        """Download selected dataset manifest paths via ``sennet-clt``.

        Parameters
        ----------
        datasets : sequence of SenNetDataset
            Selected datasets whose manifest paths should be transferred.
        destination : str or pathlib.Path
            Local destination directory where downloaded files should end up.

        Returns
        -------
        dict of str to object
            Summary payload with ``dataset_count``, ``file_count``, and
            ``destination`` plus submitted Globus ``task_ids`` and
            ``download_scope``.

        Raises
        ------
        ValueError
            If no valid datasets were provided.
        RuntimeError
            If the CLT is missing, authentication is unavailable, or transfer
            execution fails.
        """
        dataset_list = [item for item in datasets if isinstance(item, SenNetDataset)]
        if not dataset_list:
            raise ValueError("Select at least one dataset to download.")

        if shutil.which("sennet-clt") is None:
            raise RuntimeError(
                "sennet-clt was not found in PATH. Reinstall SenoQuant or install atlas-consortia-clt."
            )

        manifest_lines = self._build_manifest_lines(dataset_list)
        if not manifest_lines:
            raise RuntimeError(
                "No transfer manifest paths were available for the selected datasets."
            )
        self._check_transfer_connection()
        destination_uri = normalize_uri(destination)
        transfer_root = self._new_staging_dir(destination_uri)
        clt_destination = transfer_root.relative_to(self._home_dir()).as_posix()
        try:
            with tempfile.TemporaryDirectory(prefix="senoquant-sennet-manifest-") as temp:
                manifest_path = Path(temp) / "manifest.tsv"
                manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
                transfer = self._run_command([
                    "sennet-clt", "transfer", str(manifest_path),
                    "--destination", clt_destination,
                ])
                task_ids, warning = submission_result(
                    transfer.returncode, transfer.stdout, transfer.stderr
                )
        except Exception:
            # A task might already be writing data even if its receipt was lost.
            self._remove_empty_staging_dir(transfer_root)
            raise

        self._register_pending_download(
            task_ids=task_ids,
            transfer_root=transfer_root,
            destination_uri=destination_uri,
            datasets=dataset_list,
            cleanup_transfer_root=True,
            warning=warning,
        )
        download_scope = self._download_scope(dataset_list)
        return {
            "dataset_count": len(dataset_list),
            "file_count": 0 if download_scope == "dataset" else len(manifest_lines),
            "destination": destination_uri,
            "task_ids": task_ids,
            "download_scope": download_scope,
            "warning": warning,
        }

    @staticmethod
    def _download_scope(datasets: Sequence[SenNetDataset]) -> str:
        """Return aggregate download scope for a selected dataset list."""
        if datasets and all(dataset.compatible_paths == ["/"] for dataset in datasets):
            return "dataset"
        return "file"

    def download_tasks_status(self, task_ids: Sequence[str]) -> dict[str, object]:
        """Return aggregate live status for one or more Globus task IDs.

        Parameters
        ----------
        task_ids : sequence of str
            Globus transfer task identifiers.

        Returns
        -------
        dict of str to object
            Aggregated task status including progress counters, speed, and
            completion flags for UI polling.

        Raises
        ------
        ValueError
            If no task IDs were provided.
        RuntimeError
            If Globus CLI is unavailable or task details cannot be queried.
        """
        cleaned_ids = [str(task_id).strip() for task_id in task_ids if str(task_id).strip()]
        if not cleaned_ids:
            raise ValueError("No task IDs were provided for progress polling.")
        if shutil.which("globus") is None:
            raise RuntimeError("Globus CLI not found in PATH.")

        payloads: list[dict[str, object]] = []
        for task_id in cleaned_ids:
            command = ["globus", "task", "show", task_id, "--format", "json"]
            result = self._run_command(command)
            if result.returncode != 0:
                stderr = (result.stderr or "").strip()
                stdout = (result.stdout or "").strip()
                detail = stderr or stdout or "Unknown task status error."
                raise RuntimeError(f"Failed to query task {task_id}: {detail}")
            try:
                payload = json.loads((result.stdout or "").strip())
            except Exception as exc:
                raise RuntimeError(f"Task {task_id} returned invalid JSON output.") from exc
            if not isinstance(payload, dict):
                raise RuntimeError(f"Task {task_id} returned unexpected output shape.")
            if str(payload.get("task_id", "")).lower() != task_id.lower() or not payload.get("status"):
                raise RuntimeError(f"Globus did not return a matching status for task {task_id}.")
            payloads.append(payload)

        status = aggregate_task_status(payloads)
        if bool(status.get("all_complete", False)):
            error = self._finalize_pending_download(
                task_ids=cleaned_ids,
                all_succeeded=bool(status.get("all_succeeded", False)),
            )
            if error:
                status.update(
                    all_succeeded=False, any_failed=True, overall_status="FAILED", error=error
                )
        return status

    def cancel_download_tasks(self, task_ids: Sequence[str]) -> None:
        """Cancel active Globus tasks associated with current download session.

        Parameters
        ----------
        task_ids : sequence of str
            Task IDs to cancel.

        Returns
        -------
        None
            Cancellation is attempted best-effort for each task ID.
        """
        self._cancel_running_commands()
        cleaned_ids = [str(task_id).strip() for task_id in task_ids if str(task_id).strip()]
        if not cleaned_ids:
            return
        payload = self._pending_downloads.pop(self._task_key(cleaned_ids), None)
        self._cleanup_pending_transfer_root(payload)
        if shutil.which("globus") is None:
            return
        for task_id in cleaned_ids:
            self._run_command(["globus", "task", "cancel", task_id])

    def _new_staging_dir(self, destination_uri: str) -> Path:
        """Isolate each submission from older datasets and simultaneous downloads."""
        home = self._home_dir()
        parent = home / "sennet-downloads"
        if not is_remote(destination_uri):
            destination = Path(destination_uri).expanduser().resolve()
            destination.mkdir(parents=True, exist_ok=True)
            if destination.is_relative_to(home):
                parent = destination
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="senoquant-", dir=parent))

    @staticmethod
    def _remove_empty_staging_dir(root: Path) -> None:
        try:
            root.rmdir()
        except OSError:
            pass  # Keep any received files available for recovery.

    def _register_pending_download(
        self,
        *,
        task_ids: Sequence[str],
        transfer_root: Path,
        destination_uri: str,
        datasets: Sequence[SenNetDataset],
        cleanup_transfer_root: bool,
        warning: str = "",
    ) -> None:
        """Persist pending download context for post-transfer finalization.

        Parameters
        ----------
        task_ids : sequence of str
            Globus task IDs submitted by ``sennet-clt``.
        transfer_root : pathlib.Path
            Local transfer root written by CLT.
        destination_uri : str
            User-selected final destination.
        datasets : sequence of SenNetDataset
            Dataset rows included in the transfer request.
        cleanup_transfer_root : bool
            Whether ``transfer_root`` is temporary staging and should be
            deleted when the transfer is canceled.
        warning : str
            Partial submission failure reported alongside accepted task IDs.

        Returns
        -------
        None
            Pending context is stored in-memory and keyed by task IDs.
        """
        key = self._task_key(task_ids)
        self._pending_downloads[key] = {
            "transfer_root": str(transfer_root),
            "destination_uri": destination_uri,
            "datasets": list(datasets),
            "cleanup_transfer_root": bool(cleanup_transfer_root),
            "warning": warning,
        }

    def _finalize_pending_download(
        self,
        *,
        task_ids: Sequence[str],
        all_succeeded: bool,
    ) -> str:
        """Finalize once. Return a terminal error for partial or missing output."""
        payload = self._pending_downloads.pop(self._task_key(task_ids), None)
        if payload is None:
            return ""

        root = Path(payload["transfer_root"])
        error = payload.get("warning", "")
        if not error and not all_succeeded:
            error = "Transfer finished with failures. Check Globus Activity."
        if not error:
            try:
                self._finalize_transfer_output(root, payload["destination_uri"], payload["datasets"])
                return ""
            except Exception as exc:
                # Retrying task status cannot repair a failed local copy. Never
                # let a subsequent successful poll hide this error.
                error = f"Could not verify or save the download. {exc}"
        self._remove_empty_staging_dir(root)
        if root.exists():
            error += f" Remaining files are in {root}."
        return error

    @staticmethod
    def _task_key(task_ids: Sequence[str]) -> tuple[str, ...]:
        """Return canonical tuple key for task-ID collection.

        Parameters
        ----------
        task_ids : sequence of str
            Task identifiers to normalize.

        Returns
        -------
        tuple of str
            Deduplicated lowercase task IDs sorted for stable dictionary keys.
        """
        unique = {str(task_id).strip().lower() for task_id in task_ids if str(task_id).strip()}
        return tuple(sorted(unique))

    @staticmethod
    def _cleanup_pending_transfer_root(payload: object) -> None:
        """Delete temporary pending transfer roots when cancellation occurs.

        Parameters
        ----------
        payload : object
            Pending download payload popped from internal tracking map.

        Returns
        -------
        None
            Deletes the tracked transfer root when marked as temporary staging.
        """
        if not isinstance(payload, dict):
            return
        if not bool(payload.get("cleanup_transfer_root", False)):
            return
        transfer_root_text = str(payload.get("transfer_root", "")).strip()
        if not transfer_root_text:
            return
        transfer_root = Path(transfer_root_text).expanduser().resolve()
        shutil.rmtree(transfer_root, ignore_errors=True)

    @staticmethod
    def _home_dir() -> Path:
        """Return normalized user home directory.

        Returns
        -------
        pathlib.Path
            Expanded and resolved home directory path.
        """
        return Path.home().expanduser().resolve()

__all__ = ["SenNetPortalTransferMixin"]
