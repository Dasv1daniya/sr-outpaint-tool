"""基于 LaMa（manga 动态尺寸 ONNX）的背景外扩。

流程：
1. 低分辨率画布 + 两侧边缘条作为上下文，LaMa 补全；
2. 放大回全分辨率，做全局通道统计 + 逐行渐变对齐；
3. 跨接缝景深过渡（模糊量随离接缝距离增大）；
4. 匹配原图颗粒噪声。

只补短边方向：目标比例比原图宽则补左右，比原图高则补上下。
"""
import os
import numpy as np
from PIL import Image, ImageFilter
import onnxruntime as ort

from . import Cancelled

Image.MAX_IMAGE_PIXELS = None


def vblur(a, sigma):
    """仅垂直方向高斯模糊, a: (H,W,3)"""
    if sigma <= 0.5:
        return a
    r = int(sigma * 3)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(a, ((r, r), (0, 0), (0, 0)), mode="edge")
    out = np.zeros_like(a)
    for i, kv in enumerate(k):
        out += pad[i:i + a.shape[0]] * kv
    return out


def gblur_pil(im, s):
    return np.asarray(im.filter(ImageFilter.GaussianBlur(s)), dtype=np.float32)


def col_blur(arr, sigmas, levels):
    """按列插值不同 sigma 的模糊结果"""
    im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    lv = np.stack([gblur_pil(im, s) for s in levels], axis=0)
    sigs = np.array(levels, dtype=np.float32)
    out = np.zeros_like(lv[0])
    for i, s in enumerate(sigmas):
        hi = int(np.searchsorted(sigs, s, side="right") - 1)
        hi = min(max(hi, 0), len(sigs) - 2)
        r = 0.0 if sigs[hi + 1] == sigs[hi] else float((s - sigs[hi]) / (sigs[hi + 1] - sigs[hi]))
        out[:, i] = lv[hi][:, i] * (1 - r) + lv[hi + 1][:, i] * r
    return out


def grain_sigma(arr):
    r = arr - gblur_pil(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), 1.2)
    s = np.std(r)
    return float(np.std(r[np.abs(r) < 3 * s])) if s > 0 else 1.5


class Outpainter:
    def __init__(self, model_path, threads=None, log=None):
        self.model_path = model_path
        self.threads = threads
        self.log = log or (lambda s: None)
        self.sess = None

    # ---------- LaMa ----------
    def _ensure(self):
        if self.sess is not None:
            return
        so = ort.SessionOptions()
        so.intra_op_num_threads = self.threads or min(os.cpu_count() or 4, 20)
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(
            self.model_path, sess_options=so, providers=["CPUExecutionProvider"]
        )

    def _run_lama(self, img_pil, mask_np):
        self._ensure()
        w, h = img_pil.size
        ph = (8 - h % 8) % 8
        pw = (8 - w % 8) % 8
        x = np.asarray(img_pil, dtype=np.float32) / 255.0
        if ph or pw:
            x = np.pad(x, ((0, ph), (0, pw), (0, 0)), mode="edge")
            mask_np = np.pad(mask_np, ((0, ph), (0, pw)), mode="edge")
        x = x.transpose(2, 0, 1)[None]
        m = (mask_np > 127).astype(np.float32)[None, None]
        y = self.sess.run(None, {"image": x, "mask": m})[0][0].transpose(1, 2, 0)
        return Image.fromarray(np.clip(y * 255, 0, 255).astype(np.uint8)[:h, :w], "RGB")

    # ---------- 主入口 ----------
    def extend(self, img, ratio, low_w=1700, progress=None, should_stop=None):
        """ratio = 目标宽/高。返回扩展后的 PIL.Image（RGB）"""
        progress = progress or (lambda p, m: None)
        img = img.convert("RGB")
        W, H = img.size
        cur = W / H
        if abs(ratio - cur) / cur < 1e-4:
            return img.copy()
        if ratio > cur:
            return self._extend_h(img, ratio, low_w, progress, should_stop)
        # 需要补上下：转置后复用水平扩展逻辑
        t = img.transpose(Image.Transpose.TRANSPOSE)
        out = self._extend_h(t, 1.0 / ratio, low_w, progress, should_stop)
        return out.transpose(Image.Transpose.TRANSPOSE)

    def _extend_h(self, img, ratio, low_w, progress, should_stop):
        W, H = img.size
        TW = int(round(H * ratio))
        padL = (TW - W) // 2
        padR = TW - W - padL
        if padL <= 0 and padR <= 0:
            return img.copy()
        progress(0.02, f"画布 {W}x{H} -> {TW}x{H}（左 +{padL} / 右 +{padR}）")

        # ---- 1. 低分辨率 LaMa 外扩 ----
        sc = min(1.0, low_w / float(TW))
        sm = img.resize((max(8, int(round(W * sc))), max(8, int(round(H * sc)))), Image.LANCZOS)
        TWs = int(round(sm.height * ratio))
        pL = max(1, (TWs - sm.width) // 2)
        pR = max(1, TWs - sm.width - pL)
        canvas_low = Image.new("RGB", (TWs, sm.height))
        canvas_low.paste(
            sm.crop((0, 0, 1, sm.height)).resize((pL + 2, sm.height), Image.NEAREST), (0, 0)
        )
        canvas_low.paste(
            sm.crop((sm.width - 1, 0, sm.width, sm.height)).resize((pR + 2, sm.height), Image.NEAREST),
            (pL + sm.width - 2, 0),
        )
        canvas_low.paste(sm, (pL, 0))
        mask = np.zeros((sm.height, TWs), dtype=np.uint8)
        mask[:, :pL] = 255
        mask[:, pL + sm.width:] = 255
        if should_stop and should_stop():
            raise Cancelled()
        progress(0.12, "LaMa 填补中…")
        fill_low = self._run_lama(canvas_low, mask)
        progress(0.55, "放大并对齐色调…")

        # ---- 2. 全分辨率拼接 ----
        arr = np.asarray(img, dtype=np.float32)
        canvas = np.zeros((H, TW, 3), dtype=np.float32)
        canvas[:, padL:padL + W] = arr
        fl = np.asarray(fill_low.resize((TW, H), Image.LANCZOS), dtype=np.float32)
        canvas[:, :padL] = fl[:, :padL]
        canvas[:, padL + W:] = fl[:, padL + W:]

        # ---- 3. 颜色对齐：全局通道统计 + 逐行渐变 ----
        for side in ("L", "R"):
            if side == "L":
                x0, x1 = 0, padL
                ref_strip = arr[:, :160]
                ref = arr[:, 0:1]
            else:
                x0, x1 = padL + W, TW
                ref_strip = arr[:, W - 160:]
                ref = arr[:, W - 1:W]
            f = canvas[:, x0:x1]
            fm = f.reshape(-1, 3).mean(axis=0)
            fs = f.reshape(-1, 3).std(axis=0) + 1e-6
            rm = ref_strip.reshape(-1, 3).mean(axis=0)
            rs = ref_strip.reshape(-1, 3).std(axis=0) + 1e-6
            f = (f - fm) / fs * rs * 0.92 + rm
            cur_col = (
                f[:, -24:].mean(axis=1, keepdims=True)
                if side == "L"
                else f[:, :24].mean(axis=1, keepdims=True)
            )
            f = f + vblur(ref - cur_col, 90)
            canvas[:, x0:x1] = f
        if should_stop and should_stop():
            raise Cancelled()
        progress(0.68, "跨接缝景深过渡…")

        # ---- 4. 景深过渡 ----
        for side in ("L", "R"):
            seam = padL if side == "L" else padL + W
            pad = padL if side == "L" else padR
            inner = 260
            bmax = max(20.0, pad / 55.0)
            if side == "L":
                x0, x1 = 0, min(TW, seam + inner)
            else:
                x0, x1 = max(0, seam - inner), TW
            strip = canvas[:, x0:x1]
            w = strip.shape[1]
            loc = np.arange(w) + x0
            sig = np.empty(w, dtype=np.float32)
            for i, x in enumerate(loc):
                if side == "L":
                    if x < seam:
                        sig[i] = 6.0 + (bmax - 6.0) * ((seam - x) / max(1, pad)) ** 1.5
                    else:
                        sig[i] = 6.0 * ((x1 - x) / max(1, x1 - seam)) ** 1.3
                else:
                    if x >= seam:
                        sig[i] = 6.0 + (bmax - 6.0) * ((x - seam) / max(1, pad)) ** 1.5
                    else:
                        sig[i] = 6.0 * ((x - x0) / max(1, seam - x0)) ** 1.3
            levels = sorted(set([0.0, 1.5, 3.0, 4.5, 6.0, bmax * 0.4, bmax * 0.7, bmax]))
            canvas[:, x0:x1] = col_blur(strip, sig, levels)
        if should_stop and should_stop():
            raise Cancelled()
        progress(0.92, "匹配颗粒噪声…")

        # ---- 5. 颗粒匹配 ----
        rng = np.random.default_rng()
        g = grain_sigma(arr) * 0.75
        ext = np.zeros((H, TW, 1), dtype=np.float32)
        ext[:, :padL] = 1.0
        ext[:, padL + W:] = 1.0
        canvas += rng.normal(0, 1, canvas.shape).astype(np.float32) * g * ext

        progress(1.0, "完成")
        return Image.fromarray(np.clip(canvas + 0.5, 0, 255).astype(np.uint8), "RGB")
