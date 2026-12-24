"""Thin compatibility wrapper forwarding to `app.ml.export_npu`."""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.ml.export_npu import (  # noqa: E402, F401
    benchmark_coreml_model,
    export_yolo_coreml,
    main,
    verify_coreml_model,
)

if __name__ == "__main__":
    raise SystemExit(main())
