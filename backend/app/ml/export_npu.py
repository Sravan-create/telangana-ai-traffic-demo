"""CoreML / Apple Neural Engine (ANE) export and verification for YOLO11n."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import statistics
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import coremltools as ct
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_MODELS_DIR = BACKEND_DIR / "models"


@contextmanager
def _working_directory(target_dir: Path):
    prev_cwd = Path.cwd()
    os.chdir(target_dir)
    try:
        yield
    finally:
        os.chdir(prev_cwd)


def _build_dummy_inputs(spec: Any, imgsz: int) -> dict[str, Any]:
    """Construct valid CoreML inputs matching the compiled model's input spec."""
    inputs: dict[str, Any] = {}
    for inp in spec.description.input:
        inp_type = inp.type.WhichOneof("Type")
        if inp_type == "imageType":
            width = int(inp.type.imageType.width or imgsz)
            height = int(inp.type.imageType.height or imgsz)
            inputs[inp.name] = Image.new("RGB", (width, height), color=(28, 34, 44))
        elif inp_type == "multiArrayType":
            shape = [int(dim) if int(dim) > 0 else 1 for dim in inp.type.multiArrayType.shape]
            if not shape:
                shape = [1, 3, imgsz, imgsz]
            inputs[inp.name] = np.zeros(tuple(shape), dtype=np.float32)
        elif inp_type == "doubleType":
            lower_name = inp.name.lower()
            if "iou" in lower_name:
                inputs[inp.name] = 0.45
            elif "conf" in lower_name:
                inputs[inp.name] = 0.25
            else:
                inputs[inp.name] = 0.5
        elif inp_type == "int64Type":
            inputs[inp.name] = 1
    return inputs


def compute_unit_label(compute_unit: ct.ComputeUnit) -> str:
    """Return a clean hardware telemetry label for the selected CoreML ComputeUnit."""
    if compute_unit == ct.ComputeUnit.CPU_AND_NE:
        return "M4 Apple Neural Engine (ANE)"
    if compute_unit == ct.ComputeUnit.ALL:
        return "M4 Apple Silicon (ANE + GPU + CPU)"
    if compute_unit == ct.ComputeUnit.CPU_AND_GPU:
        return "M4 Apple GPU (Metal + CPU)"
    return "Apple Silicon CPU"


def benchmark_coreml_model(
    mlmodel: ct.models.MLModel,
    imgsz: int = 640,
    warmup_runs: int = 3,
    timed_runs: int = 10,
) -> dict[str, Any]:
    """Run warmup and timed inference calls on an already-loaded CoreML MLModel."""
    spec = mlmodel.get_spec()
    dummy_inputs = _build_dummy_inputs(spec, imgsz=imgsz)

    for _ in range(max(1, warmup_runs)):
        mlmodel.predict(dummy_inputs)

    latencies_ms: list[float] = []
    last_outputs: dict[str, Any] = {}
    for _ in range(max(1, timed_runs)):
        t0 = time.perf_counter()
        last_outputs = mlmodel.predict(dummy_inputs)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    output_shapes = {
        k: (list(v.shape) if isinstance(v, np.ndarray) else type(v).__name__)
        for k, v in last_outputs.items()
    }
    return {
        "warmup_ms": round(latencies_ms[0], 3),
        "avg_ms": round(statistics.mean(latencies_ms), 3),
        "min_ms": round(min(latencies_ms), 3),
        "p50_ms": round(statistics.median(latencies_ms), 3),
        "output_shapes": output_shapes,
        "input_names": [inp.name for inp in spec.description.input],
        "output_names": [out.name for out in spec.description.output],
    }


def verify_coreml_model(
    mlpackage_path: Path,
    imgsz: int = 640,
    allow_all_fallback: bool = True,
) -> dict[str, Any]:
    """Load a `.mlpackage` with CPU_AND_NE (falling back to ALL only if required) and benchmark."""
    units_to_try = [ct.ComputeUnit.CPU_AND_NE]
    if allow_all_fallback:
        units_to_try.append(ct.ComputeUnit.ALL)

    last_exc: Exception | None = None
    for cu in units_to_try:
        try:
            mlmodel = ct.models.MLModel(str(mlpackage_path), compute_units=cu)
            stats = benchmark_coreml_model(mlmodel, imgsz=imgsz)
            return {
                "model_path": str(mlpackage_path),
                "compute_unit": cu,
                "compute_unit_label": compute_unit_label(cu),
                **stats,
            }
        except Exception as exc:  # pragma: no cover - hardware/OS dependent
            last_exc = exc
            logger.warning("CoreML load/predict failed on %s: %s", cu, exc)

    raise RuntimeError(f"Failed to verify CoreML model {mlpackage_path}: {last_exc}") from last_exc


def _resolve_source_weights(model_name: str, models_dir: Path) -> str:
    candidate = Path(model_name)
    if candidate.exists():
        return str(candidate.resolve())
    in_models = models_dir / candidate.name
    if in_models.exists():
        return str(in_models.resolve())
    in_backend = BACKEND_DIR / candidate.name
    if in_backend.exists():
        return str(in_backend.resolve())
    return model_name


def export_yolo_coreml(
    model_name: str = "yolo11n.pt",
    output_dir: str | Path | None = None,
    imgsz: int = 640,
    half: bool = True,
    force: bool = False,
) -> Path:
    """Export YOLO weights to Apple CoreML `.mlpackage` and verify CPU_AND_NE execution.

    Attempts `nms=True, half=half` first and falls back to `half=False` or `nms=False`
    only if CoreML export or ANE execution fails with the stricter flags.
    """
    from ultralytics import YOLO

    models_dir = Path(output_dir).resolve() if output_dir else DEFAULT_MODELS_DIR
    models_dir.mkdir(parents=True, exist_ok=True)
    target_mlpackage = models_dir / f"{Path(model_name).stem}.mlpackage"

    if target_mlpackage.exists() and not force:
        try:
            verify_coreml_model(target_mlpackage, imgsz=imgsz, allow_all_fallback=True)
            return target_mlpackage
        except Exception as exc:
            logger.warning("Existing %s failed verification (%s); re-exporting.", target_mlpackage, exc)

    attempts: list[tuple[bool, bool]] = [(True, bool(half))]
    if half:
        attempts.append((True, False))
    attempts.append((False, bool(half)))
    if half:
        attempts.append((False, False))

    # Deduplicate while preserving preference order.
    dedup_attempts: list[tuple[bool, bool]] = []
    for item in attempts:
        if item not in dedup_attempts:
            dedup_attempts.append(item)

    weights_ref = _resolve_source_weights(model_name, models_dir)

    with _working_directory(models_dir):
        model = YOLO(weights_ref)
        last_error: Exception | None = None

        # Prefer CPU_AND_NE across export attempts before ever considering ComputeUnit.ALL.
        for allow_all in (False, True):
            for nms_flag, half_flag in dedup_attempts:
                try:
                    logger.info(
                        "Exporting %s to CoreML (imgsz=%s, nms=%s, half=%s, allow_all=%s)...",
                        model_name,
                        imgsz,
                        nms_flag,
                        half_flag,
                        allow_all,
                    )
                    exported = Path(
                        model.export(
                            format="coreml",
                            imgsz=imgsz,
                            nms=nms_flag,
                            half=half_flag,
                        )
                    ).resolve()

                    if not exported.exists():
                        raise FileNotFoundError(f"Expected exported CoreML package at {exported}")

                    if exported != target_mlpackage.resolve():
                        if target_mlpackage.exists():
                            shutil.rmtree(target_mlpackage)
                        shutil.move(str(exported), str(target_mlpackage))

                    verify_coreml_model(
                        target_mlpackage,
                        imgsz=imgsz,
                        allow_all_fallback=allow_all,
                    )
                    return target_mlpackage
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "CoreML export/verify failed (nms=%s, half=%s, allow_all=%s): %s",
                        nms_flag,
                        half_flag,
                        allow_all,
                        exc,
                    )

    raise RuntimeError(f"Unable to export and verify CoreML model for {model_name}: {last_error}")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for exporting and benchmarking YOLO11n CoreML on M4 ANE."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Export YOLO11n to Apple CoreML (.mlpackage) for M4 ANE.")
    parser.add_argument("--model", default="yolo11n.pt", help="YOLO weights path or model name.")
    parser.add_argument("--output-dir", default=None, help="Output directory for .mlpackage (default: backend/models).")
    parser.add_argument("--imgsz", type=int, default=640, help="Square model input dimension.")
    parser.add_argument("--no-half", action="store_true", help="Disable FP16 export on initial attempt.")
    parser.add_argument("--force", action="store_true", help="Force re-export even if valid .mlpackage exists.")
    args = parser.parse_args(argv)

    mlpackage_path = export_yolo_coreml(
        model_name=args.model,
        output_dir=args.output_dir,
        imgsz=args.imgsz,
        half=not args.no_half,
        force=args.force,
    )
    verification = verify_coreml_model(mlpackage_path, imgsz=args.imgsz, allow_all_fallback=True)
    print(
        f"[CoreML Export Ready] path={verification['model_path']} | "
        f"compute_unit={verification['compute_unit_label']} | "
        f"avg_ms={verification['avg_ms']} | min_ms={verification['min_ms']} | "
        f"outputs={verification['output_shapes']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
