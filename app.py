#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频转 MP4 —— 把 AVI 等视频转成手机可直接编辑的 MP4

输出规格（与已验证的转码参数一致）：
  H.264 High / yuv420p / CRF 可控 / 2 秒关键帧 / faststart
  AAC 音频（超过 2 声道自动降为立体声，异常采样率归一到 44.1k）
  全范围(yuvj*)→ 电视范围，色彩矩阵统一 BT.709
  轻度时域降噪，抑制模拟采集产生的色度噪点
"""

import os
import sys
import json
import shutil
import subprocess
import threading
import time

APP_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.realpath(__file__))) if getattr(sys, "frozen", False) else os.path.dirname(os.path.realpath(__file__))
RUNTIME_DIR = os.path.join(APP_DIR, "windows-runtime" if os.name == "nt" and not getattr(sys, "frozen", False) else "runtime")
CONFIG_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~/.config")) if os.name == "nt"
    else os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
    "video2mp4", "config.json",
)

VIDEO_EXTS = {
    ".avi", ".mpg", ".mpeg", ".wmv", ".flv", ".mov", ".mkv", ".ts", ".m2ts",
    ".mts", ".m4v", ".3gp", ".3g2", ".rm", ".rmvb", ".asf", ".vob", ".ogv",
    ".dv", ".mp4", ".webm", ".mxf", ".f4v", ".divx", ".xvid",
}

QUALITY = {
    "high":   ("高画质（文件较大）", 20),
    "normal": ("标准（推荐）", 23),
    "small":  ("小体积（便于分享）", 26),
}


# ---------------------------------------------------------------- 工具定位
def _find_bin(name):
    if os.name == "nt":
        name += ".exe"
    bundled = os.path.join(RUNTIME_DIR, "bin", name)
    if os.path.exists(bundled):
        os.environ.setdefault(
            "LD_LIBRARY_PATH",
            os.path.join(RUNTIME_DIR, "lib", "x86_64-linux-gnu")
            + ":" + os.path.join(RUNTIME_DIR, "lib"),
        )
        return bundled
    return shutil.which(name) or name


FFMPEG = _find_bin("ffmpeg")
FFPROBE = _find_bin("ffprobe")


def desktop_dir():
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0:
            return buf.value
    try:
        import gi
        gi.require_version("GLib", "2.0")
        from gi.repository import GLib
        d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    for cand in (os.path.expanduser("~/Desktop"), os.path.expanduser("~/桌面")):
        if os.path.isdir(cand):
            return cand
    return os.path.expanduser("~")


# ---------------------------------------------------------------- 探测与命令
def probe(path):
    """返回 ffprobe 的 json 信息，失败抛 RuntimeError"""
    cmd = [FFPROBE, "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", path]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=120, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace").strip() or "无法读取该文件")
    return json.loads(p.stdout.decode("utf-8", "replace"))


def _has_zscale():
    global _ZSCALE
    try:
        return _ZSCALE
    except NameError:
        out = subprocess.run([FFMPEG, "-hide_banner", "-filters"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                             ).stdout.decode("utf-8", "replace")
        _ZSCALE = " zscale " in out
        return _ZSCALE


def build_filters(video):
    """按源视频的色彩属性构造滤镜链，避免偏色/发灰"""
    pix = (video.get("pix_fmt") or "yuv420p").lower()
    rng = (video.get("color_range") or "").lower()
    cs = (video.get("color_space") or "").lower()
    trc = (video.get("color_transfer") or "").lower()
    height = int(video.get("height") or 480)
    field_order = (video.get("field_order") or "").lower()

    full = pix.startswith("yuvj") or rng in ("pc", "jpeg", "full")

    if cs in ("bt709", "bt470bg", "smpte170m", "smpte240m", "bt2020nc", "bt2020c"):
        matrix = cs
    else:
        matrix = "bt470bg" if height <= 576 else "bt709"

    chain = []

    # 隔行源先反交错
    if field_order in ("tt", "bb", "tb", "bt"):
        chain.append("yadif=deint=interlaced")

    # HDR → SDR（仅有 zscale 且源确为 HDR 时）
    if trc in ("smpte2084", "arib-std-b67") and _has_zscale():
        chain += [
            "zscale=t=linear:npl=100",
            "format=gbrpf32le",
            "zscale=p=bt709",
            "tonemap=tonemap=hable:desat=0",
            "zscale=t=bt709:m=bt709:r=tv",
            "format=yuv420p",
        ]
    else:
        chain.append(
            "scale=in_range=%s:in_color_matrix=%s:out_range=tv:out_color_matrix=bt709"
            % ("full" if full else "tv", matrix)
        )

    # 轻度时域+空域降噪：模拟采集素材的色度噪点很重，不降噪码率会翻倍
    chain.append("hqdn3d=2:1:3:3")
    # yuv420p 要求宽高为偶数
    chain.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
    chain.append("format=yuv420p")
    return ",".join(chain)


def video_args(crf):
    return [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", str(crf),
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-x264-params", "keyint=60:min-keyint=30",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-color_range", "tv",
    ]


def audio_args(audio):
    if not audio:
        return []
    args = ["-c:a", "aac", "-b:a", "128k"]
    try:
        sr = int(audio.get("sample_rate") or 0)
    except (TypeError, ValueError):
        sr = 0
    if sr not in (44100, 48000):
        args += ["-ar", "44100"]
    try:
        ch = int(audio.get("channels") or 0)
    except (TypeError, ValueError):
        ch = 0
    if ch > 2:
        args += ["-ac", "2"]
    return args


def make_cmd(src, dst, crf, info):
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RuntimeError("没有找到视频轨道")
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-v", "error",
           "-progress", "pipe:1", "-i", src,
           "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
           "-vf", build_filters(video)]
    cmd += video_args(crf)
    cmd += audio_args(audio)
    cmd += ["-movflags", "+faststart", "-y", dst]
    return cmd, video, audio


def safe_output(src, outdir, reserved=()):
    """同名文件存在时追加 (2)(3)…"""
    stem = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(outdir, stem + ".mp4")
    i = 2
    while os.path.exists(dst) or dst in reserved:
        dst = os.path.join(outdir, "%s (%d).mp4" % (stem, i))
        i += 1
    return dst


# ---------------------------------------------------------------- 转码核心
def convert_one(src, dst, crf, info, on_progress=None, should_stop=None):
    """转码单个文件。返回 (ok, 错误信息)"""
    cmd, _, _ = make_cmd(src, dst, crf, info)
    duration = 0.0
    try:
        duration = float(info.get("format", {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            universal_newlines=True, encoding="utf-8", errors="replace", bufsize=1,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    # A separate watcher can cancel even when ffmpeg has stopped producing output.
    finished = threading.Event()
    def watch_cancel():
        while not finished.wait(0.1):
            if should_stop and should_stop():
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                return
    if should_stop:
        threading.Thread(target=watch_cancel, daemon=True).start()
    errors = []
    stopped = False
    try:
        for line in proc.stdout:
            if should_stop and should_stop():
                stopped = True
                proc.terminate()
                break
            line = line.rstrip("\n")
            key, sep, value = line.partition("=")
            if sep and key in ("out_time_us", "out_time_ms"):
                try:
                    done = int(value) / 1_000_000.0
                except ValueError:
                    continue
                if duration > 0 and on_progress:
                    on_progress(min(1.0, done / duration), None)
            elif sep and key == "speed":
                if on_progress:
                    on_progress(None, value)
            elif sep and key in ("progress", "frame", "fps", "bitrate",
                                 "total_size", "out_time", "dup_frames",
                                 "drop_frames", "stream_0_0_q"):
                continue
            elif line.strip():
                errors.append(line.strip())
    finally:
        finished.set()
        try:
            proc.stdout.close()
        except Exception:
            pass
    rc = proc.wait()
    if stopped or (should_stop and should_stop()):
        try:
            os.remove(dst)
        except OSError:
            pass
        return False, "已取消"
    if rc != 0:
        try:
            os.remove(dst)
        except OSError:
            pass
        tail = "\n".join(errors[-6:]) or ("ffmpeg 返回码 %d" % rc)
        return False, tail
    if not os.path.exists(dst) or os.path.getsize(dst) == 0:
        return False, "输出文件为空"
    return True, ""


def collect_videos(paths):
    """展开目录 + 过滤扩展名，去重排序"""
    found = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    if os.path.splitext(f)[1].lower() in VIDEO_EXTS:
                        found.append(os.path.join(root, f))
        elif os.path.isfile(p):
            found.append(p)
    seen, out = set(), []
    for p in found:
        rp = os.path.realpath(p)
        identity = os.path.normcase(rp)
        if identity not in seen:
            seen.add(identity)
            out.append(rp)
    return out


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------------- CLI 模式
def cli(argv):
    """python3 app.py --cli 文件… --out 目录 [--crf 23]"""
    # PyInstaller's windowed bootloader has no console streams.
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    files, outdir, crf = [], None, 23
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--cli":
            pass
        elif a == "--out":
            i += 1
            outdir = argv[i]
        elif a == "--crf":
            i += 1
            crf = int(argv[i])
        else:
            files.append(a)
        i += 1
    if not files:
        print("用法: app.py --cli 文件… --out 目录 [--crf 23]")
        return 2
    outdir = outdir or desktop_dir()
    os.makedirs(outdir, exist_ok=True)
    ok_n = 0
    for src in collect_videos(files):
        try:
            info = probe(src)
        except Exception as e:
            print("[跳过] %s: %s" % (src, e), file=sys.stderr)
            continue
        dst = safe_output(src, outdir)
        print("[开始] %s -> %s" % (os.path.basename(src), dst), file=sys.stderr)
        t0 = time.time()

        def prog(p, speed):
            if p is not None:
                pct = int(p * 100)
                if pct % 10 == 0:
                    sys.stderr.write("\r  %3d%% %s" % (pct, speed or ""))
                    sys.stderr.flush()

        ok, err = convert_one(src, dst, crf, info, prog)
        sys.stderr.write("\r")
        if ok:
            ok_n += 1
            print("[完成] %s  %.1f MB  用时 %.0fs" % (
                os.path.basename(dst), os.path.getsize(dst) / 1048576,
                time.time() - t0), file=sys.stderr)
        else:
            print("[失败] %s: %s" % (src, err), file=sys.stderr)
    print("共完成 %d 个文件，输出目录: %s" % (ok_n, outdir), file=sys.stderr)
    return 0 if ok_n else 1


# ---------------------------------------------------------------- GUI
def run_gui():
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, Gdk, GLib, Pango

    cfg = load_config()
    state = {
        "files": [],            # [路径]
        "outdir": cfg.get("outdir") or desktop_dir(),
        "quality": cfg.get("quality", "normal"),
        "running": False,
        "stop": False,
        "proc_ok": [],
        "err": [],
    }

    def fmt_size(n):
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return ("%.0f %s" % (n, unit)) if unit in ("B", "KB") else ("%.1f %s" % (n, unit))
            n /= 1024.0

    win = Gtk.Window(title="视频转 MP4")
    win.set_default_size(800, 620)
    win.set_position(Gtk.WindowPosition.CENTER)

    header = Gtk.HeaderBar()
    header.set_show_close_button(True)
    header.set_title("视频转 MP4")
    header.set_subtitle("输出手机可直接编辑的 H.264 / AAC")
    win.set_titlebar(header)

    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    outer.set_margin_top(14)
    outer.set_margin_bottom(14)
    outer.set_margin_start(16)
    outer.set_margin_end(16)
    win.add(outer)

    # ---- 1. 文件列表
    box1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    outer.pack_start(box1, True, True, 0)

    lbl1 = Gtk.Label(label="<b>1. 要转换的视频</b>（可直接把文件拖到窗口里）",
                     use_markup=True, xalign=0)
    box1.pack_start(lbl1, False, False, 0)

    list_scroll = Gtk.ScrolledWindow()
    list_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    list_scroll.set_min_content_height(180)
    list_scroll.set_shadow_type(Gtk.ShadowType.IN)
    box1.pack_start(list_scroll, True, True, 0)

    listbox = Gtk.ListBox()
    listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
    listbox.set_placeholder(Gtk.Label(label="还没有添加文件", xalign=0.5))
    list_scroll.add(listbox)

    row_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    btn_add = Gtk.Button(label="添加文件…")
    btn_adddir = Gtk.Button(label="添加文件夹…")
    btn_remove = Gtk.Button(label="移除选中")
    btn_clear = Gtk.Button(label="清空")
    for b in (btn_add, btn_adddir, btn_remove, btn_clear):
        row_btns.pack_start(b, False, False, 0)
    box1.pack_start(row_btns, False, False, 0)

    # ---- 2. 保存位置
    box2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    outer.pack_start(box2, False, False, 0)
    lbl2 = Gtk.Label(label="<b>2. 保存位置</b>", use_markup=True, xalign=0)
    box2.pack_start(lbl2, False, False, 0)

    row_out = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    entry_out = Gtk.Entry()
    entry_out.set_text(state["outdir"])
    entry_out.set_hexpand(True)
    btn_browse = Gtk.Button(label="选择…")
    btn_desktop = Gtk.Button(label="桌面")
    row_out.pack_start(entry_out, True, True, 0)
    row_out.pack_start(btn_browse, False, False, 0)
    row_out.pack_start(btn_desktop, False, False, 0)
    box2.pack_start(row_out, False, False, 0)

    # ---- 3. 画质
    box3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    outer.pack_start(box3, False, False, 0)
    lbl3 = Gtk.Label(label="<b>3. 画质</b>", use_markup=True, xalign=0)
    box3.pack_start(lbl3, False, False, 0)
    combo = Gtk.ComboBoxText()
    for key, (label, _crf) in QUALITY.items():
        combo.append(key, label)
    combo.set_active_id(state["quality"] if state["quality"] in QUALITY else "normal")
    box3.pack_start(combo, False, False, 0)

    hint = Gtk.Label(xalign=0)
    hint.set_markup("<small>保持原分辨率与帧率 · 2 秒关键帧（便于剪辑定位）· faststart（秒开可拖）· 轻度降噪</small>")
    hint.get_style_context().add_class("dim-label")
    outer.pack_start(hint, False, False, 0)

    # ---- 进度
    prog = Gtk.ProgressBar()
    prog.set_show_text(False)
    outer.pack_start(prog, False, False, 0)
    status = Gtk.Label(label="就绪", xalign=0)
    status.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    outer.pack_start(status, False, False, 0)

    # ---- 操作按钮
    row_act = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    outer.pack_start(row_act, False, False, 0)
    btn_start = Gtk.Button(label="开始转换")
    btn_start.get_style_context().add_class("suggested-action")
    btn_open = Gtk.Button(label="打开保存位置")
    btn_open.set_sensitive(False)
    row_act.pack_start(btn_start, False, False, 0)
    row_act.pack_start(btn_open, False, False, 0)

    # ---- 日志
    exp = Gtk.Expander(label="详细日志")
    outer.pack_start(exp, False, False, 0)
    log_scroll = Gtk.ScrolledWindow()
    log_scroll.set_min_content_height(90)
    log_scroll.set_shadow_type(Gtk.ShadowType.IN)
    log_view = Gtk.TextView()
    log_view.set_editable(False)
    log_view.set_monospace(True)
    log_buf = log_view.get_buffer()
    log_scroll.add(log_view)
    exp.add(log_scroll)

    def log(msg):
        end = log_buf.get_end_iter()
        log_buf.insert(end, msg + "\n")
        mark = log_buf.create_mark(None, log_buf.get_end_iter(), False)
        log_view.scroll_mark_onscreen(mark)

    # ---- 列表渲染
    def refresh_list():
        for child in listbox.get_children():
            listbox.remove(child)
        for p in state["files"]:
            row = Gtk.ListBoxRow()
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hb.set_margin_top(4)
            hb.set_margin_bottom(4)
            hb.set_margin_start(8)
            name = Gtk.Label(label=os.path.basename(p), xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            name.set_max_width_chars(52)
            try:
                size_txt = fmt_size(os.path.getsize(p))
            except OSError:
                size_txt = "无法读取"
            detail = Gtk.Label(label=size_txt, xalign=1)
            detail.get_style_context().add_class("dim-label")
            hb.pack_start(name, False, False, 0)
            hb.pack_end(detail, False, False, 0)
            row.set_tooltip_text(p)
            row.add(hb)
            row.show_all()
            listbox.add(row)
        listbox.show_all()
        btn_start.set_sensitive(bool(state["files"]) and not state["running"])
        lbl1.set_markup("<b>1. 要转换的视频</b>（可直接把文件拖到窗口里）%s"
                        % ("" if not state["files"] else "  已选 %d 个" % len(state["files"])))

    def add_paths(paths):
        new = collect_videos(paths)
        added = 0
        for p in new:
            if p not in state["files"]:
                state["files"].append(p)
                added += 1
        refresh_list()
        if added:
            log("添加 %d 个文件" % added)

    # ---- 事件
    def on_add(w):
        dlg = Gtk.FileChooserDialog(title="选择视频文件", parent=win,
                                    action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons("取消", Gtk.ResponseType.CANCEL, "添加", Gtk.ResponseType.ACCEPT)
        dlg.set_select_multiple(True)
        f = Gtk.FileFilter()
        f.set_name("视频文件")
        for ext in sorted(VIDEO_EXTS):
            f.add_pattern("*" + ext)
            f.add_pattern("*" + ext.upper())
        dlg.add_filter(f)
        allf = Gtk.FileFilter()
        allf.set_name("所有文件")
        allf.add_pattern("*")
        dlg.add_filter(allf)
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            add_paths(dlg.get_filenames())
        dlg.destroy()

    def on_adddir(w):
        dlg = Gtk.FileChooserDialog(title="选择文件夹（含视频）", parent=win,
                                    action=Gtk.FileChooserAction.SELECT_FOLDER)
        dlg.add_buttons("取消", Gtk.ResponseType.CANCEL, "添加", Gtk.ResponseType.ACCEPT)
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            add_paths([dlg.get_filename()])
        dlg.destroy()

    def on_remove(w):
        rows = listbox.get_selected_rows()
        for row in rows:
            idx = row.get_index()
            if 0 <= idx < len(state["files"]):
                state["files"].pop(idx)
        refresh_list()

    def on_clear(w):
        state["files"] = []
        refresh_list()

    def on_browse(w):
        dlg = Gtk.FileChooserDialog(title="选择保存位置", parent=win,
                                    action=Gtk.FileChooserAction.SELECT_FOLDER)
        dlg.add_buttons("取消", Gtk.ResponseType.CANCEL, "选择", Gtk.ResponseType.ACCEPT)
        cur = entry_out.get_text().strip()
        if os.path.isdir(cur):
            dlg.set_current_folder(cur)
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            entry_out.set_text(dlg.get_filename())
        dlg.destroy()

    def on_desktop(w):
        entry_out.set_text(desktop_dir())

    def on_open(w):
        d = entry_out.get_text().strip()
        if os.path.isdir(d):
            subprocess.Popen(["xdg-open", d])

    # 拖放
    win.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
    win.drag_dest_add_uri_targets()

    def on_drop(widget, context, x, y, data, info, t):
        try:
            paths = []
            for uri in data.get_uris():
                p = GLib.filename_from_uri(uri)[0]
                if p:
                    paths.append(p)
            add_paths(paths)
        except Exception as e:
            log("拖放失败: %s" % e)
        Gtk.drag_finish(context, True, False, t)

    win.connect("drag-data-received", on_drop)

    # ---- 转换流程
    def set_running(r):
        state["running"] = r
        for b in (btn_add, btn_adddir, btn_remove, btn_clear, btn_browse,
                  btn_desktop, combo, entry_out):
            b.set_sensitive(not r)
        btn_start.set_label("停止" if r else "开始转换")
        btn_start.get_style_context().remove_class("suggested-action")
        btn_start.get_style_context().add_class("destructive-action" if r else "suggested-action")
        btn_open.set_sensitive(bool(state.get("proc_ok")))
        if r:
            btn_start.set_sensitive(True)
        else:
            btn_start.set_sensitive(bool(state["files"]))

    def on_start(w):
        if state["running"]:
            state["stop"] = True
            status.set_text("正在停止…")
            return

        outdir = entry_out.get_text().strip() or desktop_dir()
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as e:
            status.set_text("无法创建保存目录: %s" % e)
            return
        files = list(state["files"])
        if not files:
            return
        key = combo.get_active_id() or "normal"
        crf = QUALITY[key][1]
        save_config({"outdir": outdir, "quality": key})

        state["stop"] = False
        state["proc_ok"] = []
        state["err"] = []
        set_running(True)
        prog.set_fraction(0)
        status.set_text("准备中…")

        def worker():
            total = len(files)
            done_ok = 0
            t_all = time.time()
            infos = {}
            # 预探测：拿到时长用于百分比
            for i, src in enumerate(files):
                GLib.idle_add(status.set_text, "读取信息 %d/%d: %s"
                              % (i + 1, total, os.path.basename(src)))
                try:
                    infos[src] = probe(src)
                except Exception as e:
                    infos[src] = None
                    state["err"].append((src, str(e)))
                    GLib.idle_add(log, "[跳过] %s: %s" % (os.path.basename(src), e))

            reserved = set()
            for i, src in enumerate(files):
                if state["stop"]:
                    break
                info = infos.get(src)
                if info is None:
                    continue
                dst = safe_output(src, outdir, reserved)
                reserved.add(dst)
                GLib.idle_add(status.set_text,
                              "%d/%d 转码中: %s" % (i + 1, total, os.path.basename(src)))
                GLib.idle_add(log, "[开始] %s" % os.path.basename(src))
                t0 = time.time()
                last = [0.0]

                def on_prog(p, speed, _i=i, _t=total, _n=os.path.basename(src)):
                    if p is None:
                        return
                    frac = (_i + p) / _t
                    txt = "(%d/%d) %s  %d%%  %s" % (_i + 1, _t, _n,
                                                    int(p * 100), speed or "")
                    GLib.idle_add(prog.set_fraction, frac)
                    GLib.idle_add(status.set_text, txt)
                    now = time.time()
                    if now - last[0] > 1.0:
                        last[0] = now

                ok, err = convert_one(src, dst, crf, info, on_prog,
                                      lambda: state["stop"])
                if ok:
                    done_ok += 1
                    state["proc_ok"].append(dst)
                    GLib.idle_add(log, "[完成] %s  %.1f MB  %.0fs" % (
                        os.path.basename(dst),
                        os.path.getsize(dst) / 1048576, time.time() - t0))
                else:
                    if err == "已取消":
                        GLib.idle_add(log, "[取消] %s" % os.path.basename(src))
                    else:
                        state["err"].append((src, err))
                        GLib.idle_add(log, "[失败] %s: %s" % (os.path.basename(src), err))

            elapsed = time.time() - t_all
            def finish():
                set_running(False)
                prog.set_fraction(1.0 if done_ok else 0.0)
                if state["stop"]:
                    status.set_text("已停止：成功 %d 个，失败/跳过 %d 个"
                                    % (done_ok, len(state["err"])))
                else:
                    status.set_text("完成 %d 个文件，用时 %.0f 秒，保存在 %s"
                                    % (done_ok, elapsed, outdir))
                if done_ok:
                    btn_open.set_sensitive(True)
                    state["outdir"] = outdir
                return False
            GLib.idle_add(finish)

        threading.Thread(target=worker, daemon=True).start()

    btn_add.connect("clicked", on_add)
    btn_adddir.connect("clicked", on_adddir)
    btn_remove.connect("clicked", on_remove)
    btn_clear.connect("clicked", on_clear)
    btn_browse.connect("clicked", on_browse)
    btn_desktop.connect("clicked", on_desktop)
    btn_start.connect("clicked", on_start)
    btn_open.connect("clicked", on_open)
    win.connect("destroy", Gtk.main_quit)

    # 命令行传入的文件（从桌面图标拖入视频时 %F 会传进来）
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args:
        add_paths(args)
    refresh_list()
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    if "--cli" in sys.argv:
        sys.exit(cli(sys.argv))
    if os.name == "nt":
        from windows_gui import run
        sys.exit(run())
    sys.exit(run_gui())
