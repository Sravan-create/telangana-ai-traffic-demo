"""Apple M4 Neural Engine (ANE) CoreML vehicle detector with DPDP privacy masking."""

from __future__ import annotations

import base64
import logging
import time
from pathlib import Path
from typing import Any

import coremltools as ct
import cv2
import numpy as np
from PIL import Image

from app.ml.export_npu import BACKEND_DIR, compute_unit_label, export_yolo_coreml

logger = logging.getLogger(__name__)

VEHICLE_TYPES = ("two_wheeler", "auto_rickshaw", "car", "bus", "ambulance")

PCU_WEIGHTS: dict[str, float] = {
    "two_wheeler": 0.5,
    "auto_rickshaw": 1.0,
    "car": 1.0,
    "bus": 3.0,
    "ambulance": 2.0,
}

# COCO class index -> Telangana Indian traffic vehicle class
COCO_TO_INDIAN_TYPE: dict[int, str] = {
    1: "two_wheeler",   # bicycle
    2: "car",           # car
    3: "two_wheeler",   # motorcycle
    5: "bus",           # bus
    7: "bus",           # truck / heavy commercial
}

TYPE_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "two_wheeler": (245, 195, 55),
    "auto_rickshaw": (70, 225, 145),
    "car": (240, 220, 60),
    "bus": (60, 175, 255),
    "ambulance": (75, 75, 255),
}

TYPE_SHORT_TAG: dict[str, str] = {
    "two_wheeler": "2W",
    "auto_rickshaw": "AUTO",
    "car": "CAR",
    "bus": "BUS",
    "ambulance": "AMBULANCE",
}


def _empty_counts() -> dict[str, int]:
    return {vtype: 0 for vtype in VEHICLE_TYPES}


def _compute_iou(box_a: list[int], box_b: list[int]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return inter / float(area_a + area_b - inter)


def _blur_roi(image: np.ndarray, x1: int, y1: int, x2: int, y2: int, ksize: int = 19) -> None:
    """In-place Gaussian blur over a clamped rectangular ROI on `image`."""
    h, w = image.shape[:2]
    cx1 = max(0, min(w - 1, int(x1)))
    cy1 = max(0, min(h - 1, int(y1)))
    cx2 = max(0, min(w, int(x2)))
    cy2 = max(0, min(h, int(y2)))
    if cx2 - cx1 < 3 or cy2 - cy1 < 3:
        return
    roi = image[cy1:cy2, cx1:cx2]
    image[cy1:cy2, cx1:cx2] = cv2.GaussianBlur(roi, (ksize, ksize), 0)


class NPUVehicleDetector:
    """Real-time CoreML M4 Apple Neural Engine vehicle detector and DPDP privacy masker."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        conf_threshold: float = 0.25,
    ) -> None:
        default_path = BACKEND_DIR / "models" / "yolo11n.mlpackage"
        self.model_path = Path(model_path).resolve() if model_path else default_path
        self.conf_threshold = float(conf_threshold)

        self.active_compute_unit: str = "Uninitialized"
        self.mlmodel: ct.models.MLModel | None = None
        self._torch_model: Any = None
        self._torch_device: str = "cpu"

        self._input_name: str = "image"
        self._input_is_image: bool = True
        self._input_w: int = 640
        self._input_h: int = 640
        self._iou_input_name: str | None = None
        self._conf_input_name: str | None = None

    def _inspect_coreml_spec(self, mlmodel: ct.models.MLModel) -> None:
        spec = mlmodel.get_spec()
        self._iou_input_name = None
        self._conf_input_name = None
        for inp in spec.description.input:
            itype = inp.type.WhichOneof("Type")
            if itype == "imageType":
                self._input_name = inp.name
                self._input_is_image = True
                self._input_w = int(inp.type.imageType.width or 640)
                self._input_h = int(inp.type.imageType.height or 640)
            elif itype == "multiArrayType":
                self._input_name = inp.name
                self._input_is_image = False
                shape = [int(d) for d in inp.type.multiArrayType.shape]
                if len(shape) >= 4:
                    self._input_h = shape[-2] if shape[-2] > 0 else 640
                    self._input_w = shape[-1] if shape[-1] > 0 else 640
            elif itype == "doubleType":
                lower = inp.name.lower()
                if "iou" in lower:
                    self._iou_input_name = inp.name
                elif "conf" in lower:
                    self._conf_input_name = inp.name

    def load(self) -> dict[str, Any]:
        """Load CoreML `.mlpackage` onto M4 ANE (`CPU_AND_NE`), falling back only if needed."""
        if not self.model_path.exists():
            logger.info("CoreML model missing at %s; running export_yolo_coreml().", self.model_path)
            self.model_path = export_yolo_coreml(output_dir=self.model_path.parent)

        warmup_frame = np.zeros((480, 640, 3), dtype=np.uint8)

        for cu in (ct.ComputeUnit.CPU_AND_NE, ct.ComputeUnit.ALL):
            try:
                candidate = ct.models.MLModel(str(self.model_path), compute_units=cu)
                self._inspect_coreml_spec(candidate)
                self.mlmodel = candidate
                self.active_compute_unit = compute_unit_label(cu)

                # Warmup run to compile ANE plan and measure true steady-state warmup time
                t0 = time.perf_counter()
                self._predict_raw(warmup_frame)
                warmup_ms = (time.perf_counter() - t0) * 1000.0
                # Second warmup so first ANE graph compilation isn't counted as steady latency
                t1 = time.perf_counter()
                self._predict_raw(warmup_frame)
                steady_ms = (time.perf_counter() - t1) * 1000.0

                logger.info(
                    "Loaded CoreML detector on %s (cold=%.2fms, steady=%.2fms)",
                    self.active_compute_unit,
                    warmup_ms,
                    steady_ms,
                )
                return {
                    "compute_unit": self.active_compute_unit,
                    "model_path": str(self.model_path),
                    "warmup_ms": round(steady_ms, 2),
                    "status": "ready",
                }
            except Exception as exc:
                logger.warning("Failed to initialize CoreML on %s: %s", cu, exc)
                self.mlmodel = None

        # Last-resort PyTorch fallback if CoreML fails completely
        import torch
        from ultralytics import YOLO

        pt_path = self.model_path.with_suffix(".pt")
        weights = str(pt_path) if pt_path.exists() else "yolo11n.pt"
        self._torch_device = "mps" if torch.backends.mps.is_available() else "cpu"
        self._torch_model = YOLO(weights)
        self.active_compute_unit = (
            "M4 Apple GPU (PyTorch MPS)" if self._torch_device == "mps" else "Apple Silicon CPU (PyTorch)"
        )

        t0 = time.perf_counter()
        self._torch_model.predict(warmup_frame, device=self._torch_device, verbose=False)
        warmup_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "compute_unit": self.active_compute_unit,
            "model_path": weights,
            "warmup_ms": round(warmup_ms, 2),
            "status": "ready",
        }

    def _prepare_letterbox(self, frame_bgr: np.ndarray) -> tuple[np.ndarray, float, int, int, int, int]:
        orig_h, orig_w = frame_bgr.shape[:2]
        tw, th = self._input_w, self._input_h
        if orig_w == tw and orig_h < th:
            # Fast path for standard 640x480 -> 640x640 letterbox
            scale = 1.0
            pad_x = 0
            pad_y = (th - orig_h) // 2
            bottom_pad = th - orig_h - pad_y
            padded = cv2.copyMakeBorder(
                frame_bgr, pad_y, bottom_pad, 0, 0, cv2.BORDER_CONSTANT, value=(114, 114, 114)
            )
            return padded, scale, pad_x, pad_y, orig_w, orig_h

        scale = min(tw / float(orig_w), th / float(orig_h))
        new_w = int(round(orig_w * scale))
        new_h = int(round(orig_h * scale))
        resized = (
            frame_bgr
            if (new_w == orig_w and new_h == orig_h)
            else cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        )
        pad_x = (tw - new_w) // 2
        pad_y = (th - new_h) // 2
        padded = cv2.copyMakeBorder(
            resized,
            pad_y,
            th - new_h - pad_y,
            pad_x,
            tw - new_w - pad_x,
            cv2.BORDER_CONSTANT,
            value=(114, 114, 114),
        )
        return padded, scale, pad_x, pad_y, orig_w, orig_h

    def _predict_raw(self, frame_bgr: np.ndarray) -> tuple[list[dict[str, Any]], float]:
        """Run CoreML (or PyTorch fallback) inference and return decoded traffic detections + latency ms."""
        if self.mlmodel is None and self._torch_model is None:
            self.load()

        if self.mlmodel is not None:
            t0 = time.perf_counter()
            padded_bgr, scale, pad_x, pad_y, orig_w, orig_h = self._prepare_letterbox(frame_bgr)
            rgb = cv2.cvtColor(padded_bgr, cv2.COLOR_BGR2RGB)

            if self._input_is_image:
                model_input: dict[str, Any] = {self._input_name: Image.fromarray(rgb)}
            else:
                arr = np.ascontiguousarray(rgb.transpose(2, 0, 1), dtype=np.float32) / 255.0
                model_input = {self._input_name: arr[None, ...]}

            if self._iou_input_name is not None:
                model_input[self._iou_input_name] = 0.45
            if self._conf_input_name is not None:
                model_input[self._conf_input_name] = self.conf_threshold

            outputs = self.mlmodel.predict(model_input)
            detections = self._decode_coreml_outputs(outputs, scale, pad_x, pad_y, orig_w, orig_h)
            inference_ms = (time.perf_counter() - t0) * 1000.0
            return detections, inference_ms

        # PyTorch MPS/CPU fallback
        t0 = time.perf_counter()
        results = self._torch_model.predict(
            frame_bgr,
            conf=self.conf_threshold,
            device=self._torch_device,
            verbose=False,
        )
        detections = []
        if results and results[0].boxes is not None:
            boxes = results[0].boxes
            xyxy = boxes.xyxy.cpu().numpy()
            cls_ids = boxes.cls.cpu().numpy().astype(int)
            confs = boxes.conf.cpu().numpy()
            for idx, (box, cid, conf) in enumerate(zip(xyxy, cls_ids, confs)):
                vtype = COCO_TO_INDIAN_TYPE.get(int(cid))
                if vtype is None:
                    continue
                detections.append(
                    {
                        "id": f"pt-{idx}",
                        "type": vtype,
                        "bbox": [int(box[0]), int(box[1]), int(box[2]), int(box[3])],
                        "confidence": round(float(conf), 3),
                        "is_emergency": False,
                        "pcu": PCU_WEIGHTS[vtype],
                    }
                )
        inference_ms = (time.perf_counter() - t0) * 1000.0
        return detections, inference_ms

    def _map_box_to_orig(
        self,
        cx: float,
        cy: float,
        bw: float,
        bh: float,
        normalized: bool,
        scale: float,
        pad_x: int,
        pad_y: int,
        orig_w: int,
        orig_h: int,
    ) -> list[int]:
        if normalized:
            cx *= self._input_w
            bw *= self._input_w
            cy *= self._input_h
            bh *= self._input_h
        x1 = (cx - bw * 0.5 - pad_x) / scale
        y1 = (cy - bh * 0.5 - pad_y) / scale
        x2 = (cx + bw * 0.5 - pad_x) / scale
        y2 = (cy + bh * 0.5 - pad_y) / scale
        return [
            max(0, min(orig_w - 1, int(round(x1)))),
            max(0, min(orig_h - 1, int(round(y1)))),
            max(1, min(orig_w, int(round(x2)))),
            max(1, min(orig_h, int(round(y2)))),
        ]

    def _decode_coreml_outputs(
        self,
        outputs: dict[str, Any],
        scale: float,
        pad_x: int,
        pad_y: int,
        orig_w: int,
        orig_h: int,
    ) -> list[dict[str, Any]]:
        """Decode both CoreML `nms=True` (`coordinates`+`confidence`) and `nms=False` tensor outputs."""
        # Path 1: nms=True outputs
        coord_arr = outputs.get("coordinates") if "coordinates" in outputs else outputs.get("boxes")
        conf_arr = outputs.get("confidence") if "confidence" in outputs else outputs.get("scores")

        if coord_arr is not None and conf_arr is not None:
            coords = np.asarray(coord_arr)
            confs = np.asarray(conf_arr)
            if coords.ndim == 3:
                coords = coords[0]
            if confs.ndim == 3:
                confs = confs[0]
            if coords.shape[0] == 0 or confs.shape[0] == 0:
                return []

            class_ids = np.argmax(confs, axis=1)
            scores = confs[np.arange(confs.shape[0]), class_ids]
            normalized = bool(coords.max() <= 1.5)

            detections: list[dict[str, Any]] = []
            for idx in range(coords.shape[0]):
                score = float(scores[idx])
                if score < self.conf_threshold:
                    continue
                vtype = COCO_TO_INDIAN_TYPE.get(int(class_ids[idx]))
                if vtype is None:
                    continue
                cx, cy, bw, bh = [float(v) for v in coords[idx][:4]]
                bbox = self._map_box_to_orig(
                    cx, cy, bw, bh, normalized, scale, pad_x, pad_y, orig_w, orig_h
                )
                if bbox[2] <= bbox[0] + 2 or bbox[3] <= bbox[1] + 2:
                    continue
                detections.append(
                    {
                        "id": f"ane-{idx}",
                        "type": vtype,
                        "bbox": bbox,
                        "confidence": round(score, 3),
                        "is_emergency": False,
                        "pcu": PCU_WEIGHTS[vtype],
                    }
                )
            return detections

        # Path 2: nms=False raw tensor (e.g., (1, 84, 8400) or (1, 8400, 84))
        raw_tensor: np.ndarray | None = None
        for val in outputs.values():
            arr = np.asarray(val)
            if arr.ndim in (2, 3) and arr.size > 0:
                raw_tensor = arr[0] if arr.ndim == 3 else arr
                break
        if raw_tensor is None or raw_tensor.size == 0:
            return []

        if raw_tensor.shape[0] < raw_tensor.shape[1]:
            raw_tensor = raw_tensor.T  # -> (num_boxes, 4 + num_classes)
        if raw_tensor.shape[1] <= 4:
            return []

        boxes_xywh = raw_tensor[:, :4]
        cls_scores = raw_tensor[:, 4:]
        max_scores = cls_scores.max(axis=1)
        keep_mask = max_scores >= self.conf_threshold
        if not np.any(keep_mask):
            return []

        boxes_xywh = boxes_xywh[keep_mask]
        cls_scores = cls_scores[keep_mask]
        max_scores = max_scores[keep_mask]
        class_ids = np.argmax(cls_scores, axis=1)
        normalized = bool(boxes_xywh.max() <= 1.5)

        nms_boxes: list[list[int]] = []
        nms_confs: list[float] = []
        nms_types: list[str] = []

        for idx in range(boxes_xywh.shape[0]):
            vtype = COCO_TO_INDIAN_TYPE.get(int(class_ids[idx]))
            if vtype is None:
                continue
            cx, cy, bw, bh = [float(v) for v in boxes_xywh[idx]]
            bbox = self._map_box_to_orig(
                cx, cy, bw, bh, normalized, scale, pad_x, pad_y, orig_w, orig_h
            )
            w_box = bbox[2] - bbox[0]
            h_box = bbox[3] - bbox[1]
            if w_box <= 2 or h_box <= 2:
                continue
            nms_boxes.append([bbox[0], bbox[1], w_box, h_box])
            nms_confs.append(float(max_scores[idx]))
            nms_types.append(vtype)

        if not nms_boxes:
            return []

        indices = cv2.dnn.NMSBoxes(nms_boxes, nms_confs, self.conf_threshold, 0.45)
        if len(indices) == 0:
            return []

        flat_indices = [int(i[0]) if isinstance(i, (list, tuple, np.ndarray)) else int(i) for i in indices]
        detections = []
        for rank, sel in enumerate(flat_indices):
            x, y, w_box, h_box = nms_boxes[sel]
            vtype = nms_types[sel]
            detections.append(
                {
                    "id": f"ane-{rank}",
                    "type": vtype,
                    "bbox": [x, y, x + w_box, y + h_box],
                    "confidence": round(nms_confs[sel], 3),
                    "is_emergency": False,
                    "pcu": PCU_WEIGHTS[vtype],
                }
            )
        return detections

    @staticmethod
    def _deduplicate_cross_class(
        detections: list[dict[str, Any]],
        iou_threshold: float = 0.62,
    ) -> list[dict[str, Any]]:
        """Suppress cross-class duplicates (e.g. COCO truck+bus or car+bus on the same vehicle)."""
        if len(detections) <= 1:
            return detections
        ordered = sorted(detections, key=lambda d: d["confidence"], reverse=True)
        kept: list[dict[str, Any]] = []
        for cand in ordered:
            if any(_compute_iou(cand["bbox"], prev["bbox"]) >= iou_threshold for prev in kept):
                continue
            kept.append(cand)
        return kept

    @staticmethod
    def _refine_indian_classes(
        frame_bgr: np.ndarray,
        detections: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Reclassify Indian yellow/green auto-rickshaws mislabeled by COCO as car or bus."""
        h, w = frame_bgr.shape[:2]
        for det in detections:
            if det["type"] not in ("car", "bus"):
                continue
            x1, y1, x2, y2 = det["bbox"]
            bw = x2 - x1
            bh = y2 - y1
            if bw < 14 or bh < 18 or bw >= 175:
                continue
            cx1, cy1 = max(0, x1), max(0, y1)
            cx2, cy2 = min(w, x2), min(h, y2)
            if cx2 - cx1 < 10 or cy2 - cy1 < 12:
                continue

            roi = frame_bgr[cy1:cy2, cx1:cx2]
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            hue = hsv[:, :, 0]
            sat = hsv[:, :, 1]
            val = hsv[:, :, 2]

            yellow_frac = float(np.mean((hue >= 16) & (hue <= 34) & (sat >= 80) & (val >= 70)))
            green_frac = float(np.mean((hue >= 36) & (hue <= 86) & (sat >= 65) & (val >= 45)))
            top_hsv = hsv[: max(1, (cy2 - cy1) // 2), :, :]
            white_top_frac = float(np.mean((top_hsv[:, :, 1] <= 55) & (top_hsv[:, :, 2] >= 165)))

            # Preserve white+green TSRTC city buses (high white upper body and minimal yellow cowl)
            if det["type"] == "bus" and white_top_frac >= 0.27 and yellow_frac < 0.045:
                continue

            is_yellow_auto = yellow_frac >= 0.13
            is_green_yellow_auto = (
                green_frac >= 0.08
                and (yellow_frac + green_frac) >= 0.14
                and (white_top_frac <= 0.32 or yellow_frac >= 0.045)
            )
            if is_yellow_auto or is_green_yellow_auto:
                det["type"] = "auto_rickshaw"
                det["pcu"] = PCU_WEIGHTS["auto_rickshaw"]
        return detections

    @staticmethod
    def _enrich_spatial_fields(
        detections: list[dict[str, Any]],
        frame_w: int,
        frame_h: int,
    ) -> float:
        """Populate spatial projection fields on every detection and return max emergency proximity."""
        fw = float(max(1, frame_w))
        fh = float(max(1, frame_h))
        max_emergency_proximity = 0.0

        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            bw = max(0, int(x2) - int(x1))
            bh = max(0, int(y2) - int(y1))
            bbox_area = int(bw * bh)
            bottom_y_norm = round(max(0.0, min(1.0, float(y2) / fh)), 4)
            x_center_norm = round(max(0.0, min(1.0, ((float(x1) + float(x2)) * 0.5) / fw)), 4)
            lane_idx = 0 if x_center_norm < 0.5 else 1

            det["bbox_area"] = bbox_area
            det["bottom_y_norm"] = bottom_y_norm
            det["x_center_norm"] = x_center_norm
            det["lane_idx"] = lane_idx

            if det.get("is_emergency") or det.get("type") == "ambulance":
                prox = round(bottom_y_norm * 0.7 + min(1.0, bbox_area / 45000.0) * 0.3, 4)
                if prox > max_emergency_proximity:
                    max_emergency_proximity = prox

        return max_emergency_proximity

    @staticmethod
    def _normalize_synthetic_hints(
        synthetic_hints: list[dict[str, Any]],
        frame_w: int,
        frame_h: int,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for idx, hint in enumerate(synthetic_hints):
            raw_type = str(hint.get("type", hint.get("class", "car"))).lower().strip()
            vtype = raw_type if raw_type in PCU_WEIGHTS else "car"
            raw_bbox = hint.get("bbox", [0, 0, 0, 0])
            x1 = max(0, min(frame_w - 1, int(raw_bbox[0])))
            y1 = max(0, min(frame_h - 1, int(raw_bbox[1])))
            x2 = max(x1 + 2, min(frame_w, int(raw_bbox[2])))
            y2 = max(y1 + 2, min(frame_h, int(raw_bbox[3])))
            is_emerg = bool(hint.get("is_emergency", False) or vtype == "ambulance")
            normalized.append(
                {
                    "id": str(hint.get("id", f"hint-{idx}")),
                    "type": vtype,
                    "bbox": [x1, y1, x2, y2],
                    "confidence": round(float(hint.get("confidence", 0.92)), 3),
                    "is_emergency": is_emerg,
                    "pcu": PCU_WEIGHTS[vtype],
                }
            )
        return normalized

    @staticmethod
    def _merge_detections(
        coreml_dets: list[dict[str, Any]],
        hint_dets: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Merge synthetic Indian traffic hints with non-overlapping CoreML detections."""
        if not hint_dets:
            return coreml_dets
        merged = list(hint_dets)
        for cdet in coreml_dets:
            overlaps = any(_compute_iou(cdet["bbox"], hdet["bbox"]) >= 0.25 for hdet in hint_dets)
            if not overlaps:
                merged.append(cdet)
        return merged

    def _apply_privacy_mask_and_overlay(
        self,
        arm: str,
        frame_bgr: np.ndarray,
        detections: list[dict[str, Any]],
        pcu_score: float,
        inference_ms: float,
    ) -> np.ndarray:
        """Blur license plate bands & driver/rider faces (DPDP compliant) and draw detections."""
        annotated = frame_bgr.copy()
        h, w = annotated.shape[:2]

        # Detect whether frame has a solid dark synthetic CCTV header strip (y=0..34)
        has_top_header = (
            h > 40
            and w > 400
            and float(np.std(frame_bgr[0:30, 320:540])) < 8.0
            and float(np.mean(frame_bgr[0:30, 320:540])) < 35.0
        )
        badge_y1 = 39 if has_top_header else 8
        badge_y2 = badge_y1 + 22
        placed_labels: list[tuple[int, int, int, int]] = []

        # Pass 1: Apply all DPDP Gaussian blurs first so boxes & labels stay crisp and unblurred
        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            bw = max(8, x2 - x1)
            bh = max(12, y2 - y1)

            # 1. Front license plate band (lower 22% strip)
            _blur_roi(
                annotated,
                x1 + int(bw * 0.12),
                y2 - max(4, int(bh * 0.24)),
                x2 - int(bw * 0.12),
                y2,
                ksize=19,
            )
            # 2. Rear license plate band (upper 18% strip)
            _blur_roi(
                annotated,
                x1 + int(bw * 0.14),
                y1,
                x2 - int(bw * 0.14),
                y1 + max(4, int(bh * 0.18)),
                ksize=19,
            )
            # 3. Driver / rider / pedestrian face zone (upper-center cabin/helmet band)
            _blur_roi(
                annotated,
                x1 + int(bw * 0.18),
                y1 + int(bh * 0.16),
                x2 - int(bw * 0.18),
                y1 + max(int(bh * 0.16) + 4, int(bh * 0.48)),
                ksize=21,
            )

        # Pass 2: Draw bounding boxes and collision-free class labels
        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            vtype = det["type"]
            color = TYPE_COLORS_BGR.get(vtype, (235, 220, 70))
            thickness = 2 if det["is_emergency"] else 1
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, thickness)

            label = f"{TYPE_SHORT_TAG.get(vtype, vtype.upper())} {det['confidence']:.2f}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.35, 1)
            min_ly = (badge_y2 + th + 6) if x1 < 292 else (th + 6)
            ly = max(min_ly, y1)
            lx1 = x1
            lx2 = min(w - 2, x1 + tw + 6)
            ly1 = ly - th - 5
            ly2 = ly
            overlaps_label = any(
                not (lx2 < px1 or lx1 > px2 or ly2 < py1 or ly1 > py2)
                for (px1, py1, px2, py2) in placed_labels
            )
            if not overlaps_label:
                placed_labels.append((lx1, ly1, lx2, ly2))
                cv2.rectangle(annotated, (lx1, ly1), (lx2, ly2), (12, 16, 26), -1)
                cv2.putText(
                    annotated,
                    label,
                    (lx1 + 3, ly - 3),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.35,
                    color,
                    1,
                    cv2.LINE_AA,
                )

        # DPDP Privacy Badge
        cv2.rectangle(annotated, (8, badge_y1), (288, badge_y2), (10, 28, 26), -1)
        cv2.rectangle(annotated, (8, badge_y1), (288, badge_y2), (85, 220, 145), 1)
        cv2.putText(
            annotated,
            "PRIVACY MASKED (DPDP COMPLIANT)",
            (15, badge_y1 + 15),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.41,
            (120, 245, 175),
            1,
            cv2.LINE_AA,
        )

        # Bottom arm / PCU / ANE latency strip
        cv2.rectangle(annotated, (0, h - 24), (w, h), (10, 14, 22), -1)
        cv2.putText(
            annotated,
            f"{arm} | VEH:{len(detections)} | PCU:{pcu_score:.1f} | ANE:{inference_ms:.1f}ms",
            (10, h - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            (130, 235, 255),
            1,
            cv2.LINE_AA,
        )
        return annotated

    def detect_and_mask(
        self,
        arm: str,
        frame_bgr: np.ndarray,
        synthetic_hints: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Run M4 ANE CoreML detection, compute PCU counts, mask PII, and encode JPEG data URL."""
        if frame_bgr is None or not isinstance(frame_bgr, np.ndarray) or frame_bgr.size == 0:
            raise ValueError(f"Invalid empty frame passed for arm {arm}")

        h, w = frame_bgr.shape[:2]
        coreml_dets, inference_ms = self._predict_raw(frame_bgr)
        coreml_dets = self._deduplicate_cross_class(coreml_dets)

        if synthetic_hints is not None and len(synthetic_hints) > 0:
            hint_dets = self._normalize_synthetic_hints(synthetic_hints, frame_w=w, frame_h=h)
            detections = self._merge_detections(coreml_dets, hint_dets)
        else:
            detections = self._refine_indian_classes(frame_bgr, coreml_dets)

        max_emergency_proximity = self._enrich_spatial_fields(detections, frame_w=w, frame_h=h)

        counts_by_type = _empty_counts()
        pcu_score = 0.0
        emergency_detected = False

        for det in detections:
            vtype = det["type"]
            if vtype in counts_by_type:
                counts_by_type[vtype] += 1
            pcu_score += PCU_WEIGHTS.get(vtype, 1.0)
            if det["is_emergency"] or vtype == "ambulance":
                emergency_detected = True

        pcu_score = round(pcu_score, 2)
        masked_frame = self._apply_privacy_mask_and_overlay(
            arm=arm,
            frame_bgr=frame_bgr,
            detections=detections,
            pcu_score=pcu_score,
            inference_ms=inference_ms,
        )
        ok, encoded = cv2.imencode(".jpg", masked_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        if not ok:
            raise RuntimeError(f"Failed to encode masked JPEG for arm {arm}")
        b64_str = base64.b64encode(encoded.tobytes()).decode("ascii")

        return {
            "arm": arm,
            "vehicle_count": len(detections),
            "pcu_score": pcu_score,
            "counts_by_type": counts_by_type,
            "emergency_detected": emergency_detected,
            "max_emergency_proximity": max_emergency_proximity,
            "detections": detections,
            "masked_jpeg_b64": f"data:image/jpeg;base64,{b64_str}",
            "inference_ms": round(inference_ms, 2),
            "compute_unit": self.active_compute_unit,
        }
