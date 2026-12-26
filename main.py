# -*- coding: utf-8 -*-
"""壁纸超分 / 扩图工具  桌面界面（tkinter）

超分：ONNX 模型分块推理，按目标倍率级联放大或下采样。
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
from PIL import Image

from ui_theme import (
    FONT, PAPER, INK, MUTED, LINE, WELL, SEA, MINT, FOCUS,
    configure_theme, landscape, px,
)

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


class FileList(ttk.Frame):
    def __init__(self, master, illustration):
        super().__init__(master, style="Panel.TFrame", padding=px(20))
        self.paths = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, px(16)))
        ttk.Label(head, text="待处理图片", style="Head.TLabel").pack(side="left")
        self.count = ttk.Label(head, style="Soft.TLabel")
        self.count.pack(side="left", padx=px(8))
        ttk.Button(head, text="＋ 添加图片", command=self.add,
                   style="Tint.TButton").pack(side="right")
        self.lb = tk.Listbox(
            self, selectmode=tk.EXTENDED, activestyle="none", height=5, width=26,
            bd=0, relief="flat", highlightthickness=1, exportselection=False,
            highlightbackground=LINE, highlightcolor=FOCUS, bg=WELL, fg=INK,
            font=(FONT, 10), selectbackground=MINT, selectforeground=SEA,
            selectborderwidth=0,
        )
        self.scroll = ttk.Scrollbar(self, command=self.lb.yview)
        self.lb.configure(yscrollcommand=self.scroll.set)
        self.lb.grid(row=1, column=0, sticky="nsew")
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.tools = ttk.Frame(self)
        self.tools.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(px(12), 0))
        ttk.Button(self.tools, text="移除所选", command=self.remove).pack(side="left")
        ttk.Button(self.tools, text="清空列表", command=self.clear).pack(side="right")
        self.lb.bind("<Delete>", lambda _: self.remove())

        self.art = illustration
        self.hint = tk.Canvas(self, width=px(272), height=px(208), bd=0,
                              highlightthickness=0, cursor="hand2", takefocus=True, bg=PAPER)
        self.hint.grid(row=1, column=0, columnspan=2, sticky="nsew")
        self.hint.bind("<Configure>", self._paint)
        for event in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            self.hint.bind(event, self._paint)
        for event in ("<ButtonRelease-1>", "<Return>", "<space>"):
            self.hint.bind(event, lambda _: self.add())
        if DND_FILES:
            for target in (self.lb, self.hint):
                target.drop_target_register(DND_FILES)
                target.dnd_bind("<<Drop>>", self._on_drop)
        self._sync()

    def _paint(self, event):
        c = self.hint
        w, h = c.winfo_width(), c.winfo_height()
        if min(w, h) < 4:
            return
        hot = c.focus_get() == c or (0 <= c.winfo_pointerx() - c.winfo_rootx() < w and
                                      0 <= c.winfo_pointery() - c.winfo_rooty() < h)
        c.delete("all")
        r = px(12)
        corners = [2+r, 2, w-2-r, 2, w-2, 2, w-2, 2+r, w-2, h-2-r, w-2, h-2,
                   w-2-r, h-2, 2+r, h-2, 2, h-2, 2, h-2-r, 2, 2+r, 2, 2]
        c.create_polygon(corners, smooth=True, fill=MINT if hot else "#F3FAF8",
                         outline=FOCUS if hot else "#8DBDB6", width=px(1), dash=(6, 5))
        y = h // 2
        if h > px(196):
            c.create_image(w//2, y-px(32), image=self.art)
            y += px(60)
        prompt = "拖入图片，或点击选择" if DND_FILES else "点击选择图片"
        c.create_text(w//2, y-px(8), text=prompt, fill=SEA if hot else INK,
                      font=(FONT, 12, "bold"))
        c.create_text(w//2, y+px(20), text="PNG · JPEG · WebP · BMP · TIFF",
                      font=(FONT, 9), fill=MUTED)

    def _sync(self):
        self.count.configure(text=f"{len(self.paths)} 张")
        if self.paths:
            self.hint.grid_remove()
            self.lb.grid()
            self.scroll.grid()
            self.tools.grid()
        else:
            self.lb.grid_remove()
            self.scroll.grid_remove()
            self.tools.grid_remove()
            self.hint.grid()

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
        self.window.configure(bg=PAPER)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        self.events = queue.Queue()
        self.current_name = None
        self.cancel_event = None
        self.closing = False
        self.rows = {}

        shell = ttk.Frame(self.window, padding=px(20))
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="超分模型库", style="Title.TLabel").pack(anchor="w")
        ttk.Label(shell, text="选择适合原图的风格。下载后会自动校验并选中模型。",
                  style="Soft.TLabel").pack(anchor="w", pady=(px(4), px(16)))
        self.installed = set()
        for name in self.OPTIONAL_MODELS:
            meta = MANIFEST[name]
            tk.Frame(shell, height=1, bg=LINE).pack(fill="x")
            card = ttk.Frame(shell, padding=(0, px(12)))
            card.pack(fill="x")
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=MODEL_HINTS[name][0], font=(FONT, 11, "bold")).grid(
                row=0, column=0, sticky="w")
            ttk.Label(card, text=meta["desc"], style="Soft.TLabel").grid(
                row=1, column=0, sticky="w", pady=px(4))
            ttk.Label(card, text=meta["license"], style="Soft.TLabel").grid(
                row=2, column=0, sticky="w")
            bar = ttk.Progressbar(card, mode="determinate", maximum=100)
            bar.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
            bar.grid_remove()
            info = ttk.Label(card, text="正在检查", style="Soft.TLabel", anchor="e", width=20)
            info.grid(row=2, column=1, sticky="e", padx=(px(12), 0))
            button = ttk.Button(card, text="下载模型", style="Tint.TButton",
                                command=lambda n=name: self.start(n))
            cancel = ttk.Button(card, text="取消", style="Ghost.TButton", command=self.cancel)
            for control in (button, cancel):
                control.grid(row=0, column=1, rowspan=2, sticky="e")
            cancel.grid_remove()
            self.rows[name] = (bar, info, button, cancel)

        tk.Frame(shell, height=1, bg=LINE).pack(fill="x")
        ttk.Button(shell, text="关闭", command=self.close).pack(anchor="e", pady=(px(12), 0))
        self.window.bind("<Escape>", lambda _: self.close())
        self.window.after(100, self._poll)
        self._scan_existing()
        self.window.update_idletasks()
        w, h = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        self.window.minsize(w, h)
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        self.window.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _scan_existing(self):
        for name, (_, info, button, _) in self.rows.items():
            path = os.path.join(MODEL_DIR, name)
            expected = MANIFEST[name]["sha256"]
            if os.path.isfile(path):
                actual = sha256_file(path)
                if actual == expected:
                    self._installed(name, os.path.getsize(path))
                else:
                    info.configure(text="校验失败")
                    button.configure(text="重新下载", state="normal")
            else:
                info.configure(text="尚未下载")

    def _installed(self, name, size):
        self.installed.add(name)
        bar, info, button, _ = self.rows[name]
        bar.grid_remove()
        info.configure(text=f"已安装 · {human(size)}", style="Good.TLabel")
        button.configure(text="使用模型", state="normal", style="Tint.TButton")

    def start(self, name):
        if self.current_name:
            return
        if name in self.installed:
            self.app._refresh_models(os.path.join(MODEL_DIR, name))
            self.close()
            return
        self.current_name = name
        self.cancel_event = threading.Event()
        bar, info, button, cancel = self.rows[name]
        bar.grid()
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
                    if str(bar.cget("mode")) == "indeterminate":
                        bar.stop()
                        bar.configure(mode="determinate")
                        bar._running_indeterminate = False
                    self.current_name = None
                    self.cancel_event = None
                    cancel.grid_remove()
                    button.grid()
                    for other, (_, _, other_button, _) in self.rows.items():
                        if other != name:
                            other_button.configure(state="normal")
                    if error:
                        bar.grid_remove()
                        info.configure(text="已取消" if "取消" in error else "下载失败")
                        button.configure(state="normal")
                        if "取消" not in error:
                            messagebox.showerror("模型下载失败", error, parent=self.window)
                    else:
                        self._installed(name, size)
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

        base_font = tkfont.nametofont("TkDefaultFont")
        base_font.configure(family=FONT, size=10)
        tkfont.nametofont("TkTextFont").configure(family=FONT, size=10)

        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.model_library = None

        configure_theme(root)
        self.card = ttk.Frame(root, style="Desk.TFrame")
        self.card.pack(fill="both", expand=True)
        self._build_layout()
        self.root.after(60, self._fit_window)
        self.root.after(100, self._poll)

    def _fit_window(self):
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        need_w, need_h = self._min_size
        w = min(max(need_w, px(960)), sw - 40)
        h = min(max(need_h, px(620)), sh - 96)
        x, y = max((sw - w) // 2, 0), max((sh - h) // 2 - 20, 0)
        self.root.geometry(os.getenv("TX_GEOM") or f"{w}x{h}+{x}+{y}")
        self.root.minsize(min(w, need_w), min(h, need_h))

    def _build_layout(self):
        c = self.card
        c.columnconfigure(0, weight=1)
        c.rowconfigure(1, weight=1)
        self.mode = tk.StringVar(value="sr")
        header = ttk.Frame(c, padding=(px(24), px(14)))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure((0, 2), weight=1, uniform="side")
        self.logo = landscape((px(36), px(36)), logo=True)
        ttk.Label(header, image=self.logo, text="  超分扩图工具", compound="left",
                  style="Title.TLabel").grid(row=0, column=0, sticky="w")
        modes = ttk.Frame(header, style="Inset.TFrame", padding=px(4))
        modes.grid(row=0, column=1)
        for key, label in (("sr", "图片超分"), ("op", "智能扩图")):
            ttk.Radiobutton(modes, text=label, value=key, variable=self.mode, width=10,
                            style="Mode.TRadiobutton", command=self._switch_mode).pack(side="left")
        ttk.Label(header, text=f"●  本地运行   ·   CPU {THREADS} 线程",
                  style="Good.TLabel").grid(row=0, column=2, sticky="e")

        self.pages = {}
        panels = []
        art = landscape((px(180), px(117)))
        for key in ("sr", "op"):
            page = ttk.Frame(c, style="Desk.TFrame")
            page.grid(row=1, column=0, sticky="nsew", padx=px(16), pady=(px(16), px(8)))
            page.rowconfigure(0, weight=1)
            page.columnconfigure(0, weight=1)
            files = FileList(page, art)
            files.grid(row=0, column=0, sticky="nsew", padx=(0, px(8)))
            settings = ttk.Frame(page, style="Panel.TFrame", padding=px(20))
            panels.append(settings)
            settings.grid(row=0, column=1, sticky="nsew")
            settings.columnconfigure(0, weight=1)
            settings.rowconfigure(6, weight=1)
            self.pages[key] = page
            if key == "sr":
                self.sr_list = files
                self._build_sr(settings)
            else:
                self.op_list = files
                self._build_op(settings)
        self._build_output_bar(c)
        self._build_progress(c)
        self._build_log(c)
        self.root.update_idletasks()
        width = max(px(336), *(panel.winfo_reqwidth() for panel in panels))
        for page in self.pages.values():
            page.columnconfigure(1, minsize=width)
        # Size for both modes once, then keep hidden controls out of the tab order.
        self.root.update_idletasks()
        self._min_size = c.winfo_reqwidth(), c.winfo_reqheight()
        self._toggle_custom()
        self._switch_mode()

    def _switch_mode(self):
        for key, page in self.pages.items():
            if key == self.mode.get():
                page.grid()
            else:
                page.grid_remove()

    def _build_sr(self, panel):
        top = ttk.Frame(panel)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="超分设置", style="Head.TLabel").pack(side="left")
        ttk.Button(top, text="模型库", command=self._open_model_library,
                   style="Tint.TButton").pack(side="right")
        self.models = list_sr_models()
        self.model_var = tk.StringVar(value=self.models[0][0])
        self.model_cb = self._field(panel, 1, "超分模型", self.model_var, self.models)
        self.model_cb.bind("<<ComboboxSelected>>", lambda _: self._refresh_scales())
        ttk.Label(panel, text="放大倍率").grid(row=3, column=0, sticky="w",
                                               pady=(px(16), px(4)))
        self.scale_var = tk.StringVar()
        self.scale_grid = ttk.Frame(panel)
        self.scale_grid.grid(row=4, column=0, sticky="ew")
        self.scale_hint = ttk.Label(panel, style="Soft.TLabel")
        self.scale_hint.grid(row=5, column=0, sticky="w", pady=(px(8), 0))
        self._refresh_scales()
        self.sr_start, self.sr_stop = self._action_row(panel, "开始超分", "sr")

    def _build_op(self, panel):
        ttk.Label(panel, text="扩图设置", style="Head.TLabel").grid(row=0, column=0, sticky="w")
        self.ratio_var = tk.StringVar(value=RATIOS[0][0])
        ratio = self._field(panel, 1, "画布比例", self.ratio_var, RATIOS)
        ratio.bind("<<ComboboxSelected>>", lambda _: self._toggle_custom())
        self.custom_frame = ttk.Frame(panel)
        self.custom_frame.grid(row=3, column=0, sticky="ew", pady=(px(8), 0))
        self.custom_frame.columnconfigure((1, 3), weight=1)
        self.cw, self.ch = tk.StringVar(value="2560"), tk.StringVar(value="1600")
        for col, label, var in ((0, "宽", self.cw), (2, "高", self.ch)):
            ttk.Label(self.custom_frame, text=label).grid(row=0, column=col, padx=px(8))
            ttk.Entry(self.custom_frame, textvariable=var, width=5).grid(
                row=0, column=col+1, sticky="ew")
        self.quality_var = tk.StringVar(value=QUALITY[1][0])
        self._field(panel, 4, "填补精度", self.quality_var, QUALITY)
        ttk.Label(panel, text="保留原图，按比例补齐两侧或上下边缘。",
                  style="Soft.TLabel").grid(row=6, column=0, sticky="nw", pady=px(8))
        self.op_start, self.op_stop = self._action_row(panel, "开始扩图", "op")

    @staticmethod
    def _field(panel, row, label, variable, options):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w",
                                          pady=(px(16), px(8)))
        combo = ttk.Combobox(panel, textvariable=variable, values=[opt[0] for opt in options],
                             state="readonly", width=18, font=(FONT, 10))
        combo.grid(row=row+1, column=0, sticky="ew")
        return combo

    def _action_row(self, panel, text, mode):
        row = ttk.Frame(panel)
        row.grid(row=7, column=0, sticky="ew", pady=(px(16), 0))
        row.columnconfigure(0, weight=1)
        start = ttk.Button(row, text=text, style="Action.TButton",
                           command=lambda: self._start(mode))
        start.grid(row=0, column=0, sticky="ew")
        stop = ttk.Button(row, text="停止", style="Ghost.TButton", command=self._stop)
        stop.grid(row=0, column=1, sticky="nsew", padx=(px(8), 0))
        stop.grid_remove()
        return start, stop

    def _build_output_bar(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=(px(20), px(12)))
        panel.grid(row=2, column=0, sticky="ew", padx=px(16))
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text="输出位置", font=(FONT, 10, "bold")).grid(row=0, column=0)
        self.use_src = tk.BooleanVar(value=True)
        self.out_dir = tk.StringVar()
        self.same_dir = ttk.Button(panel, text="与原图保存在同一文件夹", style="Link.TButton",
                                   command=self._edit_outdir)
        self.same_dir.grid(row=0, column=1, sticky="w", padx=px(4))
        self.dir_entry = ttk.Entry(panel, textvariable=self.out_dir)
        self.dir_entry.grid(row=0, column=1, sticky="ew", padx=px(16))
        self.reset_dir = ttk.Button(panel, text="恢复默认", command=self._reset_outdir,
                                    style="Link.TButton")
        self.reset_dir.grid(row=0, column=2, padx=(0, px(8)))
        ttk.Button(panel, text="选择文件夹…", command=self._pick_dir).grid(row=0, column=3)
        self._reset_outdir()

    def _reset_outdir(self):
        self.use_src.set(True)
        self.same_dir.grid()
        self.dir_entry.grid_remove()
        self.reset_dir.grid_remove()

    def _edit_outdir(self):
        self.use_src.set(False)
        self.same_dir.grid_remove()
        self.dir_entry.grid()
        self.dir_entry.focus_set()
        self.dir_entry.xview_moveto(1)
        self.reset_dir.grid()

    def _pick_dir(self):
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.out_dir.set(path)
            self._edit_outdir()

    def _toggle_custom(self):
        if self.ratio_var.get() == "自定义":
            self.custom_frame.grid()
        else:
            self.custom_frame.grid_remove()

    def _build_progress(self, parent):
        bar = ttk.Frame(parent, style="Desk.TFrame")
        bar.grid(row=3, column=0, sticky="ew", padx=px(24), pady=px(8))
        bar.columnconfigure(1, weight=1)
        self.status = tk.StringVar(value="就绪")
        ttk.Label(bar, textvariable=self.status, style="Desk.TLabel").grid(row=0, column=0)
        self.prog = tk.DoubleVar(value=0)
        ttk.Progressbar(bar, variable=self.prog, maximum=100).grid(
            row=0, column=1, sticky="ew", padx=px(16))
        self.percent = tk.StringVar(value="0%")
        self.prog.trace_add("write", lambda *_: self.percent.set(f"{int(self.prog.get())}%"))
        ttk.Label(bar, textvariable=self.percent, style="Desk.TLabel",
                  width=5, anchor="e").grid(row=0, column=2)
        log_button = ttk.Button(bar, text="处理记录", style="Log.TButton", command=self._show_log)
        log_button.grid(row=0, column=3, padx=(px(12), 0))

    def _build_log(self, parent):
        self.history = tk.Toplevel(parent)
        self.history.withdraw()
        self.history.title("处理记录")
        self.history.protocol("WM_DELETE_WINDOW", self.history.withdraw)
        self.history.transient(self.root)
        self.history.bind("<Escape>", lambda _: self.history.withdraw())
        self.log = tk.Text(self.history, height=14, width=72, wrap="word", state="disabled",
                           bd=0, bg=WELL, fg=INK, font=(FONT, 10), padx=px(12),
                           pady=px(8), highlightthickness=0)
        sb = ttk.Scrollbar(self.history, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)

    def _show_log(self):
        self.history.deiconify()
        self.history.lift()
        self.log.see(tk.END)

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
        for button in (self.sr_stop, self.op_stop):
            if busy:
                button.grid()
            else:
                button.grid_remove()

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
            self.status.set("处理失败，请查看处理记录")
            self._append_log(err)
            self._show_log()
            messagebox.showerror("出错", "处理失败：\n\n" + err.strip().splitlines()[-1]
                                 + "\n\n完整信息见「处理记录」")

    # ---------------- 任务 ----------------
    def _current_model(self):
        """返回 (模型路径, 原生倍率)。"""
        label = self.model_var.get()
        for name, path, native in self.models:
            if name == label:
                return path, native
        return "", 4

    def _refresh_scales(self):
        _, native = self._current_model()
        self.scale_opts = scale_options(native)
        if self.scale_var.get() not in dict(self.scale_opts):
            self.scale_var.set(self.scale_opts[0][0])
        for child in self.scale_grid.winfo_children():
            child.destroy()
        cols = (len(self.scale_opts) + 1) // 2
        for col in range(4):
            self.scale_grid.columnconfigure(col, weight=int(col < cols), uniform="scale" if col < cols else "")
        for i, (label, factor) in enumerate(sorted(self.scale_opts, key=lambda opt: opt[1])):
            row, col = divmod(i, cols)
            button = ttk.Radiobutton(self.scale_grid, text=f"{factor:g}×", value=label,
                                     variable=self.scale_var, style="Scale.TRadiobutton",
                                     command=self._scale_note)
            button.grid(row=row, column=col, sticky="ew", pady=px(4),
                        padx=(0, px(8) if col < cols - 1 else 0))
        self._scale_note()

    def _scale_note(self):
        path, native = self._current_model()
        factor = dict(self.scale_opts)[self.scale_var.get()]
        if not path:
            text = "请先在模型库下载一个模型。"
        elif os.path.basename(path) not in MODEL_HINTS:
            text = "运行时将自动检测模型原生倍率。"
        elif factor == native:
            text = f"当前模型原生倍率为 {native}×。"
        elif factor > native:
            text = "多轮放大，耗时和内存占用较高。"
        else:
            text = f"先放大至 {native}×，再缩小到 {factor:g}×。"
        self.scale_hint.configure(text=text)

    def _refresh_models(self, preferred_path=None):
        old_label = self.model_var.get()
        old_path = preferred_path or self._current_model()[0]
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
