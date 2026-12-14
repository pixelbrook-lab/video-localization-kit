# 工作区命令手册

先按 [安装说明](START_HERE.md) 完成部署。在专用工作区根目录运行 `.\vl.ps1`。工具通过启动器使用私有 Python、FFmpeg 和模型。下文使用 PowerShell。技能参考文档中的 VL 对应 `.\vl.ps1`，TL 对应 `.\vl.ps1 timing`。

## 从演示片学会预演改轴

### 1　生成样片

~~~powershell
.\vl.ps1 demo --out ".\演示"
.\vl.ps1 probe ".\演示\sea.mkv"
.\vl.ps1 index ".\演示\sea.ass" --out ".\演示\核对表.tsv"
~~~

样片输出包含 `dialogue.ass` 对白母版、`notes.json` 译注计划、`sea.ass` 带注释的成稿、`frames` 实际渲染帧和 `preview.mp4`。另有一份无字的 `sea.mkv`，没有音轨，不能拿它判断真实发声。打开 `qa.json` 可以看到第 2 条为上方插话，`parallel_speech` 提醒审片者核对两位说话人的关系。

### 2　只移动一句对白

以下只适用于刚生成、没有手动修改的演示稿。新版第 3 条的起始时间后移 100 毫秒，结束时间不变。用成稿的 SHA-256 锁定版本。实际作品要在核对原声后再写计划，不能把示例偏移量套到正式字幕上。

~~~powershell
$report = Get-Content -LiteralPath ".\演示\qa.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$plan = @{
    subtitle_sha256 = $report.sha256
    duration_ms = 8000
    edits = @(
        @{
            id = 3
            from_ms = @(4000, 7800)
            to_ms = @(4100, 7800)
            reason = "教学示例，将第 3 条推迟 100 毫秒"
        }
    )
}
$plan | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 -LiteralPath ".\演示\edits.json"
.\vl.ps1 timing apply ".\演示\sea.ass" ".\演示\edits.json" --out ".\演示\dry.json"
~~~

检查 `dry.json`。预演成功应得到 `edited = 1`、`blocks = 0` 和 `written = false`。确认条目、时间与文字后，才在命令中加入 `--write` 输出新文件。

~~~powershell
.\vl.ps1 timing apply ".\演示\sea.ass" ".\演示\edits.json" --write ".\演示\revised.ass" --out ".\演示\applied.json"
.\vl.ps1 index ".\演示\revised.ass" --out ".\演示\修订后.tsv"
~~~

原稿保持不变。两个输出路径都必须是新路径。时间计划使用毫秒，ASS 按 10 毫秒量化，SRT 按 1 毫秒量化。带动画标签、位置移动、歌词或题卡的事件需单独处理。写入时间轴副本需要支持硬链接的文件系统，建议使用本机 NTFS。

## 处理一个真实项目

下文的 `episode.mkv`、流号、集号、时间位置和工程名都是示例。先用 `probe` 确定实际轨道。流号是 FFprobe 显示的全局索引，绝不能假设某个固定数字代表原声。

### 先判用途与工程

~~~powershell
.\vl.ps1 check
.\vl.ps1 intake ".\episode.mkv"
.\vl.ps1 intake ".\episode.mkv" ".\existing.ass" --intent timing-check
.\vl.ps1 probe ".\episode.mkv"
~~~

`intake` 只读。可传入 `auto`、`localize`、`translate`、`timing`、`timing-check`、`analyze`、`review`、`continue`、`other`。入口只接收 Agent 已确认的意图和文件列表，输出建议路线、工程候选和少量轨道元数据。先检查同名作品、不同季、重剪版与语言版本。

新工程先执行 `init`。已有工程使用 `status` 核实登记的证据并刷新进度文档。用户只要分析时不要运行会写入工程的命令。

~~~powershell
$project = ".\工程\海边来信"
.\vl.ps1 init $project TV01 --title "海边来信"
.\vl.ps1 probe ".\episode.mkv" --out ".\probe.json"
.\vl.ps1 mark $project TV01 source partial --note "已取得轨道表，尚待核原声和片尾" --files ".\probe.json"
.\vl.ps1 status $project TV01
.\vl.ps1 intake ".\next.mkv" --intent continue --project $project --episode TV02
~~~

### 分离字幕或取得转写候选

有可用的文本字幕轨时，按其编码选择对应的扩展名。下面假设第 2 号轨是 ASS。无现成字幕时，核对音轨语言后选择 `asr`，下面假设日语原声流号为 1。两条路线按需选用。

~~~powershell
.\vl.ps1 extract ".\episode.mkv" --stream 2 --out ".\source.ass"
.\vl.ps1 asr ".\episode.mkv" --stream 1 --language ja --out ".\asr-v1"
~~~

`asr-v1\candidate.srt` 只是一份原语候选。保持此文件和分段 JSON 不变，在独立草稿中修订。相同输入和参数可复用已校验片段。换音轨、模型、窗口或片源时改用新目录。硬字幕与位图字幕需要另行看图识别。

### 对照原声与字幕

以下假设视频流为 0、日语原声为 1、已有中文字幕为 `zh.ass`。只有日语素材才使用 `--ja`。`--crosscheck` 在本地用 ffsubsync 交叉检查整体时间偏差。

~~~powershell
.\vl.ps1 timing extract ".\episode.mkv" --stream 0 --audio-stream 1 --ja --out ".\features"
.\vl.ps1 timing audit ".\zh.ass" --evidence ".\features" --crosscheck ".\episode.mkv" --out ".\audit.json"
.\vl.ps1 timing review ".\features" ".\audit.json" --out ".\waveform.html"
~~~

`offset_ms` 为正表示字幕要往后移，负值表示提前。先读 `diagnosis`、`window_verdict` 和 `crosscheck.status`，再看具体窗口与波形。缺乏证据或不同窗口结论冲突时不要整片平移。实际修订计划要绑定源字幕、视频散列和音轨，运行 `timing apply` 时传相应的 `--evidence`。详见 [打轴、区间修订与日语音素对齐](skills/video-localization/references/timing.md)。

### 验收正式稿

~~~powershell
$font = (Get-Content -LiteralPath ".\.vl\config.json" -Encoding UTF8 -Raw | ConvertFrom-Json).font
.\vl.ps1 qa ".\zh.ass" --font $font --out ".\qa.json"
.\vl.ps1 proof ".\zh.ass" --font $font --out ".\proof.json"
.\vl.ps1 render ".\episode.mkv" ".\zh.ass" --stream 0 --font $font --at 12 36 78 --out ".\frames"
.\vl.ps1 scan ".\episode.mkv" ".\zh.ass" --stream 0 --font $font --out ".\scan.json"
~~~

- 字体和渲染要使用实际文件。可重复传入 `--font`，把片名、注释和歌词使用的字体也提供给工具。`qa` 的 errors 和 review 分开看。
- 需要逐条核对来源时，给 `qa` 同时传 `--source` 和 `--map`。制表符表头为 `source`、`target`、`action`、`reason`。编号从 1 开始，多条以逗号分隔，动作用 keep、merge、split、regroup、omit、add。每条原文和译文都应只登记一次。
- `proof` 用独立解析器核事件，再用真实字体估宽。`scan` 对照实际帧时刻检查字幕像素与触边风险。同一时刻多条文字需要用 `scene` 检查分区，并目看成片。
- `blind`、`recall`、`repeat`、`sheets`、`reel` 的示例见[续集与回看](skills/video-localization/references/review.md)。[标题试排](skills/video-localization/references/title.md)说明如何取得原题的上下候选。[译注指南](skills/video-localization/references/language.md)包含 JSON 格式和揭晓时间。
- 每条工具命令可用 `--help` 查具体参数。`.\vl.ps1 doctor` 与 `.\vl.ps1 timing doctor` 列出组件，`.\vl.ps1 check` 会综合检查并返回失败状态。`.\vl.ps1 discover` 单独查询 Codex，缺失或冲突返回 3。多数检查失败返回 2 或其他非零码，对照实际报告判断。mpv、Aegisub、MKVToolNix、Playwright 与批量 OCR 均为可选外部能力。

## 运行组件与来源

仓库带同级的 video-localization 4.0 和 subtitle-timing。生成的启动器和工作区与技能目录分开。原始软件下载、模型及字体的许可各不相同。请保留随附声明并在再次分发前核对对应条款。

| 组件 | 用途及来源 |
|---|---|
| Python 3.12.10 x64 嵌入版 | [python.org](https://www.python.org/downloads/release/python-31210/)，专用解释器 |
| FFmpeg 和 FFprobe 9.0.2 full build | [Gyan 发布页](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) · [FFmpeg 源码](https://ffmpeg.org/releases/) · [构建说明](https://www.gyan.dev/ffmpeg/builds/)，只提取本地处理所需的两个程序 |
| 7zr 26.04 | [7-Zip 发布页和源码](https://github.com/ip7z/7zip/releases/tag/26.04)，解开固定的 FFmpeg 归档 |
| Whisper small q5_1 | [多语言转写模型](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1)，使用 FFmpeg 的 whisper 滤镜 |
| Silero VAD 6.3 | [PyPI 发布页](https://pypi.org/project/silero-vad/6.3/)，仅提取 ONNX 模型，不安装 PyTorch |
| 日语 HuBERT CTC v4 Q4 | [模型及词表](https://huggingface.co/air-air/japanese-hubert-base-phoneme-ctc-v4-ONNX/tree/a36617c5fbf7cfde02caa067716961c03cf4d87e)，核有依据的日语发声时点 |
| Noto Sans CJK SC | [Noto CJK](https://github.com/notofonts/noto-cjk/tree/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans)，SIL Open Font License 1.1 |
| ffsubsync、NumPy、ONNX Runtime、OpenCV、Pillow、pysubs2、FontTools、HarfBuzz 等 | [PyPI](https://pypi.org/)，具体包和版本见清单。包含安装到独立工具目录的 [msvc-runtime 发行包](https://pypi.org/project/msvc-runtime/14.51.36231/)。用核验后的本地文件安装，srt 与 auditok 在本地构建 |

完整离线版包含 39 项安装输入。许可、上游来源及相关源码的查阅方式见[第三方组件说明](THIRD_PARTY.md)。

安装与自检使用合成素材。处理实际文件时，在线 Agent 接收到的文字和画面按所选服务的数据政策处理。
