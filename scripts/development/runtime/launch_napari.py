"""Start napari from the locked development environment."""

import sys

if sys.platform == "win32":
    # Qt can prevent the ONNX Runtime DLL from initializing if Qt loads first.
    import onnxruntime  # noqa: F401

if __name__ == "__main__":
    from check_java import configure_java

    configure_java()

    from napari.__main__ import main

    main()
