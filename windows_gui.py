"""Windows native UI. All Tk access stays on the main thread."""
import os
import sys
import queue
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont, messagebox
import app as core


PALETTE = {
    "bg": "#000000",
    "surface": "#1C1C1E",
    "elevated": "#2C2C2E",
    "control": "#3A3A3C",
    "separator": "#38383A",
    "text": "#FFFFFF",
    "muted": "#8E8E93",
    "hint": "#636366",
    "accent": "#0A84FF",
    "accent_hover": "#409CFF",
    "accent_press": "#0060C0",
    "accent_disabled": "#163A5F",
    "success": "#30D158",
    "failed": "#FF453A",
    "cancelled": "#8E8E93",
    "running": "#0A84FF",
    "knob": "#FFFFFF",
    "disabled_text": "#48484A",
}
FONT = "Microsoft YaHei UI"
STATE_COLORS = {
    "完成": PALETTE["success"],
    "失败": PALETTE["failed"],
    "已取消": PALETTE["cancelled"],
    "转换中": PALETTE["running"],
    "读取视频…": PALETTE["running"],
}


def round_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    radius = min(radius, max(0, (x2 - x1) / 2), max(0, (y2 - y1) / 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def enable_dark_titlebar(root):
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


class RoundButton(tk.Canvas):
    def __init__(self, master, text, command, *, kind, bg, height=34, pad_x=18):
        self.kind = kind
        self.command = command
        self.label = text
        self.font = (FONT, 10)
        self.pad_x = pad_x
        self._state = "normal"
        self._hover = False
        self._pressed = False
        width = tkfont.Font(font=self.font).measure(text) + pad_x * 2
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Enter>", lambda _e: self._set(hover=True))
        self.bind("<Leave>", lambda _e: self._set(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda _e: self._set(pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self._draw()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        state = kw.pop("state", None)
        if state is not None:
            self._state = state
            super().configure(cursor="arrow" if state == "disabled" else "hand2")
            self._draw()
        if kw:
            super().configure(**kw)

    def set_text(self, text):
        self.label = text
        width = tkfont.Font(font=self.font).measure(text) + self.pad_x * 2
        super().configure(width=width)
        self._draw()

    def _colors(self):
        white = PALETTE["text"]
        disabled = self._state == "disabled"
        if self.kind == "blue":
            if disabled:
                return PALETTE["accent_disabled"], PALETTE["muted"]
            if self._pressed:
                return PALETTE["accent_press"], white
            if self._hover:
                return PALETTE["accent_hover"], white
            return PALETTE["accent"], white
        if self.kind == "plain":
            if disabled:
                return None, PALETTE["disabled_text"]
            if self._hover or self._pressed:
                return PALETTE["elevated"], PALETTE["accent"]
            return None, PALETTE["accent"]
        fill = PALETTE["control"] if self.kind == "gray" else PALETTE["elevated"]
        if disabled:
            return PALETTE["surface"], PALETTE["disabled_text"]
        if self._pressed:
            return "#545458", white
        if self._hover:
            return "#48484A", white
        return fill, white

    def _draw(self):
        self.delete("all")
        fill, fg = self._colors()
        w, h = int(float(self["width"])), int(float(self["height"]))
        if fill:
            round_rect(self, 0, 0, w, h, h / 2, fill=fill, outline="")
        self.create_text(w / 2, h / 2, text=self.label, fill=fg, font=self.font)

    def _set(self, hover=None, pressed=None):
        if hover is not None:
            self._hover = hover
        if pressed is not None:
            self._pressed = pressed
        self._draw()

    def _release(self, event):
        armed = (
            self._pressed and self._state != "disabled"
            and 0 <= event.x <= int(float(self["width"])) and 0 <= event.y <= int(float(self["height"]))
        )
        self._pressed = False
        self._draw()
        if armed and self.command:
            self.command()


class RoundCard(tk.Frame):
    def __init__(self, master, radius=16, pad=12):
        super().__init__(master, bg=PALETTE["bg"])
        self.radius = radius
        self.canvas = tk.Canvas(self, bg=PALETTE["bg"], highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.inner = tk.Frame(self, bg=PALETTE["surface"])
        self.inner.pack(fill="both", expand=True, padx=pad, pady=pad)
        self.inner.lift()
        self.bind("<Configure>", self._paint)

    def _paint(self, _event=None):
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2 or height < 2:
            return
        self.canvas.delete("shape")
        round_rect(self.canvas, 0, 0, width, height, self.radius, fill=PALETTE["surface"], outline="", tags="shape")
        self.inner.lift()


class RoundField(tk.Canvas):
    def __init__(self, master, variable):
        super().__init__(master, height=36, bg=PALETTE["surface"], highlightthickness=0, bd=0)
        self.entry = tk.Entry(
            self, textvariable=variable, relief="flat", bd=0, font=(FONT, 10),
            bg=PALETTE["elevated"], fg=PALETTE["text"], insertbackground=PALETTE["text"],
            disabledbackground=PALETTE["elevated"], disabledforeground=PALETTE["disabled_text"],
        )
        self._win = self.create_window(16, 18, window=self.entry, anchor="w")
        self.bind("<Configure>", self._layout)

    def _layout(self, event):
        self.delete("shape")
        round_rect(self, 0, 0, event.width, event.height, event.height / 2, fill=PALETTE["elevated"], outline="", tags="shape")
        self.coords(self._win, 16, event.height / 2)
        self.itemconfigure(self._win, width=max(20, event.width - 32))
        self.tag_lower("shape")

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        state = kw.pop("state", None)
        if state is not None:
            self.entry.configure(state="disabled" if state == "disabled" else "normal")
        if kw:
            super().configure(**kw)


class CapsuleBar(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, height=8, bg=PALETTE["bg"], highlightthickness=0, bd=0)
        self.value = 0.0
        self.bind("<Configure>", lambda _e: self._draw())

    def __setitem__(self, key, value):
        if key == "value":
            self.value = float(value)
            self._draw()
        else:
            super().__setitem__(key, value)

    def _draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 2:
            return
        self.delete("all")
        round_rect(self, 0, 0, width, height, height / 2, fill=PALETTE["elevated"], outline="")
        if self.value > 0:
            span = max(height, width * max(0.0, min(1.0, self.value / 100)))
            round_rect(self, 0, 0, span, height, height / 2, fill=PALETTE["accent"], outline="")


class Segmented(tk.Canvas):
    def __init__(self, master, variable, options):
        self.variable = variable
        self.options = options
        self.font = (FONT, 10)
        self._state = "normal"
        measure = tkfont.Font(font=self.font)
        self._widths = [measure.measure(label) + 28 for label, _value in options]
        super().__init__(
            master, width=sum(self._widths), height=34, bg=PALETTE["surface"],
            highlightthickness=0, bd=0, cursor="hand2",
        )
        self.variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._click)
        self._draw()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        state = kw.pop("state", None)
        if state is not None:
            self._state = state
            super().configure(cursor="arrow" if state == "disabled" else "hand2")
            self._draw()
        if kw:
            super().configure(**kw)

    def _click(self, event):
        if self._state == "disabled":
            return
        edge = 0
        for width, (_label, value) in zip(self._widths, self.options):
            edge += width
            if event.x <= edge:
                self.variable.set(value)
                return

    def _draw(self):
        self.delete("all")
        width, height = int(float(self["width"])), int(float(self["height"]))
        disabled = self._state == "disabled"
        round_rect(self, 0, 0, width, height, height / 2, fill=PALETTE["bg"] if disabled else PALETTE["elevated"], outline="")
        current = self.variable.get()
        x = 0
        for seg_width, (label, value) in zip(self._widths, self.options):
            selected = value == current and not disabled
            if selected:
                round_rect(self, x + 2, 2, x + seg_width - 2, height - 2, (height - 4) / 2, fill="#636366", outline="")
            ink = PALETTE["text"] if selected else (PALETTE["disabled_text"] if disabled else PALETTE["muted"])
            self.create_text(x + seg_width / 2, height / 2, text=label, fill=ink, font=self.font)
            x += seg_width


class Converter:
    def __init__(self, root):
        self.root = root
        self.files = []
        self.busy = False
        self.closing = False
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.config = core.load_config()
        self.controls = []
        root.title("视频转 MP4")
        root.configure(bg=PALETTE["bg"])
        icon = os.path.join(core.APP_DIR, "icon.ico")
        if os.path.isfile(icon):
            root.iconbitmap(icon)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            tkfont.nametofont(name).configure(family=FONT, size=10)
        self._style_table()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)
        initial = [p for p in sys.argv[1:] if not p.startswith("--")]
        if initial:
            self.add_paths(initial)

    def _style_table(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        surface, text, muted = PALETTE["surface"], PALETTE["text"], PALETTE["muted"]
        line = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        style.configure(".", background=PALETTE["bg"], foreground=text, font=(FONT, 10), borderwidth=0)
        style.configure(
            "Treeview", background=surface, fieldbackground=surface, foreground=text,
            bordercolor=surface, lightcolor=surface, darkcolor=surface,
            borderwidth=0, relief="flat", rowheight=max(44, line + 20), font=(FONT, 11),
        )
        style.configure("Treeview.Heading", background=surface, foreground=muted, relief="flat", borderwidth=0, font=(FONT, 9), padding=(8, 8))
        style.map("Treeview", background=[("selected", PALETTE["accent"])], foreground=[("selected", "#FFFFFF")])
        style.map("Treeview.Heading", background=[("active", PALETTE["elevated"])], foreground=[("active", text)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Vertical.TScrollbar", background="#48484A", troughcolor=surface, bordercolor=surface, arrowcolor=surface, width=8)
        style.configure("Hint.TLabel", background=surface, foreground=PALETTE["hint"], font=(FONT, 11), justify="center")

    def _label(self, parent, text, *, size=10, fg=None, bold=False, bg=None):
        return tk.Label(
            parent, text=text, bg=bg or parent["bg"], fg=fg or PALETTE["text"],
            font=(FONT, size, "bold" if bold else "normal"),
        )

    def _pill(self, parent, text, command, kind, *, track=True, pad_x=18):
        button = RoundButton(parent, text, command, kind=kind, bg=parent["bg"], pad_x=pad_x)
        if track:
            self.controls.append(button)
        return button

    def _build(self):
        root = self.root
        bg, surface, muted = PALETTE["bg"], PALETTE["surface"], PALETTE["muted"]
        body = tk.Frame(root, bg=bg)
        body.pack(fill="both", expand=True, padx=32, pady=26)
        self._label(body, "视频转 MP4", size=30, bold=True).pack(anchor="w")
        self._label(body, "AVI、MOV、MKV 等格式转为通用 MP4  ·  本机处理，原视频保留", size=10, fg=muted).pack(anchor="w", pady=(6, 0))

        toolbar = tk.Frame(body, bg=bg)
        toolbar.pack(fill="x", pady=(20, 0))
        self._pill(toolbar, "添加视频", self.add_files, "white").pack(side="left", padx=(0, 8))
        self._pill(toolbar, "添加文件夹", self.add_folder, "white").pack(side="left", padx=(0, 8))
        self._pill(toolbar, "移除选中", self.remove, "plain", pad_x=10).pack(side="left", padx=(4, 0))
        self._pill(toolbar, "清空列表", self.clear, "plain", pad_x=10).pack(side="left")

        list_card = RoundCard(body, radius=18, pad=8)
        table = list_card.inner
        self.table = ttk.Treeview(table, columns=("name", "state", "path"), show="headings", selectmode="extended")
        for key, label, width in [("name", "文件名", 240), ("state", "状态", 110), ("path", "原文件位置", 460)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70, stretch=key != "state")
        self.table.column("state", anchor="center", stretch=False)
        scroll = ttk.Scrollbar(table, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.empty_hint = ttk.Label(self.table, style="Hint.TLabel", text="还没有视频\n\n添加文件或整个文件夹")
        self._refresh_empty()

        bottom = tk.Frame(body, bg=bg)
        bottom.pack(side="bottom", fill="x", pady=(14, 0))
        log_card = RoundCard(body, radius=16, pad=10)
        log_card.pack(side="bottom", fill="x", pady=(12, 0))
        self.progress = CapsuleBar(body)
        self.progress.pack(side="bottom", fill="x", pady=(14, 0))
        self.status = tk.StringVar(value="请添加视频。已有同名输出会自动编号，不会覆盖。")
        status = self._label(body, "", size=10, fg=muted)
        status.configure(textvariable=self.status, anchor="w", justify="left")
        status.pack(side="bottom", fill="x", pady=(8, 0))
        settings = RoundCard(body, radius=16, pad=16)
        settings.pack(side="bottom", fill="x")
        self._label(body, "输出", size=12, fg=muted).pack(side="bottom", anchor="w", pady=(18, 8))
        list_card.pack(fill="both", expand=True, pady=(16, 0))

        form = settings.inner
        row = tk.Frame(form, bg=surface)
        row.pack(fill="x")
        self._label(row, "保存到", bg=surface).pack(side="left", padx=(0, 12))
        self.out = tk.StringVar(value=self.config.get("outdir") or core.desktop_dir())
        field = RoundField(row, self.out)
        field.pack(side="left", fill="x", expand=True)
        self._pill(row, "选择", self.choose_output, "gray", pad_x=16).pack(side="left", padx=(10, 0))
        self.controls.append(field)
        tk.Frame(form, bg=PALETTE["separator"], height=1).pack(fill="x", pady=14)
        quality_row = tk.Frame(form, bg=surface)
        quality_row.pack(fill="x")
        self._label(quality_row, "画质", bg=surface).pack(side="left", padx=(0, 12))
        current = self.config.get("quality", "normal")
        self.quality_key = tk.StringVar(value=current if current in core.QUALITY else "normal")
        self.quality = Segmented(quality_row, self.quality_key, [("高画质", "high"), ("标准", "normal"), ("小体积", "small")])
        self.quality.pack(side="left")
        self.controls.append(self.quality)

        self.log = tk.Text(
            log_card.inner, height=5, font=(FONT, 9), bg=surface, fg=PALETTE["text"],
            insertbackground=PALETTE["text"], relief="flat", highlightthickness=0,
            selectbackground=PALETTE["accent"], state="disabled", wrap="word",
        )
        self.log.pack(fill="x")

        self.start_button = self._pill(bottom, "开始转换", self.start_or_stop, "blue", track=False, pad_x=22)
        self.start_button.pack(side="right")
        self._pill(bottom, "打开保存文件夹", self.open_output, "plain", track=False, pad_x=10).pack(side="right", padx=(0, 8))

        root.update_idletasks()
        scale = root.winfo_fpixels("1i") / 96
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        width = min(int(screen_w * 0.9), max(int(1080 * scale), root.winfo_reqwidth()))
        height = min(int(screen_h * 0.88), max(int(760 * scale), root.winfo_reqheight()))
        root.minsize(min(width, int(860 * scale)), min(height, int(640 * scale)))
        root.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{max(0, (screen_h - height) // 3)}")
        enable_dark_titlebar(root)
        root.bind("<Configure>", lambda e: status.configure(wraplength=max(240, e.width - 80)) if e.widget is root else None)

    def _refresh_empty(self):
        if self.files:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.5, anchor="center")

    def _paint_row(self, item, state):
        self.table.set(item, "state", state)
        color = STATE_COLORS.get(state)
        if color:
            self.table.tag_configure(state, foreground=color)
            self.table.item(item, tags=(state,))
        else:
            self.table.item(item, tags=())

    def add_files(self):
        paths = filedialog.askopenfilenames(title="选择视频", filetypes=[("视频文件", " ".join("*" + e for e in sorted(core.VIDEO_EXTS))), ("所有文件", "*.*")])
        self.add_paths(paths)

    def add_folder(self):
        path = filedialog.askdirectory(title="选择视频所在文件夹（包含子文件夹）")
        if path:
            self.status.set("正在查找文件夹中的视频…")
            self.root.update_idletasks()
            self.add_paths([path])

    def add_paths(self, paths):
        known = {os.path.normcase(p) for p in self.files}
        for path in core.collect_videos(paths):
            if os.path.normcase(path) not in known:
                known.add(os.path.normcase(path))
                self.files.append(path)
                self.table.insert("", "end", values=(os.path.basename(path), "待转换", path))
        self.status.set(f"已添加 {len(self.files)} 个视频。")
        self._refresh_empty()

    def remove(self):
        for item in self.table.selection():
            self.files.remove(self.table.item(item, "values")[2])
            self.table.delete(item)
        self._refresh_empty()

    def clear(self):
        self.table.delete(*self.table.get_children())
        self.files.clear()
        self._refresh_empty()

    def choose_output(self):
        path = filedialog.askdirectory(initialdir=self.out.get() if os.path.isdir(self.out.get()) else core.desktop_dir())
        if path:
            self.out.set(path)

    def open_output(self):
        if os.path.isdir(self.out.get()):
            os.startfile(self.out.get())
        else:
            messagebox.showinfo("保存位置", "保存文件夹尚不存在。")

    def append_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S ") + text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start_or_stop(self):
        if self.busy:
            self.stop.set()
            self.status.set("正在停止，等待转码进程退出并清理未完成文件…")
            self.start_button.configure(state="disabled")
            return
        if not self.files:
            messagebox.showinfo("添加视频", "请先添加需要转换的视频。")
            return
        output = os.path.abspath(os.path.expanduser(self.out.get().strip()))
        try:
            os.makedirs(output, exist_ok=True)
            import tempfile
            with tempfile.TemporaryFile(dir=output):
                pass
        except OSError as exc:
            messagebox.showerror("无法写入保存位置", str(exc))
            return
        if not os.path.isfile(core.FFMPEG) or not os.path.isfile(core.FFPROBE):
            messagebox.showerror("组件缺失", "未找到 Windows FFmpeg/FFprobe，请重新安装本工具。")
            return
        key = self.quality_key.get()
        if key not in core.QUALITY:
            key = "normal"
        core.save_config({"outdir": output, "quality": key})
        self.out.set(output)
        self.stop.clear()
        self.busy = True
        self.progress["value"] = 0
        self.start_button.set_text("停止转换")
        for widget in self.controls:
            widget.configure(state="disabled")
        jobs = list(zip(self.table.get_children(), self.files))
        threading.Thread(target=self.worker, args=(jobs, output, core.QUALITY[key][1]), daemon=False).start()

    def worker(self, jobs, output, crf):
        success = failed = 0
        try:
            for index, (item, src) in enumerate(jobs):
                if self.stop.is_set():
                    break
                self.events.put(("row", item, "读取视频…"))
                self.events.put(("status", f"{index + 1}/{len(jobs)} · {os.path.basename(src)} · 正在读取视频信息…"))
                try:
                    info = core.probe(src)
                    if self.stop.is_set():
                        self.events.put(("row", item, "已取消"))
                        break
                    dst = core.safe_output(src, output)
                    self.events.put(("row", item, "转换中"))
                    def progress(value, speed):
                        if value is not None:
                            self.events.put(("progress", (index + value) / len(jobs) * 100))
                            self.events.put(("status", f"{index + 1}/{len(jobs)} · {os.path.basename(src)} · {value:.0%}"))
                    ok, error = core.convert_one(src, dst, crf, info, progress, self.stop.is_set)
                    self.events.put(("row", item, "完成" if ok else "已取消" if self.stop.is_set() else "失败"))
                    if ok:
                        success += 1
                        self.events.put(("log", "完成：" + dst))
                    else:
                        if not self.stop.is_set():
                            failed += 1
                        self.events.put(("log", os.path.basename(src) + "：" + error))
                except Exception as exc:
                    failed += 1
                    self.events.put(("row", item, "失败"))
                    self.events.put(("log", os.path.basename(src) + "：" + str(exc)))
            self.events.put(("done", success, failed, self.stop.is_set()))
        except Exception:
            self.events.put(("log", traceback.format_exc()))
            self.events.put(("done", success, failed + 1, self.stop.is_set()))

    def poll(self):
        for _ in range(200):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "row":
                self._paint_row(event[1], event[2])
            elif kind == "progress":
                self.progress["value"] = event[1]
            elif kind == "status":
                self.status.set(event[1])
            elif kind == "log":
                self.append_log(event[1])
            elif kind == "done":
                self.busy = False
                summary = f"{'已停止' if event[3] else '转换结束'}：成功 {event[1]} 个，失败 {event[2]} 个。"
                self.status.set(summary)
                self.append_log(summary)
                if not event[3]:
                    self.progress["value"] = 100
                self.start_button.set_text("开始转换")
                self.start_button.configure(state="normal")
                for widget in self.controls:
                    widget.configure(state="normal")
                if self.closing:
                    self.root.destroy()
                    return
        self.root.after(100, self.poll)

    def close(self):
        if self.busy:
            if not self.closing and messagebox.askyesno("退出", "正在转换，停止当前任务并退出？"):
                self.closing = True
                self.start_or_stop()
        else:
            self.root.destroy()


def run():
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    Converter(root)
    root.mainloop()
    return 0
