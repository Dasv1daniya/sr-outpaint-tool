# -*- coding: utf-8 -*-
"""壁纸超分 / 扩图工具  桌面界面（tkinter）

超分：Real-ESRGAN anime 6B 4x 分块推理，2x/3x 由 4x 下采样。
扩图：LaMa 低分辨率补齐 + 颜色统计对齐 + 景深过渡 + 颗粒匹配。
"""
import os
import sys
import queue
import threading
import traceback
import time

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE, "运行日志.txt")

# pythonw 启动时没有控制台，stdout/stderr 为 None
if sys.stdout is None:
    sys.stdout = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
if sys.stderr is None:
    sys.stderr = sys.stdout

sys.path.insert(0, BASE)

try:
    import ctypes

    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageTk
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_FILES = None
    TkinterDnD = None

from core import Cancelled
from core.sr import MAX_NATIVE_SCALE, SuperRes
from core.outpaint import Outpainter
from tools.fetch_models import (
    DownloadCancelled, MANIFEST, download_model, human, sha256_file,
)

MODEL_DIR = os.path.join(BASE, "models")
MODEL_LAMA = os.path.join(MODEL_DIR, "lama-manga-dynamic.onnx")
THREADS = min(os.cpu_count() or 4, 20)

# Start with a warning before workloads likely to use a large amount of memory.
# These are soft limits: the user can confirm and continue after seeing the estimate.
PREFLIGHT_MAX_INPUT_PIXELS = 50_000_000
PREFLIGHT_MAX_OUTPUT_PIXELS = 40_000_000
PREFLIGHT_MAX_ESTIMATED_MEMORY = 1536 * 1024 * 1024
OUTPAINT_ESTIMATED_BYTES_PER_OUTPUT_PIXEL = 192

# 文件名 -> (显示名, 原生倍率)；不认识的模型也能用，只是名字取文件名、倍率按 4x 猜
MODEL_HINTS = {
    "RealESRGAN_x4plus_anime_6B.onnx": ("anime 6B · 二次元", 4),
    "realesrgan_x4plus_anime_6B.onnx": ("anime 6B · 二次元", 4),
    "RealESRGAN_x4plus.onnx": ("x4plus · 照片写实", 4),
    "realesrgan_x4plus.onnx": ("x4plus · 照片写实", 4),
    "real-esrgan-x4plus.onnx": ("x4plus · 照片写实", 4),
    "4xNomosWebPhoto_RealPLKSR.onnx": ("照片写实 · Nomos", 4),
    "4x-NMKD-Siax_200k.onnx": ("细节纹理 · Siax", 4),
    "4x-UltraSharp.onnx": ("UltraSharp · 非商用", 4),
    "realesr-general-x4v3.onnx": ("general x4v3 · 轻量", 4),
    "realcugan-up2x-denoise3x.onnx": ("CUGAN 2x · 番剧", 2),
    "realcugan-up4x-denoise3x.onnx": ("CUGAN 4x · 番剧", 4),
    "realcugan-up2x-conservative.onnx": ("CUGAN 2x 保守 · 番剧", 2),
    "realcugan-up4x-conservative.onnx": ("CUGAN 4x 保守 · 番剧", 4),
    "4x_NMKD-Siax_200k.onnx": ("NMKD Siax · 均衡", 4),
    "RealCUGAN_x4.onnx": ("CUGAN x4 · 番剧", 4),
}

# 下拉框里排在最前面的模型（没出现的按文件名排在后面）
MODEL_ORDER = [
    "RealESRGAN_x4plus_anime_6B.onnx",
    "RealESRGAN_x4plus.onnx",
    "4xNomosWebPhoto_RealPLKSR.onnx",
    "4x-NMKD-Siax_200k.onnx",
    "4x-UltraSharp.onnx",
    "realesr-general-x4v3.onnx",
    "realcugan-up4x-denoise3x.onnx",
    "realcugan-up2x-denoise3x.onnx",
]


def list_sr_models():
    """扫描 models/*.onnx（跳过扩图模型），返回 [(显示名, 路径, 原生倍率)]。"""
    found = []
    if os.path.isdir(MODEL_DIR):
        def _key(fn):
            try:
                return (MODEL_ORDER.index(fn), fn.lower())
            except ValueError:
                return (len(MODEL_ORDER), fn.lower())

        for fn in sorted(os.listdir(MODEL_DIR), key=_key):
            low = fn.lower()
            if not low.endswith(".onnx") or "lama" in low:
                continue
            label, native = MODEL_HINTS.get(fn, (os.path.splitext(fn)[0], 4))
            found.append((label, os.path.join(MODEL_DIR, fn), native))
    if not found:
        found.append(("（models 里没有超分模型）", "", 4))
    return found


def scale_options(native):
    """Native output, cascade multipliers, and common downsampling ratios."""
    opts = [(f"{native:g}x（原生）", native)]
    if native > 1:
        for s in (4, 8, 16):
            if native < s:
                opts.append((f"{s}x（级联推理）", s))
    for s in (8, 4, 3, 2.5, 2, 1.5, 1):
        if s < native:
            opts.append((f"{s:g}x（{native:g}x 下采样）", s))
    return opts
RATIOS = [
    ("16:10  (2560×1600)", 1.6, "16x10"),
    ("16:9   (2560×1440)", 16 / 9, "16x9"),
    ("3:2", 1.5, "3x2"),
    ("4:3", 4 / 3, "4x3"),
    ("1:1    方形", 1.0, "1x1"),
    ("21:9   超宽", 21 / 9, "21x9"),
    ("9:16   竖图", 9 / 16, "9x16"),
    ("3:4    竖图", 3 / 4, "3x4"),
    ("自定义", None, None),
]
QUALITY = [("低（快）", 1100), ("标准", 1700), ("高（慢）", 2200)]

IMAGE_TYPES = [("图片文件", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"), ("所有文件", "*.*")]

# ---------------- 视觉常量 ----------------
FONT_FAMILY = "Microsoft YaHei UI"
FONT_LOG = "Consolas"

INK = "#142F42"          # 主文字
INK_SOFT = "#516A7A"     # 次要文字
INK_ACCENT = "#006F68"   # 强调（蓝）
DANGER = "#AC3F48"     # 停止操作
LINE = "#D8E3F1"         # 描边
CARD = "#FFFFFF"         # 卡片底色
MARGIN = 12              # 卡片与窗口边缘的渐变留白
RADIUS = 16              # 卡片圆角
HEADER_H = 88            # 顶部渐变头高度

GRAD_BACKDROP = ("#D6E5EC", "#E8F1F4", "#D2EAE4")   # 背景：雾蓝 → 淡青
GRAD_ACTION = ("#006D70", "#087958")                # 主按钮：蓝 → 青
GRAD_BAR = ("#087978", "#27AF91")                   # 进度条：蓝 → 青

try:
    RESAMPLE = Image.Resampling.LANCZOS
except AttributeError:  # 老版本 Pillow
    RESAMPLE = Image.LANCZOS


# ---------------- 渐变绘制 ----------------
def gradient_image(size, stops, horizontal=False):
    """低分辨率算对角渐变再放大，兼顾速度与平滑。"""
    w, h = max(int(size[0]), 1), max(int(size[1]), 1)
    cols = [ImageColor.getrgb(c) for c in stops]
    n = len(cols) - 1
    gw = gh = 80
    img = Image.new("RGB", (gw, gh))
    px = img.load()
    for y in range(gh):
        ty = y / (gh - 1)
        for x in range(gw):
            tx = x / (gw - 1)
            t = tx if horizontal else (tx * 0.55 + ty * 0.45)
            t = min(max(t, 0.0), 1.0) * n
            i = min(int(t), n - 1)
            f = t - i
            a, b = cols[i], cols[i + 1]
            px[x, y] = (
                int(a[0] + (b[0] - a[0]) * f),
                int(a[1] + (b[1] - a[1]) * f),
                int(a[2] + (b[2] - a[2]) * f),
            )
    return img.resize((w, h), RESAMPLE)


def rounded_gradient(size, radius, c1, c2, horizontal=True, ss=3):
    """带圆角 + 抗锯齿的渐变块（RGBA）。"""
    w, h = max(int(size[0]), 1), max(int(size[1]), 1)
    W, H = w * ss, h * ss
    img = gradient_image((W, H), (c1, c2), horizontal=horizontal)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, W - 1, H - 1], radius=max(int(radius * ss), 1), fill=255
    )
    img = img.convert("RGBA")
    img.putalpha(mask)
    return img.resize((w, h), RESAMPLE)


def top_rounded_gradient(size, radius, stops):
    """只有上方两角是圆角的渐变带（用于窗口顶部）。"""
    w, h = max(int(size[0]), 1), max(int(size[1]), 1)
    img = gradient_image((w, h), stops, horizontal=True).convert("RGBA")
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    d.rectangle([0, radius, w - 1, h - 1], fill=255)
    img.putalpha(mask)
    return img


def lighten(color, amount=0.16):
    r, g, b = ImageColor.getrgb(color)
    return "#%02x%02x%02x" % (
        min(255, int(r + (255 - r) * amount)),
        min(255, int(g + (255 - g) * amount)),
        min(255, int(b + (255 - b) * amount)),
    )


class GradientButton(tk.Canvas):
    """真正的渐变主按钮（tk 原生按钮做不出渐变）。"""

    def __init__(self, master, text, command=None, colors=GRAD_ACTION,
                 height=40, radius=12, font=None, bg=CARD):
        super().__init__(master, width=150, height=height, highlightthickness=0,
                         bd=0, bg=bg)
        self._text = text
        self._cmd = command
        self._colors = colors
        self._radius = radius
        self._font = font or (FONT_FAMILY, 11, "bold")
        self._state = "normal"
        self._hover = False
        self._pressed = False
        self._photo = None
        self._img_id = None
        self._txt_id = None
        self.configure(cursor="hand2")
        self.bind("<Configure>", lambda e: self._render())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # --- 状态 ---
    def _on_enter(self, _=None):
        if self._state == "normal":
            self._hover = True
            self._render()

    def _on_leave(self, _=None):
        self._hover = False
        self._pressed = False
        self._render()

    def _on_press(self, _=None):
        if self._state == "normal":
            self._pressed = True

    def _on_release(self, e=None):
        if self._state != "normal" or not self._pressed:
            return
        self._pressed = False
        inside = (0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()) if e else True
        if inside and self._cmd:
            self._cmd()

    def configure(self, cnf=None, **kw):
        state = kw.pop("state", None)
        text = kw.pop("text", None)
        dirty = False
        if state is not None and state != self._state:
            self._state = state
            self.configure(cursor="arrow" if state == "disabled" else "hand2")
            dirty = True
        if text is not None and text != self._text:
            self._text = text
            dirty = True
        if cnf or kw:
            super().configure(cnf, **kw)
        if dirty:
            self._render()

    config = configure

    # --- 绘制 ---
    def _render(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            return
        c1, c2 = self._colors
        if self._state == "disabled":
            c1, c2 = "#DCE6E9", "#E2EBEA"
        elif self._hover:
            c1, c2 = lighten(c1), lighten(c2)
        try:
            img = rounded_gradient((w, h), self._radius, c1, c2)
        except Exception:
            return
        self._photo = ImageTk.PhotoImage(img)
        fg = "#FFFFFF" if self._state == "normal" else "#8E9BAF"
        if self._img_id is None:
            self._img_id = self.create_image(0, 0, anchor="nw", image=self._photo)
            self._txt_id = self.create_text(
                w // 2, h // 2, text=self._text, fill=fg, font=self._font
            )
        else:
            self.itemconfigure(self._img_id, image=self._photo)
            self.itemconfigure(self._txt_id, fill=fg, text=self._text)
            self.coords(self._txt_id, w // 2, h // 2)


class GradientProgress(tk.Canvas):
    """圆角渐变进度条。"""

    def __init__(self, master, height=10, bg=CARD):
        super().__init__(master, width=150, height=height, highlightthickness=0,
                         bd=0, bg=bg)
        self._frac = 0.0
        self._photo = None
        self.bind("<Configure>", lambda e: self._draw_track())

    def set(self, frac):
        try:
            self._frac = max(0.0, min(1.0, float(frac)))
        except (TypeError, ValueError):
            self._frac = 0.0
        self._draw_fill()

    def _geom(self):
        w, h = self.winfo_width(), self.winfo_height()
        return w, h

    def _draw_track(self):
        self.delete("all")
        w, h = self._geom()
        if w <= 2:
            return
        r = h / 2.0
        track = "#DFE9F8"
        self.create_oval(0, 0, h, h, fill=track, outline="", tags="track")
        self.create_oval(w - h, 0, w, h, fill=track, outline="", tags="track")
        self.create_rectangle(r, 0, w - r, h, fill=track, outline="", tags="track")
        self._draw_fill()

    def _draw_fill(self):
        self.delete("fill")
        w, h = self._geom()
        if w <= 2 or self._frac <= 0:
            return
        fw = max(int(w * self._frac), int(h))
        fw = min(fw, w)
        try:
            img = rounded_gradient((fw, h), h // 2, *GRAD_BAR)
        except Exception:
            return
        self._photo = ImageTk.PhotoImage(img)
        self.create_image(0, 0, anchor="nw", image=self._photo, tags="fill")


class CardHeader(tk.Canvas):
    """绘制分层山景和随窗口缩放的标题。"""

    def __init__(self, master, title, subtitle):
        self.title = title
        self.subtitle = subtitle
        self.size = max(HEADER_H, tkfont.Font(family=FONT_FAMILY, size=17,
                                             weight="bold").metrics("linespace") * 3)
        super().__init__(master, height=self.size, highlightthickness=0, bd=0, bg=CARD)
        self.bind("<Configure>", self._render)

    def _render(self, event):
        w, h = event.width, event.height
        self.delete("all")
        sky = top_rounded_gradient((w, h), RADIUS, ("#102A43", "#155963", "#348F89"))
        draw = ImageDraw.Draw(sky)
        cx, cy, r = int(.84*w), int(.39*h), int(.19*h)
        draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#FFE3AE")
        for color, ridge in (
            ("#62B8AE", [(.54,1), (.70,.36), (.78,.72), (.89,.35), (.93,.48), (1,.22)]),
            ("#277B7B", [(.49,1), (.62,.59), (.68,.76), (.77,.29), (.86,.79), (1,.41)]),
            ("#154858", [(.53,1), (.72,.68), (.79,.87), (.92,.47), (1,.71)]),
        ):
            draw.polygon([(int(x*w), int(y*h)) for x, y in ridge] + [(w,h)], fill=color)
        self.photo = ImageTk.PhotoImage(sky)
        self.create_image(0, 0, anchor="nw", image=self.photo)
        self.create_text(24, h*.38, text=self.title, anchor="w", fill=CARD,
                         font=(FONT_FAMILY, 17, "bold"))
        self.create_text(25, h*.73, text=self.subtitle, anchor="w", fill="#BCEAE4",
                         font=(FONT_FAMILY, 9))


class Backdrop(tk.Canvas):
    """整窗渐变背景 + 白色圆角卡片。"""

    def __init__(self, master):
        super().__init__(master, highlightthickness=0, bd=0, bg=CARD)
        self._photo = None
        self._item = self.create_image(0, 0, anchor="nw")
        self._pending = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        if self._pending:
            self.after_cancel(self._pending)
        self._pending = self.after(40, lambda: self._paint(event.width, event.height))

    def _paint(self, w, h):
        self._pending = None
        if w <= 2 * MARGIN + 8 or h <= 2 * MARGIN + 8:
            return
        try:
            bg = gradient_image((w, h), GRAD_BACKDROP).convert("RGBA")
            shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(shadow).rounded_rectangle(
                [MARGIN + 2, MARGIN + 5, w - MARGIN + 2, h - MARGIN + 5],
                radius=RADIUS, fill=(64, 92, 140, 70),
            )
            bg = Image.alpha_composite(bg, shadow.filter(ImageFilter.GaussianBlur(8)))
            ImageDraw.Draw(bg).rounded_rectangle(
                [MARGIN, MARGIN, w - MARGIN, h - MARGIN],
                radius=RADIUS, fill=(255, 255, 255, 255),
            )
            self._photo = ImageTk.PhotoImage(bg.convert("RGB"))
            self.itemconfigure(self._item, image=self._photo)
        except Exception:
            pass


class ToggleSwitch(tk.Canvas):
    """自绘小开关，替代 ttk.Checkbutton 的方框勾选。"""

    W, H = 46, 24

    def __init__(self, master, variable, command=None, bg=CARD):
        super().__init__(master, width=self.W, height=self.H, highlightthickness=0,
                         bd=0, bg=bg, cursor="hand2")
        self.var = variable
        self._cmd = command
        self._photo = None
        self.bind("<ButtonRelease-1>", self.toggle)
        variable.trace_add("write", lambda *a: self._render())
        self._render()

    def toggle(self, _=None):
        self.var.set(not bool(self.var.get()))
        if self._cmd:
            self._cmd()

    def _render(self):
        self.delete("all")
        w, h = self.W, self.H
        r = h / 2.0
        on = bool(self.var.get())
        try:
            if on:
                img = rounded_gradient((w, h), int(r), *GRAD_ACTION)
                self._photo = ImageTk.PhotoImage(img)
                self.create_image(0, 0, anchor="nw", image=self._photo)
            else:
                for x0, x1 in ((0, h), (w - h, w)):
                    self.create_oval(x0, 0, x1, h, fill="#DCE6F5", outline="")
                self.create_rectangle(r, 0, w - r, h, fill="#DCE6F5", outline="")
        except Exception:
            self.create_rectangle(0, 0, w, h, fill="#DCE6F5", outline="")
        pad = 3
        d = h - pad * 2
        cx = (w - r) if on else r
        self.create_oval(cx - d / 2.0, pad, cx + d / 2.0, pad + d,
                         fill="#FFFFFF", outline="")


class FileList(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Card.TFrame")
        self.paths = []
        self.lb = tk.Listbox(
            self, selectmode=tk.EXTENDED, activestyle="none", height=6, width=30,
            bd=0, relief="flat", highlightthickness=1,
            highlightbackground=LINE, highlightcolor="#269E93",
            bg="#F5FAFA", fg="#33415C", font=(FONT_FAMILY, 10),
            selectbackground="#BCEBE1", selectforeground="#1E2C42",
            selectborderwidth=0,
        )
        sb = ttk.Scrollbar(self, orient="vertical", command=self.lb.yview,
                     style="Slim.Vertical.TScrollbar")
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        if DND_FILES:
            self.drop_target_register(DND_FILES)
            self.lb.drop_target_register(DND_FILES)
            self.lb.dnd_bind("<<Drop>>", self._on_drop)

        btns = ttk.Frame(self, style="Card.TFrame")
        btns.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(btns, text="＋ 添加图片", command=self.add,
                   takefocus=0).pack(side="left")
        ttk.Button(btns, text="移除所选", command=self.remove,
                   takefocus=0).pack(side="left", padx=6)
        ttk.Button(btns, text="清空", command=self.clear,
                   takefocus=0).pack(side="left")
        self._count = tk.StringVar()
        ttk.Label(btns, textvariable=self._count, style="Soft.TLabel").pack(side="right")

        prompt = "拖入图片或点击选择" if DND_FILES else "点击选择图片"
        self.hint = tk.Label(
            self, text=prompt + "\nPNG · JPEG · WebP · BMP · TIFF", justify="center",
            bg="#F5FAFA", fg="#17675F", font=(FONT_FAMILY, 10), cursor="hand2",
        )
        self.hint.bind("<Button-1>", lambda event: self.add())
        self.lb.bind("<Button-1>", self._pick_when_empty, add="+")
        if DND_FILES:
            self.hint.drop_target_register(DND_FILES)
            self.hint.dnd_bind("<<Drop>>", self._on_drop)
        self._sync()

        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

    def _pick_when_empty(self, event):
        if not self.paths:
            self.add()
            return "break"

    def _sync(self):
        self._count.set(f"共 {len(self.paths)} 张")
        if self.paths:
            self.hint.place_forget()
        else:
            self.hint.place(in_=self.lb, relx=0.5, rely=0.5, anchor="center")

    def add(self):
        files = filedialog.askopenfilenames(title="选择图片", filetypes=IMAGE_TYPES)
        self._add_paths(files)

    def _on_drop(self, event):
        try:
            paths = self.tk.splitlist(event.data)
        except tk.TclError:
            paths = [event.data]
        self._add_paths(paths)

    def _add_paths(self, files):
        allowed = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
        for f in files:
            f = os.path.abspath(f)
            if (os.path.isfile(f) and os.path.splitext(f)[1].lower() in allowed
                    and f not in self.paths):
                self.paths.append(f)
                self.lb.insert(tk.END, os.path.basename(f))
        self._sync()

    def remove(self):
        for i in reversed(self.lb.curselection()):
            self.lb.delete(i)
            del self.paths[i]
        self._sync()

    def clear(self):
        self.lb.delete(0, tk.END)
        self.paths.clear()
        self._sync()

    def files(self):
        return list(self.paths)


class ModelLibrary:
    """Small model catalog with verified downloads and cancellable progress."""
    OPTIONAL_MODELS = (
        "4xNomosWebPhoto_RealPLKSR.onnx",
        "4x-NMKD-Siax_200k.onnx",
        "4x-UltraSharp.onnx",
    )

    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.window = tk.Toplevel(self.root)
        self.window.title("超分模型库")
        self.window.transient(self.root)
        self.window.configure(bg=CARD)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        self.events = queue.Queue()
        self.current_name = None
        self.cancel_event = None
        self.closing = False
        self.rows = {}

        shell = ttk.Frame(self.window, style="Card.TFrame", padding=18)
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="可选超分模型", font=(FONT_FAMILY, 15, "bold"),
                  foreground=INK_ACCENT).pack(anchor="w")
        ttk.Label(
            shell,
            text="下载完成后会自动校验并选中模型。",
            style="Soft.TLabel", wraplength=700, justify="left",
        ).pack(anchor="w", pady=(4, 12))

        cards = ttk.Frame(shell, style="Card.TFrame")
        cards.pack(fill="both", expand=True)
        for name in self.OPTIONAL_MODELS:
            meta = MANIFEST[name]
            card = ttk.LabelFrame(cards, text=f" {MODEL_HINTS[name][0]} ",
                                  style="Card.TLabelframe", padding=(12, 8, 12, 9))
            card.pack(fill="x", pady=(0, 8))
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=meta["desc"], wraplength=640, justify="left").grid(
                row=0, column=0, sticky="w")
            ttk.Label(card, text=f"许可：{meta.get('license', '请查看模型来源')}",
                      style="Soft.TLabel", wraplength=640, justify="left").grid(
                row=1, column=0, sticky="w", pady=(3, 6))
            bar = ttk.Progressbar(card, mode="determinate", maximum=100, length=180)
            bar.grid(row=2, column=0, sticky="ew", padx=(0, 12))
            info = ttk.Label(card, text="检查本地文件…", style="Soft.TLabel", width=24, anchor="e")
            info.grid(row=2, column=1, sticky="e", padx=(0, 8))
            button = ttk.Button(card, text="下载模型", command=lambda n=name: self.start(n))
            button.grid(row=0, column=1, columnspan=2, rowspan=2, sticky="e", padx=(12, 0))
            cancel = ttk.Button(card, text="取消", style="Ghost.TButton",
                                command=self.cancel, state="disabled")
            cancel.grid(row=0, column=1, columnspan=2, rowspan=2, sticky="e", padx=(12, 0))
            cancel.grid_remove()
            self.rows[name] = (bar, info, button, cancel)

        foot = ttk.Frame(shell, style="Card.TFrame")
        foot.pack(fill="x", pady=(4, 0))
        ttk.Label(foot, text="UltraSharp 使用 CC BY-NC-SA 4.0，仅限非商业用途。",
                  style="Soft.TLabel", wraplength=500).pack(side="left")
        ttk.Button(foot, text="关闭", command=self.close).pack(
            side="right")
        self.window.after(100, self._poll)
        self._scan_existing()
        self.window.update_idletasks()
        w, h = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        self.window.minsize(w, h)
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        self.window.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _scan_existing(self):
        for name, (bar, info, button, cancel) in self.rows.items():
            path = os.path.join(MODEL_DIR, name)
            expected = MANIFEST[name]["sha256"]
            if os.path.isfile(path):
                actual = sha256_file(path)
                if actual == expected:
                    size = os.path.getsize(path)
                    bar.configure(value=100)
                    info.configure(text=f"已下载 · {human(size)}")
                    button.configure(text="已安装", state="disabled")
                else:
                    info.configure(text="校验失败")
                    button.configure(text="重新下载", state="normal")
            else:
                info.configure(text="尚未下载")

    def start(self, name):
        if self.current_name:
            return
        self.current_name = name
        self.cancel_event = threading.Event()
        bar, info, button, cancel = self.rows[name]
        bar.configure(value=0, mode="determinate")
        info.configure(text="正在连接模型源…")
        button.configure(state="disabled")
        button.grid_remove()
        cancel.grid()
        cancel.configure(state="normal")
        for other, (_, _, other_button, _) in self.rows.items():
            if other != name:
                other_button.configure(state="disabled")

        def worker():
            try:
                path, size = download_model(
                    name,
                    progress=lambda got, total: self.events.put(
                        ("progress", name, got, total)
                    ),
                    should_stop=self.cancel_event.is_set,
                )
                self.events.put(("done", name, path, size, None))
            except DownloadCancelled as exc:
                self.events.put(("done", name, None, 0, str(exc)))
            except Exception as exc:
                self.events.put(("done", name, None, 0,
                                 f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def cancel(self):
        if self.cancel_event and self.current_name:
            self.cancel_event.set()
            _, info, _, cancel = self.rows[self.current_name]
            info.configure(text="正在取消…")
            cancel.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind, name, *payload = event
                bar, info, button, cancel = self.rows[name]
                if kind == "progress":
                    got, total = payload
                    if total:
                        bar.configure(mode="determinate", value=got * 100 / total)
                        info.configure(text=f"{got / total * 100:.0f}% · {human(got)}")
                    else:
                        bar.configure(mode="indeterminate")
                        if not getattr(bar, "_running_indeterminate", False):
                            bar.start(12)
                            bar._running_indeterminate = True
                        info.configure(text=f"已下载 {human(got)}")
                else:
                    path, size, error = payload
                    if bar.cget("mode") == "indeterminate":
                        bar.stop()
                        bar.configure(mode="determinate")
                        bar._running_indeterminate = False
                    self.current_name = None
                    self.cancel_event = None
                    cancel.grid_remove()
                    button.grid()
                    for other, (_, _, other_button, _) in self.rows.items():
                        if other != name and not other_button.cget("text") == "已安装":
                            other_button.configure(state="normal")
                    if error:
                        info.configure(text="已取消" if "取消" in error else "下载失败")
                        button.configure(state="normal")
                        if "取消" not in error:
                            messagebox.showerror("模型下载失败", error, parent=self.window)
                    else:
                        bar.configure(value=100)
                        info.configure(text=f"已校验 · {human(size)}")
                        button.configure(text="已安装", state="disabled")
                        self.app.q.put(("model_refresh", path))
                    if self.closing:
                        self._destroy()
                        return
        except queue.Empty:
            pass
        self.window.after(100, self._poll)

    def close(self):
        if self.current_name:
            self.closing = True
            self.cancel()
            return
        self._destroy()

    def _destroy(self):
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        self.app.model_library = None


class App:
    def __init__(self, root):
        self.root = root
        root.title("壁纸超分 · 扩图工具")
        root.configure(bg=CARD)

        base_font = tkfont.nametofont("TkDefaultFont")
        base_font.configure(family=FONT_FAMILY, size=10)
        tkfont.nametofont("TkTextFont").configure(family=FONT_FAMILY, size=10)

        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.model_library = None

        self._init_style()

        self.back = Backdrop(root)
        self.back.pack(fill="both", expand=True)
        self.card = ttk.Frame(self.back, style="Card.TFrame")
        self._win = self.back.create_window(
            MARGIN, MARGIN, anchor="nw", window=self.card
        )
        self.back.bind("<Configure>", self._on_back_resize, add="+")

        self._build_layout()
        self.root.after(60, self._fit_window)
        self.root.after(100, self._poll)

    # ---------------- 外观 ----------------
    def _init_style(self):
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            return

        def s(name, **kw):
            try:
                st.configure(name, **kw)
            except tk.TclError:
                pass

        def m(name, **kw):
            try:
                st.map(name, **kw)
            except tk.TclError:
                pass

        s(".", background=CARD, foreground=INK, font=(FONT_FAMILY, 10), borderwidth=0)
        s("Card.TFrame", background=CARD)
        s("TFrame", background=CARD)
        s("TLabel", background=CARD, foreground=INK)
        s("Soft.TLabel", background=CARD, foreground=INK_SOFT, font=(FONT_FAMILY, 9))
        s("Card.TLabelframe", background=CARD, bordercolor=LINE, borderwidth=1,
          relief="solid", lightcolor=CARD, darkcolor=CARD)
        s("Card.TLabelframe.Label", background=CARD, foreground=INK_ACCENT,
          font=(FONT_FAMILY, 10, "bold"))

        s("Horizontal.TProgressbar", background="#0B8277", troughcolor="#E5F4F1",
          lightcolor="#0B8277", darkcolor="#0B8277", borderwidth=0, thickness=7)
        s("TNotebook", background=CARD, borderwidth=0)
        s("TNotebook.Tab", background="#EDF3FC", foreground="#5B6E8C",
          padding=(22, 8), borderwidth=0, font=(FONT_FAMILY, 10, "bold"))
        m("TNotebook.Tab",
          background=[("selected", "#153E50"), ("active", "#E2ECFA")],
          foreground=[("selected", CARD), ("active", "#3F5A80")])

        s("TButton", background="#E5F4F1", foreground="#105F59", bordercolor="#C8E6DF",
          lightcolor="#E5F4F1", darkcolor="#E5F4F1", relief="flat",
          padding=(12, 6), font=(FONT_FAMILY, 10))
        m("TButton",
          background=[("disabled", "#F3F6FB"), ("pressed", "#BDE7DF"), ("active", "#D0EEE8")],
          foreground=[("disabled", "#AAB6C8")],
          bordercolor=[("active", "#87CBC0")])

        s("Ghost.TButton", background=CARD, foreground=DANGER, bordercolor="#F2D6E2",
          lightcolor=CARD, darkcolor=CARD, padding=(10, 6), font=(FONT_FAMILY, 10))
        m("Ghost.TButton",
          background=[("active", "#FDEDF4"), ("pressed", "#FBE2EE"), ("disabled", "#F7F9FC")],
          foreground=[("disabled", "#C2CAD8")])

        s("TCombobox", fieldbackground="#FBFCFF", background="#E5F4F1",
          bordercolor=LINE, lightcolor="#FBFCFF", darkcolor="#FBFCFF",
          arrowcolor="#5B7CA8", padding=(6, 4),
          selectbackground="#E5F4F1", selectforeground=INK)
        m("TCombobox",
          fieldbackground=[("readonly", "#FBFCFF"), ("disabled", "#F4F7FB")],
          bordercolor=[("focus", "#269E93")])

        s("TEntry", fieldbackground="#FBFCFF", bordercolor=LINE,
          lightcolor="#FBFCFF", darkcolor="#FBFCFF", padding=(6, 4))
        m("TEntry",
          fieldbackground=[("disabled", "#F4F7FB")],
          bordercolor=[("focus", "#269E93")])

        s("TCheckbutton", background=CARD, foreground=INK, font=(FONT_FAMILY, 10),
          padding=(2, 3))
        m("TCheckbutton", background=[("active", CARD)])
        for opt, val in (("indicatorbackground", "#E4EFFE"),
                         ("indicatorforeground", INK_ACCENT),
                         ("indicatorrelief", "flat"),
                         ("indicatormargin", 5)):
            try:
                st.configure("TCheckbutton", **{opt: val})
            except tk.TclError:
                pass
        # 细一号的滚动条：沿用 clam 默认布局（保证可见），只改配色与宽度
        s("Slim.Vertical.TScrollbar", background="#D3E0F2", troughcolor="#F7FAFF",
          bordercolor="#F7FAFF", lightcolor="#D3E0F2", darkcolor="#D3E0F2",
          arrowcolor="#8FA6C4", width=10, arrowsize=10, relief="flat")
        m("Slim.Vertical.TScrollbar",
          background=[("active", "#BBD2EC"), ("pressed", "#A7C4E6")])

        s("Vertical.TScrollbar", background="#DCE7F6", troughcolor=CARD,
          bordercolor=CARD, arrowcolor="#8FA6C4", width=12,
          lightcolor="#DCE7F6", darkcolor="#DCE7F6")
        m("Vertical.TScrollbar", background=[("active", "#C9DAF0")])

    def _on_back_resize(self, event):
        w, h = event.width, event.height
        self.back.itemconfigure(
            self._win, width=max(w - 2 * MARGIN, 120), height=max(h - 2 * MARGIN, 120)
        )

    def _fit_window(self):
        """按内容与屏幕（含 DPI 缩放）算出合适尺寸，保证一打开就完整可见。"""
        self.root.update_idletasks()
        try:
            scaling = float(self.root.tk.call("tk", "scaling")) / (96.0 / 72.0)
        except Exception:
            scaling = 1.0
        scaling = min(max(scaling, 0.8), 2.0)

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        need_w = self.card.winfo_reqwidth() + 2 * MARGIN + 10
        need_h = self.card.winfo_reqheight() + 2 * MARGIN + 10

        base_w = int(900 * scaling)
        base_h = int(620 * scaling)
        # 以内容需求为主，再兜底一个最小宽度，最后不超过屏幕
        w = min(max(need_w, base_w), sw - 80)
        h = min(max(need_h, base_h), sh - 110)
        w = max(w, 700)
        h = max(h, 520)

        x = max((sw - w) // 2, 0)
        y = max((sh - h) // 2 - 20, 0)
        geom = os.environ.get("TX_GEOM")
        self.root.geometry(geom or f"{w}x{h}+{x}+{y}")
        self.root.minsize(min(need_w, w, sw - 20), min(need_h, h, sh - 60))
        if os.environ.get("TX_SELFTEST"):
            print(f"selftest window={w}x{h} need={need_w}x{need_h} screen={sw}x{sh} scale={scaling:.2f}")

    # ---------------- 布局 ----------------
    def _build_layout(self):
        c = self.card
        c.columnconfigure(0, weight=1)
        c.rowconfigure(1, weight=5)
        c.rowconfigure(4, weight=1)

        # 顶部渐变头
        self.header = CardHeader(
            c, "壁纸超分 · 扩图工具", "本地处理    /    批量增强    /    最高 16×"
        )
        self.header.grid(row=0, column=0, sticky="ew")

        body = ttk.Frame(c, style="Card.TFrame", padding=(18, 14, 18, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self._build_tabs(body)

        self._build_output_bar(c)
        self._build_progress(c)
        self._build_log(c)

    def _build_output_bar(self, parent):
        f = ttk.LabelFrame(parent, text=" 输出位置 ", style="Card.TLabelframe",
                           padding=(10, 8, 10, 8))
        f.grid(row=2, column=0, sticky="ew", padx=18, pady=(10, 0))
        self.use_src = tk.BooleanVar(value=True)
        self.src_switch = ToggleSwitch(f, self.use_src, command=self._toggle_outdir)
        self.src_switch.grid(row=0, column=0, sticky="w")
        ttk.Label(f, text="保存到原图目录").grid(
            row=0, column=1, sticky="w", padx=(8, 0)
        )
        self.out_dir = tk.StringVar()
        self.dir_entry = ttk.Entry(f, textvariable=self.out_dir)
        self.dir_entry.grid(row=0, column=2, sticky="ew", padx=(14, 6))
        self.dir_btn = ttk.Button(f, text="浏览…", command=self._pick_dir)
        self.dir_btn.grid(row=0, column=3, sticky="e")
        f.columnconfigure(2, weight=1)
        self._toggle_outdir()

    def _build_progress(self, parent):
        box = ttk.Frame(parent, style="Card.TFrame")
        box.grid(row=3, column=0, sticky="ew", padx=18, pady=(12, 0))
        box.columnconfigure(1, weight=1)
        self.prog = tk.DoubleVar(value=0)
        self.progbar = GradientProgress(box, height=7)
        self.progbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.percent = tk.StringVar(value="0%")

        def update_progress(*args):
            value = self.prog.get()
            self.progbar.set(value / 100)
            self.percent.set(f"{int(value)}%")

        self.prog.trace_add("write", update_progress)
        ttk.Label(box, textvariable=self.percent, foreground=INK_ACCENT,
                  font=(FONT_FAMILY, 10, "bold")).grid(row=0, column=2, padx=(12, 0))
        self.status = tk.StringVar(value="就绪")
        ttk.Label(box, textvariable=self.status, style="Soft.TLabel").grid(
            row=1, column=0, sticky="w", pady=(6, 0)
        )
        ttk.Label(
            box, text=f"CPU 线程 {THREADS}", style="Soft.TLabel"
        ).grid(row=1, column=1, columnspan=2, sticky="e", pady=(6, 0))

    def _build_log(self, parent):
        f = ttk.LabelFrame(parent, text=" 处理记录 ", style="Card.TLabelframe",
                           padding=(10, 8, 10, 10))
        f.grid(row=4, column=0, sticky="nsew", padx=18, pady=(10, 14))
        f.columnconfigure(0, weight=1)
        f.rowconfigure(0, weight=1)
        self.log = tk.Text(
            f, height=3, width=48, wrap="none", state="disabled", bd=0, relief="flat",
            bg="#F5FAFA", fg="#3B4A63", font=(FONT_LOG, 9),
            insertbackground=INK, padx=8, pady=6,
            highlightthickness=1, highlightbackground=LINE, highlightcolor="#269E93",
        )
        sb = ttk.Scrollbar(f, orient="vertical", command=self.log.yview,
                           style="Slim.Vertical.TScrollbar")
        self.log.configure(yscrollcommand=sb.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

    def _build_tabs(self, parent):
        nb = ttk.Notebook(parent)
        nb.grid(row=0, column=0, sticky="nsew")

        # ---- 超分 ----
        sr = ttk.Frame(nb, style="Card.TFrame", padding=(0, 12, 0, 0))
        nb.add(sr, text="  图片超分  ")
        sr.rowconfigure(0, weight=1)
        sr.columnconfigure(0, weight=1)
        left = ttk.LabelFrame(sr, text=" 待处理图片 ", style="Card.TLabelframe",
                              padding=(10, 10, 10, 10))
        left.grid(row=0, column=0, sticky="nsew")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.sr_list = FileList(left)
        self.sr_list.grid(row=0, column=0, sticky="nsew")

        right = self._param_card(sr)
        right.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        right.columnconfigure(1, weight=1)
        right.columnconfigure(0, minsize=tkfont.nametofont("TkDefaultFont").measure("放大倍数  "))
        right.rowconfigure(2, weight=1)

        self.models = list_sr_models()
        self.model_var = tk.StringVar(value=self.models[0][0])
        ttk.Label(right, text="模型").grid(row=0, column=0, sticky="w", pady=(2, 4))
        self.model_cb = ttk.Combobox(
            right, textvariable=self.model_var, values=[m[0] for m in self.models],
            state="readonly", width=18,
        )
        self.model_cb.grid(row=0, column=1, sticky="ew", pady=(2, 4))
        self.model_cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_scales())

        ttk.Label(right, text="放大倍数").grid(row=1, column=0, sticky="w", pady=(2, 4))
        self.scale_opts = []
        self.scale_var = tk.StringVar(value="")
        self.scale_cb = ttk.Combobox(
            right, textvariable=self.scale_var, state="readonly", width=14,
        )
        self.scale_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(2, 4))

        ttk.Button(
            right, text="模型库", command=self._open_model_library,
        ).grid(row=0, column=2, sticky="e", padx=(8, 0), pady=(2, 4))

        ttk.Label(
            right,
            text="多轮推理耗时较长，建议先用原生倍率预览。",
            style="Soft.TLabel", justify="left",
        ).grid(row=2, column=0, columnspan=3, sticky="nw", pady=(6, 8))
        self.sr_start, self.sr_stop = self._action_row(
            right, 3, "开始超分", lambda: self._start("sr")
        )
        self._tip(right, 5)
        self._refresh_scales()

        # ---- 扩图 ----
        op = ttk.Frame(nb, style="Card.TFrame", padding=(0, 12, 0, 0))
        nb.add(op, text="  智能扩图  ")
        op.rowconfigure(0, weight=1)
        op.columnconfigure(0, weight=1)
        left2 = ttk.LabelFrame(op, text=" 待处理图片 ", style="Card.TLabelframe",
                               padding=(10, 10, 10, 10))
        left2.grid(row=0, column=0, sticky="nsew")
        left2.rowconfigure(0, weight=1)
        left2.columnconfigure(0, weight=1)
        self.op_list = FileList(left2)
        self.op_list.grid(row=0, column=0, sticky="nsew")

        right2 = self._param_card(op)
        right2.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        right2.columnconfigure(1, weight=1)
        right2.columnconfigure(0, minsize=tkfont.nametofont("TkDefaultFont").measure("填补精度  "))
        right2.rowconfigure(3, weight=1)
        ttk.Label(right2, text="比例").grid(row=0, column=0, sticky="w", pady=(2, 4))
        self.ratio_var = tk.StringVar(value=RATIOS[0][0])
        cb = ttk.Combobox(
            right2, textvariable=self.ratio_var, values=[r[0] for r in RATIOS],
            state="readonly", width=18,
        )
        cb.grid(row=0, column=1, sticky="ew", pady=(2, 4))
        cb.bind("<<ComboboxSelected>>", lambda e: self._toggle_custom())

        self.custom_frame = ttk.Frame(right2, style="Card.TFrame")
        self.custom_frame.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 6))
        ttk.Label(self.custom_frame, text="宽", style="Soft.TLabel").pack(side="left")
        self.cw = tk.StringVar(value="2560")
        self.cw_entry = ttk.Entry(self.custom_frame, textvariable=self.cw, width=7)
        self.cw_entry.pack(side="left", padx=(4, 10))
        ttk.Label(self.custom_frame, text="高", style="Soft.TLabel").pack(side="left")
        self.ch = tk.StringVar(value="1600")
        self.ch_entry = ttk.Entry(self.custom_frame, textvariable=self.ch, width=7)
        self.ch_entry.pack(side="left", padx=(4, 0))

        ttk.Label(right2, text="填补精度").grid(row=2, column=0, sticky="w", pady=4)
        self.quality_var = tk.StringVar(value=QUALITY[1][0])
        ttk.Combobox(
            right2, textvariable=self.quality_var, values=[q[0] for q in QUALITY],
            state="readonly", width=14,
        ).grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(
            right2,
            text="按目标比例自动补齐左右或上下边缘。",
            style="Soft.TLabel", justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="nw", pady=(4, 8))
        self.op_start, self.op_stop = self._action_row(
            right2, 4, "开始扩图", lambda: self._start("op")
        )
        self._tip(right2, 6)

        self._toggle_custom()
        self.root.update_idletasks()
        panel_width = max(right.winfo_reqwidth(), right2.winfo_reqwidth())
        for page in (sr, op):
            page.columnconfigure(1, minsize=panel_width + 14)

    def _tip(self, parent, row):
        ttk.Label(
            parent,
            text="图片仅在本机处理，不会上传。",
            style="Soft.TLabel", justify="left",
        ).grid(row=row, column=0, columnspan=2, sticky="sw", pady=(10, 0))

    def _param_card(self, parent):
        return ttk.LabelFrame(parent, text=" 处理设置 ", style="Card.TLabelframe",
                              padding=(12, 10, 12, 12))

    def _action_row(self, parent, row, text, command):
        box = ttk.Frame(parent, style="Card.TFrame")
        box.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(10, 2))
        box.columnconfigure(0, weight=1)
        start = GradientButton(box, text, command=command, height=40)
        start.grid(row=0, column=0, sticky="ew")
        stop = ttk.Button(box, text="停止", style="Ghost.TButton", width=6,
                          command=self._stop, state="disabled")
        stop.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        return start, stop

    # ---------------- 辅助 ----------------
    def _toggle_outdir(self):
        on = self.use_src.get()
        state = "disabled" if on else "normal"
        self.dir_entry.configure(state=state)
        self.dir_btn.configure(state=state)

    def _toggle_custom(self):
        custom = self.ratio_var.get() == "自定义"
        state = "normal" if custom else "disabled"
        self.cw_entry.configure(state=state)
        self.ch_entry.configure(state=state)

    def _pick_dir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.out_dir.set(d)

    def _open_model_library(self):
        if self.model_library and self.model_library.window.winfo_exists():
            self.model_library.window.lift()
            return
        self.model_library = ModelLibrary(self)

    def _append_log(self, msg):
        self.log.configure(state="normal")
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)
        self.log.configure(state="disabled")

    def _log(self, msg):
        self.q.put(("log", msg))

    def _prog(self, frac, msg=None):
        self.q.put(("prog", (frac, msg)))

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "prog":
                    frac, msg = payload
                    self.prog.set(max(0, min(1, frac)) * 100)
                    if msg:
                        self.status.set(msg)
                    self.root.update_idletasks()
                elif kind == "done":
                    self._finish(payload)
                elif kind == "model_refresh":
                    self._refresh_models(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.sr_start.configure(state=state)
        self.op_start.configure(state=state)
        self.sr_stop.configure(state="normal" if busy else "disabled")
        self.op_stop.configure(state="normal" if busy else "disabled")

    def _stop(self):
        if self.busy:
            self.stop_event.set()
            self.status.set("正在停止，等待当前步骤结束…")

    def _finish(self, err):
        self._set_busy(False)
        if err is None:
            self.status.set("完成")
            self.prog.set(100)
        elif err == "cancelled":
            self.status.set("已停止")
            self._append_log("—— 已用户停止 ——")
        else:
            self.status.set("出错，详见日志")
            self._append_log(err)
            messagebox.showerror("出错", "处理失败：\n\n" + err.strip().splitlines()[-1]
                                 + "\n\n完整信息见日志窗口或 运行日志.txt")

    # ---------------- 任务 ----------------
    def _current_model(self):
        """返回 (模型路径, 原生倍率)。"""
        label = self.model_var.get()
        for name, path, native in self.models:
            if name == label:
                return path, native
        return "", 4

    def _refresh_scales(self):
        """模型变了就重建倍率下拉。"""
        _, native = self._current_model()
        self.scale_opts = scale_options(native)
        labels = [s[0] for s in self.scale_opts]
        self.scale_cb.configure(values=labels)
        if self.scale_var.get() not in labels:
            self.scale_var.set(labels[0])

    def _refresh_models(self, preferred_path=None):
        old_label = self.model_var.get()
        old_path = preferred_path or self._current_model()[1]
        self.models = list_sr_models()
        self.model_cb.configure(values=[model[0] for model in self.models])
        selected = next((model for model in self.models if model[1] == old_path), None)
        if selected is None:
            selected = next((model for model in self.models if model[0] == old_label), self.models[0])
        self.model_var.set(selected[0])
        self._refresh_scales()

    @staticmethod
    def _format_bytes(size):
        if size >= 1024 ** 3:
            return f"{size / (1024 ** 3):.1f} GiB"
        return f"{size / (1024 ** 2):.0f} MiB"

    def _preflight(self, files, kind):
        """Inspect image headers and ask before unusually large workloads."""
        risky = []
        sr_estimate_note = ""
        if kind == "sr":
            model_path, native = self._current_model()
            if os.path.basename(model_path) not in MODEL_HINTS:
                # User-provided ONNX models are probed at run time. Estimate against
                # the largest scale accepted by SuperRes so the preflight errs high.
                native = MAX_NATIVE_SCALE
                sr_estimate_note = (
                    f"\n该超分模型没有内置倍率信息；峰值内存按 {MAX_NATIVE_SCALE}x 保守估算。"
                )
            else:
                sr_estimate_note = "\n超分峰值内存按界面登记的模型倍率估算。"
            native = max(1, int(native))
            scale = max(1.0, float(self.scale))

        for path in files:
            try:
                # Read dimensions without decoding the full image into memory.
                with Image.open(path) as image:
                    width, height = image.size
            except Exception as exc:
                messagebox.showerror(
                    "图片预检失败",
                    f"无法读取图片尺寸：\n{os.path.basename(path)}\n\n{exc}",
                )
                return False

            input_pixels = width * height
            if kind == "sr":
                output_width = int(round(width * scale))
                output_height = int(round(height * scale))
                # Estimate the peak pass, including a prior full-resolution
                # intermediate and the final resize buffer where applicable.
                model_factor = float(native)
                passes = 1
                while model_factor + 1e-6 < scale:
                    model_factor *= native
                    passes += 1
                previous_factor = model_factor / native if passes > 1 else 1.0
                work_per_input_pixel = (
                    15 * previous_factor * previous_factor
                    + 3 * model_factor * model_factor
                    + (3 * scale * scale if abs(scale - model_factor) > 1e-6 else 0)
                )
                estimated_memory = input_pixels * work_per_input_pixel + 64 * 1024 ** 2
            else:
                cur_ratio = width / height
                no_extension = abs(self.ratio - cur_ratio) / cur_ratio < 1e-4
                if no_extension:
                    output_width, output_height = width, height
                elif self.ratio > cur_ratio:
                    output_width = int(round(height * self.ratio))
                    output_height = height
                else:
                    output_width = width
                    output_height = int(round(width / self.ratio))
                if no_extension:
                    estimated_memory = input_pixels * 6 + 64 * 1024 ** 2
                else:
                    estimated_memory = (
                        input_pixels * 15
                        + output_width * output_height * OUTPAINT_ESTIMATED_BYTES_PER_OUTPUT_PIXEL
                        + 64 * 1024 ** 2
                    )

            output_pixels = output_width * output_height
            reasons = []
            if input_pixels > PREFLIGHT_MAX_INPUT_PIXELS:
                reasons.append("输入像素超过 50 MP")
            if output_pixels > PREFLIGHT_MAX_OUTPUT_PIXELS:
                reasons.append("输出像素超过 40 MP")
            if estimated_memory > PREFLIGHT_MAX_ESTIMATED_MEMORY:
                reasons.append("预计工作内存超过 1.5 GiB")
            if reasons:
                risky.append(
                    f"{os.path.basename(path)}："
                    f"输入 {width}×{height} ({input_pixels / 1_000_000:.1f} MP)，"
                    f"输出约 {output_width}×{output_height} ({output_pixels / 1_000_000:.1f} MP)，"
                    f"预计工作内存 {self._format_bytes(estimated_memory)}；"
                    f"{', '.join(reasons)}"
                )

        if not risky:
            return True

        shown = risky[:8]
        message = (
            "这些图片可能占用较多内存，处理期间也可能变慢。\n"
            f"内存数值是估算值；任务会逐张处理。{sr_estimate_note}\n\n"
            + "\n".join(shown)
        )
        if len(risky) > len(shown):
            message += f"\n……另有 {len(risky) - len(shown)} 张图片超过预检阈值。"
        message += "\n\n仍要继续吗？"
        return messagebox.askyesno("大图处理预检", message)

    def _start(self, kind):
        if self.busy:
            return
        files = self.sr_list.files() if kind == "sr" else self.op_list.files()
        if not files:
            messagebox.showinfo("提示", "请先添加图片。")
            return
        use_src = self.use_src.get()
        out_dir = self.out_dir.get().strip()
        if not use_src and not out_dir:
            messagebox.showinfo("提示", "请选择输出目录。")
            return
        # 工作线程不能访问 tkinter 变量，先在主线程取值
        self._use_src = use_src
        self._out_dir_value = out_dir
        try:
            if kind == "sr":
                self.scale = dict(self.scale_opts)[self.scale_var.get()]
                self.sr_model_path = self._current_model()[0]
            else:
                self.ratio, self.ratio_tag = self._parse_ratio()
                self.low_w = dict(QUALITY)[self.quality_var.get()]
        except Exception as e:
            messagebox.showinfo("提示", str(e))
            return

        if not self._preflight(files, kind):
            return

        self.busy = True
        self._set_busy(True)
        self.stop_event.clear()
        self.prog.set(0)
        self.status.set("开始…")
        self._append_log("")
        self._append_log("=" * 58)
        self._append_log(time.strftime("%Y-%m-%d %H:%M:%S") + ("  超分任务" if kind == "sr" else "  扩图任务"))
        target = self._run_sr if kind == "sr" else self._run_op
        threading.Thread(target=self._worker, args=(target, files), daemon=True).start()

    def _worker(self, fn, files):
        try:
            fn(files)
            self.q.put(("done", None))
        except Cancelled:
            self.q.put(("done", "cancelled"))
        except Exception:
            self.q.put(("done", traceback.format_exc()))

    def _parse_ratio(self):
        label = self.ratio_var.get()
        for name, r, tag in RATIOS:
            if name == label and r is not None:
                return r, tag
        w = int(self.cw.get().strip())
        h = int(self.ch.get().strip())
        if w <= 0 or h <= 0:
            raise ValueError("自定义宽高必须是正整数。")
        return w / h, f"{w}x{h}"

    def _out_dir_for(self, path):
        if getattr(self, "_use_src", True):
            return os.path.dirname(os.path.abspath(path))
        d = self._out_dir_value
        os.makedirs(d, exist_ok=True)
        return d

    @staticmethod
    def _unique(d, name):
        p = os.path.join(d, name)
        if not os.path.exists(p):
            return p
        base, ext = os.path.splitext(name)
        i = 1
        while os.path.exists(os.path.join(d, f"{base}_{i}{ext}")):
            i += 1
        return os.path.join(d, f"{base}_{i}{ext}")

    def _run_sr(self, files):
        model = None
        total = len(files)
        for idx, path in enumerate(files, 1):
            if self.stop_event.is_set():
                raise Cancelled()
            name = os.path.basename(path)
            self._log(f"[{idx}/{total}] {name}")
            t0 = time.time()
            img = Image.open(path)
            img.load()
            self._log(f"  尺寸 {img.size[0]}x{img.size[1]}")
            if model is None:
                self._log(f"  加载超分模型 {os.path.basename(self.sr_model_path) or '（未选择）'}…")
                model = SuperRes(self.sr_model_path, THREADS, self._log)
            out = model.run(
                img,
                self.scale,
                progress=lambda p, m: self._prog((idx - 1 + p) / total, m),
                should_stop=self.stop_event.is_set,
            )
            d = self._out_dir_for(path)
            base = os.path.splitext(name)[0]
            outp = self._unique(d, f"{base}_AI超分{self.scale}x.png")
            out.save(outp, compress_level=6)
            self._log(
                f"  -> {os.path.basename(outp)}  {out.size[0]}x{out.size[1]}  "
                f"{os.path.getsize(outp) / 1048576:.1f} MB  {time.time() - t0:.0f}s"
            )
            self._prog(idx / total, f"已完成 {idx}/{total}")

    def _run_op(self, files):
        model = None
        total = len(files)
        for idx, path in enumerate(files, 1):
            if self.stop_event.is_set():
                raise Cancelled()
            name = os.path.basename(path)
            self._log(f"[{idx}/{total}] {name}")
            t0 = time.time()
            img = Image.open(path)
            img.load()
            self._log(f"  尺寸 {img.size[0]}x{img.size[1]}  目标比例 {self.ratio_tag}")
            if model is None:
                self._log("  加载扩图模型…")
                model = Outpainter(MODEL_LAMA, THREADS, self._log)
            out = model.extend(
                img,
                self.ratio,
                low_w=self.low_w,
                progress=lambda p, m: self._prog((idx - 1 + p) / total, m),
                should_stop=self.stop_event.is_set,
            )
            d = self._out_dir_for(path)
            base = os.path.splitext(name)[0]
            outp = self._unique(d, f"{base}_{self.ratio_tag}扩展.png")
            out.save(outp, compress_level=6)
            self._log(
                f"  -> {os.path.basename(outp)}  {out.size[0]}x{out.size[1]}  "
                f"{os.path.getsize(outp) / 1048576:.1f} MB  {time.time() - t0:.0f}s"
            )
            self._prog(idx / total, f"已完成 {idx}/{total}")


def main():
    root = TkinterDnD.Tk() if TkinterDnD else tk.Tk()
    App(root)
    if os.environ.get("TX_SELFTEST"):
        hold = int(float(os.environ.get("TX_HOLD", "1.2")) * 1000)
        root.after(hold, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(err)
        except Exception:
            pass
        try:
            messagebox.showerror("启动失败", err[-800:])
        except Exception:
            pass
        raise
