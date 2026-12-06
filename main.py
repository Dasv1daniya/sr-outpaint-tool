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
from PIL import Image

from core import Cancelled
from core.sr import SuperRes
from core.outpaint import Outpainter

Image.MAX_IMAGE_PIXELS = None

MODEL_SR = os.path.join(BASE, "models", "RealESRGAN_x4plus_anime_6B.onnx")
MODEL_LAMA = os.path.join(BASE, "models", "lama-manga-dynamic.onnx")
THREADS = min(os.cpu_count() or 4, 20)

SCALES = [("4x（原生模型）", 4), ("3x（4x 下采样）", 3), ("2x（4x 下采样）", 2)]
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
    def __init__(self, master):
        super().__init__(master)
        self.paths = []
        self.lb = tk.Listbox(self, selectmode=tk.EXTENDED, activestyle="none", height=8)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        btns = ttk.Frame(self)
        btns.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(btns, text="添加图片…", command=self.add).pack(side="left")
        ttk.Button(btns, text="移除选中", command=self.remove).pack(side="left", padx=6)
        ttk.Button(btns, text="清空", command=self.clear).pack(side="left")
        ttk.Label(btns, text="PNG / JPG / WebP，可多选", foreground="#777").pack(
            side="left", padx=10
        )
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

    def add(self):
        files = filedialog.askopenfilenames(title="选择图片", filetypes=IMAGE_TYPES)
        for f in files:
            f = os.path.abspath(f)
            if f not in self.paths:
                self.paths.append(f)
                self.lb.insert(tk.END, os.path.basename(f))

    def remove(self):
        for i in reversed(self.lb.curselection()):
            self.lb.delete(i)
            del self.paths[i]

    def clear(self):
        self.lb.delete(0, tk.END)
        self.paths.clear()

    def files(self):
        return list(self.paths)


class App:
    def __init__(self, root):
        self.root = root
        root.title("壁纸超分 · 扩图工具")
        root.geometry("960x760")
        root.minsize(880, 680)

        base_font = tkfont.nametofont("TkDefaultFont")
        base_font.configure(family="Microsoft YaHei UI", size=10)
        tkfont.nametofont("TkTextFont").configure(family="Microsoft YaHei UI", size=10)

        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False

        self._build_output_bar()
        self._build_tabs()
        self.root.after(100, self._poll)

    # ---------------- UI ----------------
    def _build_output_bar(self):
        f = ttk.LabelFrame(self.root, text="输出位置")
        f.pack(fill="x", padx=10, pady=(10, 6))
        self.use_src = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            f, text="保存到源文件所在目录", variable=self.use_src, command=self._toggle_outdir
        ).grid(row=0, column=0, padx=8, pady=8, sticky="w")
        self.out_dir = tk.StringVar()
        self.dir_entry = ttk.Entry(f, textvariable=self.out_dir)
        self.dir_entry.grid(row=0, column=1, sticky="ew", padx=4)
        self.dir_btn = ttk.Button(f, text="浏览…", command=self._pick_dir)
        self.dir_btn.grid(row=0, column=2, padx=8)
        f.columnconfigure(1, weight=1)
        self._toggle_outdir()

    def _build_tabs(self):
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10)

        # ---- 超分 ----
        sr = ttk.Frame(nb, padding=8)
        nb.add(sr, text="  超分  ")
        left = ttk.LabelFrame(sr, text="待处理图片")
        left.pack(side="left", fill="both", expand=True)
        self.sr_list = FileList(left)
        self.sr_list.pack(fill="both", expand=True, padx=6, pady=6)

        right = ttk.LabelFrame(sr, text="参数")
        right.pack(side="left", fill="y", padx=(8, 0))
        ttk.Label(right, text="放大倍数").grid(row=0, column=0, sticky="w", padx=10, pady=(12, 4))
        self.scale_var = tk.StringVar(value=SCALES[0][0])
        ttk.Combobox(
            right, textvariable=self.scale_var, values=[s[0] for s in SCALES],
            state="readonly", width=18
        ).grid(row=0, column=1, padx=(0, 10), pady=(12, 4), sticky="w")
        ttk.Label(
            right,
            text="4x 为模型原生输出；\n2x/3x 由 4x 结果 Lanczos 下采样，\n细节优于直接插值。",
            foreground="#555",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 14))

        self.sr_start = ttk.Button(right, text="开始超分", command=lambda: self._start("sr"))
        self.sr_start.grid(row=2, column=0, padx=10, pady=6, sticky="ew")
        self.sr_stop = ttk.Button(right, text="停止", command=self._stop, state="disabled")
        self.sr_stop.grid(row=2, column=1, padx=(0, 10), pady=6, sticky="ew")

        # ---- 扩图 ----
        op = ttk.Frame(nb, padding=8)
        nb.add(op, text="  扩图  ")
        left2 = ttk.LabelFrame(op, text="待处理图片")
        left2.pack(side="left", fill="both", expand=True)
        self.op_list = FileList(left2)
        self.op_list.pack(fill="both", expand=True, padx=6, pady=6)

        right2 = ttk.LabelFrame(op, text="参数")
        right2.pack(side="left", fill="y", padx=(8, 0))
        ttk.Label(right2, text="目标比例").grid(row=0, column=0, sticky="w", padx=10, pady=(12, 4))
        self.ratio_var = tk.StringVar(value=RATIOS[0][0])
        cb = ttk.Combobox(
            right2, textvariable=self.ratio_var, values=[r[0] for r in RATIOS],
            state="readonly", width=18
        )
        cb.grid(row=0, column=1, padx=(0, 10), pady=(12, 4), sticky="w")
        cb.bind("<<ComboboxSelected>>", lambda e: self._toggle_custom())

        self.custom_frame = ttk.Frame(right2)
        self.custom_frame.grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 6))
        ttk.Label(self.custom_frame, text="宽").pack(side="left")
        self.cw = tk.StringVar(value="2560")
        self.cw_entry = ttk.Entry(self.custom_frame, textvariable=self.cw, width=7)
        self.cw_entry.pack(side="left", padx=(3, 8))
        ttk.Label(self.custom_frame, text="高").pack(side="left")
        self.ch = tk.StringVar(value="1600")
        self.ch_entry = ttk.Entry(self.custom_frame, textvariable=self.ch, width=7)
        self.ch_entry.pack(side="left", padx=(3, 0))

        ttk.Label(right2, text="填补精度").grid(row=2, column=0, sticky="w", padx=10, pady=4)
        self.quality_var = tk.StringVar(value=QUALITY[1][0])
        ttk.Combobox(
            right2, textvariable=self.quality_var, values=[q[0] for q in QUALITY],
            state="readonly", width=18
        ).grid(row=2, column=1, padx=(0, 10), pady=4, sticky="w")

        ttk.Label(
            right2,
            text="自动判断补短边：\n目标更宽则补左右，更高则补上下。\n原图内容不缩放、不裁切。",
            foreground="#555",
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 14))

        self.op_start = ttk.Button(right2, text="开始扩图", command=lambda: self._start("op"))
        self.op_start.grid(row=4, column=0, padx=10, pady=6, sticky="ew")
        self.op_stop = ttk.Button(right2, text="停止", command=self._stop, state="disabled")
        self.op_stop.grid(row=4, column=1, padx=(0, 10), pady=6, sticky="ew")

        self._toggle_custom()

        # ---- 日志 ----
        bottom = ttk.LabelFrame(self.root, text="运行日志")
        bottom.pack(fill="both", expand=False, padx=10, pady=(6, 10))
        self.prog = tk.DoubleVar(value=0)
        ttk.Progressbar(bottom, variable=self.prog, maximum=100).pack(
            fill="x", padx=8, pady=(8, 2)
        )
        self.status = tk.StringVar(value="就绪")
        ttk.Label(bottom, textvariable=self.status).pack(anchor="w", padx=8)
        txt_frame = ttk.Frame(bottom)
        txt_frame.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.log = tk.Text(txt_frame, height=9, wrap="none", state="disabled")
        sb = ttk.Scrollbar(txt_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    # ---------------- 辅助 ----------------
    def _toggle_outdir(self):
        on = self.use_src.get()
        state = "disabled" if on else "normal"
        self.dir_entry.configure(state=state)
        self.dir_btn.configure(state=state)

    def _toggle_custom(self):
        label = self.ratio_var.get()
        custom = label == "自定义"
        state = "normal" if custom else "disabled"
        self.cw_entry.configure(state=state)
        self.ch_entry.configure(state=state)

    def _pick_dir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.out_dir.set(d)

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
                self.scale = dict(SCALES)[self.scale_var.get()]
            else:
                self.ratio, self.ratio_tag = self._parse_ratio()
                self.low_w = dict(QUALITY)[self.quality_var.get()]
        except Exception as e:
            messagebox.showinfo("提示", str(e))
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
                self._log("  加载超分模型…")
                model = SuperRes(MODEL_SR, THREADS, self._log)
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
    root = tk.Tk()
    App(root)
    if os.environ.get("TX_SELFTEST"):
        root.update()
        print(f"selftest ok; window={root.winfo_width()}x{root.winfo_height()}")
        root.after(1200, root.destroy)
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
