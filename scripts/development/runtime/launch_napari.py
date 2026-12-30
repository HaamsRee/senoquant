"""Launch napari using the managed development or installer runtime."""

import sys

if sys.platform == "win32":
    # Qt can prevent the ONNX Runtime DLL from initializing if Qt loads first.
    import onnxruntime  # noqa: F401

def smoke_test(java_home) -> None:
    """Load the plugin through napari and verify the JVM used by the image reader."""
    import time

    import napari
    from qtpy.QtWidgets import QApplication
    from check_java import verify_java_and_bioformats

    viewer = napari.Viewer(show=False)
    try:
        _, widget = viewer.window.add_plugin_dock_widget("senoquant", "SenoQuant")
        deadline = time.monotonic() + 90
        while widget._sennet_portal_tab._active_workers:
            if time.monotonic() >= deadline:
                raise RuntimeError("SenNet Portal startup checks did not finish")
            QApplication.processEvents()
            time.sleep(0.02)
        QApplication.processEvents()
        verify_java_and_bioformats(java_home)
        print("[SenoQuant] Loaded SenoQuant in napari.", flush=True)
    finally:
        viewer.close()


def launch() -> None:
    from check_java import configure_java

    home = configure_java()
    if sys.argv[1:] == ["--smoke-test"]:
        smoke_test(home)
        return
    from napari.__main__ import main

    main()


if __name__ == "__main__":
    launch()
