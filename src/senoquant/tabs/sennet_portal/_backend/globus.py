"""Globus auth and file discovery mixin for the SenNet Portal backend."""

from __future__ import annotations

import json
import shutil

from .api import SenNetPortalApiMixin
from .command import SenNetPortalCommandMixin
from .metadata import SenNetPortalMetadataMixin
from .paths import SenNetPortalPathMixin


class SenNetPortalGlobusMixin(
    SenNetPortalCommandMixin,
    SenNetPortalApiMixin,
    SenNetPortalMetadataMixin,
    SenNetPortalPathMixin,
):
    """Mixin containing Globus auth helpers and param-search file lookup."""

    def gcp_installation_status(self) -> tuple[bool, str]:
        """Return local Globus Connect Personal availability status.

        Returns
        -------
        tuple of (bool, str)
            A tuple where the first value indicates whether GCP appears
            available, and the second value contains a detail string.
        """
        if shutil.which("globus") is None:
            return False, "Globus CLI not found"

        local_id = self._run_command(["globus", "endpoint", "local-id"])
        if local_id.returncode != 0:
            stderr = (local_id.stderr or "").strip()
            stdout = (local_id.stdout or "").strip()
            detail = stderr or stdout or "Unable to verify Globus Connect Personal."
            if "No Globus Connect Personal installation found" in detail:
                return False, "Globus Connect Personal not installed"
            return False, detail

        endpoint_id_lines = (local_id.stdout or "").strip().splitlines()
        endpoint_id = endpoint_id_lines[0].strip() if endpoint_id_lines else ""
        if endpoint_id:
            return True, endpoint_id
        return False, "Globus Connect Personal not installed"

    def login_globus(self) -> None:
        """Run interactive Globus CLI login flow.

        Returns
        -------
        None
            The method returns when login command exits successfully.

        Raises
        ------
        RuntimeError
            If Globus CLI is unavailable or login command fails.
        """
        if shutil.which("globus") is None:
            raise RuntimeError(
                "Globus CLI was not found in PATH. Install `globus-cli` and retry."
            )

        login = self._run_command(["globus", "login"])
        if login.returncode != 0:
            stderr = (login.stderr or "").strip()
            stdout = (login.stdout or "").strip()
            detail = stderr or stdout or "Unknown Globus login error."
            raise RuntimeError(f"Globus login failed: {detail}")

        logged_in, detail = self.globus_login_status()
        if not logged_in:
            raise RuntimeError(f"Globus could not confirm login. {detail}")

    def logout_globus(self) -> None:
        """Run Globus CLI logout flow for the current profile.

        Returns
        -------
        None
            The method returns when logout command exits successfully.

        Raises
        ------
        RuntimeError
            If Globus CLI is unavailable or logout command fails.
        """
        if shutil.which("globus") is None:
            raise RuntimeError(
                "Globus CLI was not found in PATH. Install `globus-cli` and retry."
            )

        logout = self._run_command(["globus", "logout", "--yes"])
        if logout.returncode != 0:
            stderr = (logout.stderr or "").strip()
            stdout = (logout.stdout or "").strip()
            detail = stderr or stdout or "Unknown Globus logout error."
            raise RuntimeError(f"Globus logout failed: {detail}")

        self._globus_ls_ready_cache = False

    def globus_login_status(self) -> tuple[bool, str]:
        """Return Globus CLI installation and authentication status.

        Returns
        -------
        tuple of (bool, str)
            A tuple where the first value indicates whether the user is logged
            in, and the second value contains a human-readable status detail.
        """
        if shutil.which("globus") is None:
            self._globus_ls_ready_cache = False
            return False, "Globus CLI not found"

        whoami = self._run_command(["globus", "whoami"])
        identity = (whoami.stdout or "").strip()
        if whoami.returncode or not identity or "not logged in" in identity.lower():
            self._globus_ls_ready_cache = False
            return False, "Not logged in"

        self._globus_ls_ready_cache = True
        return True, identity.splitlines()[0].strip()

    def _check_transfer_connection(self) -> None:
        """Confirm the CLI session and a connected personal endpoint before staging."""
        # atlas-consortia-clt 1.0.5 prints login failures but exits with zero.
        logged_in, detail = self.globus_login_status()
        if detail == "Globus CLI not found":
            raise RuntimeError("Globus CLI not found. Reinstall SenoQuant or install globus-cli.")
        if not logged_in:
            raise RuntimeError(f"{detail}. Use Login in SenNet Portal and try again.")
        installed, endpoint = self.gcp_installation_status()
        if not installed:
            raise RuntimeError(
                f"{endpoint}. Install and configure Globus Connect Personal, "
                "then select Check again."
            )
        result = self._run_command(["globus", "endpoint", "show", endpoint, "--format", "json"])
        if result.returncode:
            message = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"Could not check Globus endpoint {endpoint}. {message}")
        try:
            payload = json.loads(result.stdout or "")
        except ValueError as exc:
            raise RuntimeError("Invalid Globus endpoint response. Try Check again.") from exc
        if isinstance(payload, dict) and payload.get("gcp_paused") is True:
            raise RuntimeError(
                "Globus Connect Personal is paused. Resume transfers from its menu bar icon."
            )
        if not isinstance(payload, dict) or payload.get("gcp_connected") is not True:
            raise RuntimeError(
                "Globus Connect Personal is offline or its connection is unconfirmed. "
                "Start it on this computer and check that it is connected."
            )

    def _extract_supported_paths_from_param_search_files(
        self,
        dataset_id: str,
        *,
        token: str | None,
    ) -> list[str]:
        """Resolve supported dataset file paths via parameterized file search.

        Parameters
        ----------
        dataset_id : str
            SenNet dataset identifier to resolve (``dataset_sennet_id``).
        token : str or None
            Optional bearer token used when querying Search API.

        Returns
        -------
        list of str
            Normalized dataset-relative paths with supported extensions.

        Notes
        -----
        The Search API endpoint ``/param-search/files`` returns per-file records
        with ``rel_path`` and ``file_extension`` fields. This method extracts
        compatible paths from that payload.
        """
        payload = self._fetch_json(
            self.PARAM_SEARCH_FILES_URL,
            params={"dataset_sennet_id": dataset_id},
            token=token,
        )
        if not isinstance(payload, list):
            return []
        return self._extract_supported_paths(payload)


__all__ = ["SenNetPortalGlobusMixin"]
