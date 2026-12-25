# 视频转 MP4（Video2MP4）

把 FPV 眼镜录下来的 AVI 等视频批量转成可直接导入剪辑软件的 MP4。Windows 下带图形界面，也可以当命令行工具使用。

## 为什么做这个工具

我的 FPV 眼镜录出来的视频是 AVI 格式，直接拖进剪辑软件不方便。为了把这些素材快速变成通用的 MP4，我描述需求、让 AI 帮我写代码，做了这个只给自己用的小工具。

## 能解决什么问题

- **AVI 等格式一键转 MP4**：支持文件或整个目录批量加入，显示读取、转码进度和每个文件的状态。
- **剪辑友好的输出**：H.264 High / `yuv420p`、2 秒关键帧、`faststart`，AAC 音频；兼容性优先，而不只是换个扩展名。
- **尽量保住原片信息**：全范围（`yuvj*`）转电视范围，色彩矩阵统一到 BT.709；异常音频（超过 2 声道转为立体声、异常采样率归一到 44.1 kHz）。
- **自动处理模拟采集噪点**：轻度时域降噪，抑制模拟采集产生的色度噪点。
- **三档质量**：高画质（CRF 20）、标准（CRF 23）、小体积（CRF 26），也可在命令行自定义 CRF。
- **不覆盖原文件**：输出重名时自动追加 `(2)`、`(3)`…；失败或取消时程序会尝试删除未完成的输出。
- **任务可控**：可添加文件 / 文件夹、移除或清空列表、选择输出目录。转换在后台线程进行，可取消，程序会记住上次的输出目录和质量选项。

当前只取首条视频轨和可选的首条音轨，字幕轨、数据轨和多音轨不会写入成片。这是一个自用工具，没有追求完整的转码器功能矩阵。

## 环境要求

- Python 3（Windows 图形界面使用自带的 Tkinter；Linux 图形界面另需 PyGObject / GTK）
- **FFmpeg 与 ffprobe**（本仓库不包含这两个可执行文件）

程序按以下顺序查找 `ffmpeg` / `ffprobe`：

1. 源码运行时：程序目录下的 `windows-runtime/bin/`（Windows）或 `runtime/bin/`（其他系统），打包运行时为 `runtime/bin/`；
2. 否则从 `PATH` 中查找。Windows 下即需要 `ffmpeg.exe`、`ffprobe.exe` 在 `PATH` 里，或放入 `windows-runtime\bin\`。

## 使用方法

### Windows 图形界面

```powershell
python app.py
```

也可以通过拖拽文件到程序图标等方式把输入文件作为参数传入：

```powershell
python app.py "D:\footage\flight01.avi"
```

在窗口中点击添加文件或文件夹，选择输出目录和质量后开始转换。程序默认把输出目录设为桌面（可在界面中修改）。

### 命令行

```text
python app.py --cli 文件或目录 [更多输入…] --out 输出目录 [--crf 23]
```

- `--crf` 不填时使用默认的 23；数字越小画质越高、文件越大。
- 输入可以同时给多个文件或目录；目录会被递归扫描。

程序配置保存于 `%LOCALAPPDATA%\video2mp4\config.json`（Windows）或 `$XDG_CONFIG_HOME/video2mp4/config.json`（其他系统）。

## 目录结构

```text
.
├── app.py          # 核心：探测、参数构造、批量任务和 CLI
├── windows_gui.py  # Windows Tkinter 深色界面
├── icon.ico
└── icon.svg        # 图标源文件
```

## 说明

- 已通过 Python 语法检查；仓库没有附带自动化转码测试或 FFmpeg 二进制。实际转码请在本机准备好 FFmpeg 后验证。
- 本项目为个人自用工具，在 AI 辅助下编写；仓库未附开源许可证。FFmpeg 是独立项目，请遵守其许可。
