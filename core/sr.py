"""Real-ESRGAN 系列 ONNX 超分（CPU，分块推理）。

倍率不写死：初始化时用一张 8x8 的探针图跑一次，从输出尺寸反推模型原生倍率，
所以 2x / 4x / 8x 的模型都能直接用；非原生倍率由结果 Lanczos 下采样得到。
"""
import os
import numpy as np
from PIL import Image
import onnxruntime as ort

from . import Cancelled

TILE = 448
PAD = 32
DEFAULT_NATIVE = 4


class SuperRes:
    def __init__(self, model_path, threads=None, log=None):
        self.log = log or (lambda s: None)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or min(os.cpu_count() or 4, 20)
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(
            model_path, sess_options=so, providers=["CPUExecutionProvider"]
        )
        self.iname = self.sess.get_inputs()[0].name
        self.native = self._probe_scale()
        self.log(f"  模型原生倍率 {self.native}x")

    def _probe_scale(self):
        """跑一张 8x8 的零图，根据输出尺寸推断原生倍率。"""
        try:
            out = self.sess.run(None, {self.iname: np.zeros((1, 3, 8, 8), np.float32)})[0]
            scale = int(round(out.shape[2] / 8.0))
            if 1 <= scale <= 16:
                return scale
        except Exception:
            pass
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
        y = self.sess.run(None, {self.iname: x})[0][0].transpose(1, 2, 0)
        y = np.clip(y * 255.0 + 0.5, 0, 255).astype(np.uint8)
        n = self.native
        h = (y1 - y0) * n
        w = (x1 - x0) * n
        s = PAD * n
        return y[s:s + h, s:s + w]

    def run(self, img, scale=4, progress=None, should_stop=None):
        progress = progress or (lambda p, m: None)
        img = img.convert("RGB")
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
        res = Image.fromarray(out, "RGB")
        if scale != n:
            tw = int(round(W * scale))
            th = int(round(H * scale))
            res = res.resize((tw, th), Image.LANCZOS)
        return res
