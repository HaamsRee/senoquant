"""Globus transfer submission, progress and cancellation controls."""

from __future__ import annotations

from qtpy.QtCore import QThread

from senoquant.tabs.sennet_portal._frontend.background import _RunWorker


class SenNetPortalDownloadMixin:
    """Present only confirmed submissions and verified completions."""

    def _download_selected(self) -> None:
        """Validate selection and start asynchronous download operation.

        Returns
        -------
        None
            Download starts in a worker thread when validation passes.
        """
        destination_text = self._destination_input.text().strip()
        if not destination_text:
            self._notify("Choose a destination folder before downloading.")
            return

        selected = self._selected_datasets()
        if not selected:
            self._notify("Select at least one dataset row to download.")
            return

        if self._download_locked or self._download_submitting:
            return
        self._download_submitting = True
        self._run_background(
            button=self._download_button,
            busy_text="Downloading...",
            run_callable=lambda: self._backend.download_datasets(selected, destination_text),
            on_success=self._on_download_complete,
            on_error_prefix="Download failed",
        )

    def _on_download_complete(self, result: dict[str, object]) -> None:
        """Display final download summary after a successful transfer.

        Parameters
        ----------
        result : dict of str to object
            Backend summary payload including counts and output destination.

        Returns
        -------
        None
            Status message is updated and emitted as a notification.
        """
        dataset_count = int(result.get("dataset_count", 0))
        file_count = int(result.get("file_count", 0))
        destination = str(result.get("destination", "")).strip()
        download_scope = self._download_scope(result, file_count)
        task_ids = [str(task_id).strip() for task_id in result.get("task_ids", []) if str(task_id).strip()]
        if not task_ids:
            self._notify("No Globus task ID received. Check Globus Activity before retrying.")
            self._stop_download_monitoring()
            self._download_progress_bar.setVisible(False)
            self._download_speed_label.setVisible(False)
            return

        self._download_locked = True
        self._download_task_ids = task_ids
        self._download_summary = {
            "dataset_count": dataset_count,
            "file_count": file_count,
            "destination": destination,
            "download_scope": download_scope,
        }
        self._download_progress_bar.setVisible(True)
        self._download_progress_bar.setValue(0)
        self._download_speed_label.setVisible(True)
        self._download_speed_label.setText("Transfer in progress: 0%")
        self._download_button.setEnabled(False)
        self._cancel_download_button.setEnabled(True)
        if result.get("warning"):
            self._notify(f"{result['warning']} Monitoring the accepted tasks.")
        elif download_scope == "dataset":
            self._notify(
                f"Transfer initiated for {dataset_count} dataset(s). Monitoring progress..."
            )
        else:
            self._notify(
                f"Transfer initiated for {dataset_count} dataset(s), {file_count} file(s). Monitoring progress..."
            )
        self._start_download_monitoring()

    def _start_download_monitoring(self) -> None:
        """Begin polling Globus task status for active transfer task IDs."""
        if not self._download_task_ids:
            self._download_locked = False
            self._download_button.setEnabled(bool(self._datasets))
            self._cancel_download_button.setEnabled(False)
            return
        self._download_monitor_in_flight = False
        self._download_poll_timer.start()
        self._poll_download_tasks()

    def _stop_download_monitoring(self) -> None:
        """Stop task polling and release download lock state."""
        self._download_task_ids = []
        self._download_monitor_in_flight = False
        if hasattr(self._download_poll_timer, "stop"):
            self._download_poll_timer.stop()
        self._download_locked = False
        self._download_button.setEnabled(bool(self._datasets))
        self._cancel_download_button.setEnabled(False)

    def _poll_download_tasks(self) -> None:
        """Poll backend for aggregate transfer progress in a worker thread."""
        if not self._download_task_ids:
            self._stop_download_monitoring()
            return
        if self._download_monitor_in_flight:
            return
        self._download_monitor_in_flight = True

        task_ids = list(self._download_task_ids)
        thread = QThread(self)
        worker = _RunWorker(lambda: self._backend.download_tasks_status(task_ids))
        worker.moveToThread(thread)

        def handle_success(payload: dict[str, object]) -> None:
            if self._download_task_ids == task_ids:
                self._download_monitor_in_flight = False
                self._on_download_progress(payload)
            self._finish_background(thread, worker, self._download_button, "Download selected")

        def handle_error(message: str) -> None:
            if self._download_task_ids == task_ids:
                self._download_monitor_in_flight = False
                self._notify(f"Could not check progress. SenoQuant will retry automatically. {message}")
            self._finish_background(thread, worker, self._download_button, "Download selected")

        thread.started.connect(worker.run)
        worker.finished.connect(handle_success)
        worker.error.connect(handle_error)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(worker.deleteLater)

        self._active_workers.append((thread, worker))
        thread.start()

    def _on_download_progress(self, status: dict[str, object]) -> None:
        """Update progress widgets from aggregated transfer status payload."""
        if not self._download_locked:
            return
        percent = int(status.get("progress_percent", 0) or 0)
        speed_bps = int(status.get("speed_bps", 0) or 0)
        files_total = int(status.get("files", 0) or 0)
        files_transferred = int(status.get("files_transferred", 0) or 0)
        subtasks_completed = int(status.get("subtasks_completed", 0) or 0)
        subtasks_total = int(status.get("subtasks_total", 0) or 0)
        if files_total > 0:
            completed_text = f"{max(0, min(files_total, files_transferred))}/{files_total} files"
        else:
            completed_text = f"{subtasks_completed}/{subtasks_total} subtasks"
        overall = str(status.get("overall_status", "UNKNOWN")).strip() or "UNKNOWN"
        self._download_progress_bar.setValue(max(0, min(100, percent)))
        self._download_speed_label.setText(
            f"Transfer {overall}: {percent}% ({completed_text}), "
            f"{self._format_bps(speed_bps)}"
        )

        if not bool(status.get("all_complete", False)):
            return

        dataset_count = int(self._download_summary.get("dataset_count", 0) or 0)
        file_count = int(self._download_summary.get("file_count", 0) or 0)
        destination = str(self._download_summary.get("destination", "")).strip()
        download_scope = self._download_scope(self._download_summary, file_count)
        all_succeeded = bool(status.get("all_succeeded", False))
        self._stop_download_monitoring()
        if all_succeeded:
            if download_scope == "dataset":
                self._notify(
                    f"Transfer complete: {dataset_count} dataset(s) to {destination}."
                )
            else:
                self._notify(
                    f"Transfer complete: {dataset_count} dataset(s), {file_count} file(s) to {destination}."
                )
        else:
            error = status.get("error") or "Transfer finished with failures. Check Globus Activity."
            self._notify(str(error))

    @staticmethod
    def _download_scope(payload: dict[str, object], file_count: int) -> str:
        """Return normalized download scope from a backend/UI summary payload."""
        scope = str(payload.get("download_scope", "")).strip().lower()
        if scope:
            return scope
        if file_count == 0:
            return "dataset"
        return "file"

    def cancel_active_downloads(self) -> None:
        """Cancel active transfer tasks and stop monitoring state."""
        task_ids = list(self._download_task_ids)
        try:
            self._backend.cancel_download_tasks(task_ids)
        except Exception:
            pass
        if not task_ids:
            self._download_progress_bar.setValue(0)
            self._download_speed_label.setText("")
            self._download_progress_bar.setVisible(False)
            self._download_speed_label.setVisible(False)
            self._cancel_download_button.setEnabled(False)
            return
        self._stop_download_monitoring()
        self._download_summary = {}
        self._download_progress_bar.setValue(0)
        self._download_speed_label.setText("")
        self._download_progress_bar.setVisible(False)
        self._download_speed_label.setVisible(False)
        self._notify("Download canceled.")
