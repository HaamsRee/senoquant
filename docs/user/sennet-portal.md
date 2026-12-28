# SenNet Portal

The **SenNet Portal** tab lets you discover and download SenNet datasets directly from SenoQuant.

Public dataset search works without a Globus login. Downloads use Globus and include **all files in each selected dataset**. Check free space before downloading.

The portal recognizes the original antibody-based imaging category and current protein imaging records such as COMET, CosMx Proteomics and PhenoCycler. Selecting a spatial proteomics assay alone does not guarantee that its files are microscopy images.

## Prerequisites

- `globus-cli` (which provides `globus`) is installed automatically with SenoQuant dependencies.
- `atlas-consortia-clt` (which provides `sennet-clt`) is installed automatically with SenoQuant dependencies.
- Install and configure **Globus Connect Personal (GCP)** on this computer. Start it and ensure it is connected. On a Mac, resume transfers if paused from the menu bar.
- Allow GCP to write to the download location. SenoQuant expects GCP's home directory to match your operating system home directory.
- Use the **Login** button in the **Connection** section to authenticate with Globus.
- For restricted data, use an authorized Globus identity. The optional API bearer token is for search and metadata access only.

## Connection panel

The **Connection** section includes runtime checks for Globus tools:

- **Globus status** and **Login/Logout** controls for CLI authentication.
- **GCP status** identifies a configured local endpoint. SenoQuant checks connectivity and pause state again before submitting the download.
- **Install Globus Connect Personal** button when GCP is not detected.
- **Check again** button to refresh status after installing/configuring GCP.

If your environment is behind a corporate firewall, GCP may require a **Setup Key**.
See the official Globus instructions:

- <https://docs.globus.org/globus-connect-personal/troubleshooting-guide/#generating-gcp-setup-key>

## Workflow

1. Open **SenNet Portal**.
2. Choose dataset filters:

    - **Dataset type** (or keep `Any antibody-based imaging`).
    - **Status** (default `Published`).
    - **Max results**.

3. Click **Find datasets**.
4. Review datasets in the table:

    - Only antibody-imaging datasets are included.
    - The table columns are: **SenNet ID**, **Type**, **Source type**, **Organ**, **Age**, **Status**, **Access**, and **Files**.
    - `Files = All` indicates the entire dataset will be downloaded.

5. Optionally use the filter row under the table headers:

    - Filters are available for all metadata columns (SenNet ID, Type, Source type, Organ, Age, Status, Access, Files).
    - Filters hide non-matching rows and exclude them from download.

6. Select rows to download:

    - **Select all** / **Clear all** apply only to rows currently visible in the table.
    - **Clear filters** resets all filters and shows all rows again.

7. Set a **Destination** folder.
8. Click **Download selected**. Keep SenoQuant and GCP open until the portal reports completion.
9. Open your destination and check the dataset folder and its accompanying metadata file.

## Supported extensions

The portal downloads whole datasets. SenoQuant checks individual files against its installed readers when you open them later.

## Dataset table columns and filters

- **Age column**:

    - `Age` is a best-effort normalized sample age value from SenNet metadata.
    - Age is shown as a display string such as `30 years` or `18 months`.
    - For `Mouse` sources, age is displayed in **months**; for other sources, age is displayed in **years**.
    - If age cannot be derived from available metadata, `Age` is shown as `Unknown`.

- **Age filter**:

    - The Age filter uses **Min** and **Max** numeric fields in the filter row under the `Age` header.
    - Rows match only when their numeric age value is within the specified bounds.
    - Rows with `Unknown` (non-numeric) age are excluded whenever a Min or Max age filter is active.
    - Non-numeric Min/Max inputs are ignored.

- **Filter selection behavior**:

    - When any filter is active, matching rows remain visible and selected, while non-matching rows are hidden and unchecked.
    - **Select all** / **Clear all** affect only currently visible rows.
    - **Clear filters** resets all categorical and age-range filters.

## Download troubleshooting

- **Login required** — Click **Login**, complete the browser sign-in, then click **Check again**. A browser session alone does not sign in the CLI.
- **Offline or paused** — Open Globus Connect Personal and resume transfers. Check access to the destination in its settings.
- **No task ID or partial submission** — Inspect [Globus Activity](https://app.globus.org/activity) before retrying. Some tasks may already be in progress. The portal continues monitoring any task IDs it received.
- **No downloaded files** — Verify that GCP uses the expected home folder and can write to the staging folder. Check the task's destination in Globus Activity.
- **Could not save** — Check free space and write access. If files remain in staging, the message gives the recovery path.

## Where files go

Each submission uses a new temporary folder so previous files cannot be mistaken for this download. For a destination inside your home folder, SenoQuant stages the files there. For an external disk or network destination, it stages them under `~/sennet-downloads/`. Allow enough local space for the selected datasets.

After Globus reports success, SenoQuant checks that every selected dataset folder contains nonempty data before moving or copying files and writing `sennet_dataset_metadata.json`. This checks for missing output. It does not validate every file or its image format.
