"""Real-ESRGAN 系列 ONNX 超分（CPU，分块推理）。

倍率不写死：初始化时用一张 8x8 的探针图跑一次，从输出尺寸反推模型原生倍率，
所以 2x / 4x / 8x 的模型都能直接用；非原生倍率由结果 Lanczos 下采样得到。
"""
import os
import numpy as np
from PIL import Image
import onnxruntime as ort

from . import Cancelled

try:
    LANCZOS = Image.Resampling.LANCZOS
except AttributeError:  # Pillow < 9.1
    LANCZOS = Image.LANCZOS

TILE = 448
PAD = 32
DEFAULT_NATIVE = 4
MAX_NATIVE_SCALE = 16


class SuperRes:
    def __init__(self, model_path, threads=None, log=None):
        self.log = log or (lambda s: None)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or min(os.cpu_count() or 4, 20)
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(
            model_path, sess_options=so, providers=["CPUExecutionProvider"]
        )
        self.inputs = self.sess.get_inputs()
        self.iname = self.inputs[0].name
        self.out_u8 = self.sess.get_outputs()[0].type == "tensor(uint8)"
        self.native = self._probe_scale()
        self.log(f"  模型原生倍率 {self.native}x")

    def _feeds(self, x):
        """组装输入；个别导出（如 Real-CUGAN）除图像外还要一个 alpha 标量。"""
        feeds = {self.iname: x}
        for spec in self.inputs[1:]:
            name = spec.name.lower()
            if "alpha" in name:
                feeds[spec.name] = np.array(1.0, dtype=np.float32)
            elif spec.type == "tensor(float)":
                shape = [1 if d in (None, "batch") else d for d in spec.shape] if spec.shape else []
                feeds[spec.name] = np.zeros(shape or (), dtype=np.float32)
            else:
                feeds[spec.name] = np.zeros(spec.shape or (), dtype=np.int64)
        return feeds

    def _run(self, x):
        """跑一次并统一成 0~1 的 float32 数组（H, W, 3）。"""
        y = self.sess.run(None, self._feeds(x))[0][0].transpose(1, 2, 0)
        y = y.astype(np.float32)
        if self.out_u8:
            return y / 255.0
        if y.max() > 1.5:
            return y / 255.0
        return y

    def _probe_scale(self):
        """用不同尺寸的零图试跑，按输出/输入边长比推断原生倍率。"""
        for size in (64, 32, 8):
            try:
                out = self._run(np.zeros((1, 3, size, size), np.float32))
                scale = int(round(out.shape[0] / float(size)))
                if 1 <= scale <= MAX_NATIVE_SCALE:
                    return scale
            except Exception:
                continue
        return DEFAULT_NATIVE

    def _block(self, arr, H, W, y0, y1, x0, x1):
        py0, py1 = max(0, y0 - PAD), min(H, y1 + PAD)
        px0, px1 = max(0, x0 - PAD), min(W, x1 + PAD)
        patch = arr[py0:py1, px0:px1]
        ph = pw = TILE + 2 * PAD
        pad_t = PAD - (y0 - py0)
        pad_b = ph - patch.shape[0] - pad_t
        pad_l = PAD - (x0 - px0)
        pad_r = pw - patch.shape[1] - pad_l
        patch = np.pad(patch, ((pad_t, pad_b), (pad_l, pad_r), (0, 0)), mode="reflect")
        x = patch.transpose(2, 0, 1)[None].astype(np.float32)
        y = np.clip(self._run(x) * 255.0 + 0.5, 0, 255).astype(np.uint8)
        n = self.native
        h = (y1 - y0) * n
        w = (x1 - x0) * n
        s = PAD * n
        return y[s:s + h, s:s + w]

    def _run_native(self, img, progress, should_stop):
        arr = np.asarray(img, dtype=np.float32) / 255.0
        H, W, _ = arr.shape
        n = self.native
        out = np.zeros((H * n, W * n, 3), dtype=np.uint8)
        ys = list(range(0, H, TILE))
        xs = list(range(0, W, TILE))
        total = len(ys) * len(xs)
        i = 0
        for y0 in ys:
            y1 = min(H, y0 + TILE)
            for x0 in xs:
                if should_stop and should_stop():
                    raise Cancelled()
                x1 = min(W, x0 + TILE)
                out[y0 * n:y1 * n, x0 * n:x1 * n] = self._block(
                    arr, H, W, y0, y1, x0, x1
                )
                i += 1
                progress(i / total, f"超分推理 {i}/{total} 块")
        return Image.fromarray(out, "RGB")

    def run(self, img, scale=4, progress=None, should_stop=None):
        """Run one or more model passes, then resize to the requested multiplier."""
        progress = progress or (lambda p, m: None)
        should_stop = should_stop or (lambda: False)
        img = img.convert("RGB")
        scale = float(scale)
        if scale <= 0:
            raise ValueError("超分倍率必须大于 0")
        if scale > self.native and self.native <= 1:
            raise ValueError("当前模型原生倍率不高于 1x，无法级联放大")

        # Cascade for outputs above the model's native scale. If the last pass
        # would overshoot (for example 4x -> 8x), resize its input to the exact
        # pre-pass dimensions so the model produces the requested size directly.
        passes = 1
        model_scale = float(self.native)
        while model_scale + 1e-6 < scale:
            passes += 1
            model_scale *= self.native

        result = img
        for pass_index in range(passes):
            if should_stop():
                raise Cancelled()
            if pass_index == passes - 1 and passes > 1:
                desired_input = (
                    max(1, int(round(img.width * scale / self.native))),
                    max(1, int(round(img.height * scale / self.native))),
                )
                if result.size != desired_input:
                    result = result.resize(desired_input, LANCZOS)

            def stage_progress(frac, message):
                progress(
                    (pass_index + frac) / passes,
                    f"级联 {pass_index + 1}/{passes} · {message}",
                )

            result = self._run_native(result, stage_progress, should_stop)

        target = (max(1, int(round(img.width * scale))),
                  max(1, int(round(img.height * scale))))
        if result.size != target:
            result = result.resize(target, LANCZOS)
        return result
