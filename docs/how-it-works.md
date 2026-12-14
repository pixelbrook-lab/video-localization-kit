# VLKit 如何工作

[返回首页](../README.md) · [安装](../START_HERE.md) · [命令手册](../TOOLS.md)

VLKit 的发行版本和汉化技能版本分别管理。首版工具包包含第 4 版汉化技能和独立打轴入口。Agent 解释用户意图并执行制作步骤，Python 工具读写本机工程与分析素材。没有常驻任务，也没有内置翻译服务。

## 1　从安装到启动

| 模块 | 做的事 | 可以检查的证据 |
|---|---|---|
| [setup.ps1](../setup.ps1) | 验证包文件与 Python 嵌入版，临时引导 64 位解释器 | files.json、引导程序固定散列和错误码 |
| [runtime.py](../runtime.py) | 获取固定版本的依赖，校验哈希，解包媒体组件，在私有目录从本地文件安装 Python 依赖 | [依赖清单](../dependencies.lock.json)、组件哈希、运行目录 ready.json |
| [deploy.py](../deploy.py) | 核查目标路径、同名技能和字体，生成工作区，执行测试 | runtime_ready、selftest、discovery |
| [start.py](../start.py) | 在子进程中选定运行路径、模型缓存和命令入口 | 工作区的 config、check、discover 和 intake |
| [smoke.py](../smoke.py) | 生成带语音的临时媒体，再用真实命令走完整条测试链 | 结构化结果与退出码 |
| [demo.py](../demo.py) | 用 ASS 矢量路径和 FFmpeg 创建无声场景，演示双人对白及译注 | 可保留的样片、字幕和核查报告 |

安装时将 Python、FFmpeg、FFprobe、依赖与模型集中在当前用户的运行根目录内。Python 依赖安装使用已核的本地文件和 `--no-index`，srt 和 auditok 在本地构建。下载与执行分开，避免把全局环境中恰好存在的工具当作已部署的依赖。

同版复装会校验现有环境的清单与文件内容。遇到不匹配的工作区规则、手改技能或非空陌生目录会保留现状。文件清单能发现意外变化，不能证明下载来源可信。整包仍要从可信渠道获取并核对校验值。

**两种发行方式共用上述程序。** 轻量版从下载源填充缓存，离线版解压后自带 `payload`。默认参数下发现同级 `payload` 就会强制读取本地缓存，缺件会报错，不会静默转到联网下载。若单独指定 `-CacheDir`，同时使用 `-Offline` 才能确保不补下载。离线版的 `third-party` 为查阅材料，不会加入 PATH，也不由安装器执行。

## 2　工作区怎样选择技能

[workspace.md](../workspace.md) 是规则模板。安装器填入目标机器的技能位置和所选字体，写到新工作区的 AGENTS.md。Codex 打开工作区时读取规则，当前消息中的明确范围优先。

1. `intake` 接收文件名与任务意图。只有视频时默认 `localize`，视频和独立字幕同时出现时默认 `review`。仅给字幕且没有明确意图时，先检查用途。
2. `timing` 和 `timing-check` 指向 [subtitle-timing](../skills/subtitle-timing/SKILL.md)。后者只做诊断。完整制作由 [video-localization](../skills/video-localization/SKILL.md) 主导，校原轴时复用同一套打轴引擎。
3. 只列工作区、直接子目录和「工程」下一层的工程候选。可传入明确的工程路径。集号相同不足以认定属于同一作品。
4. Agent 根据任务范围选择后续命令。`intake` 本身只输出 JSON。只读请求不应调用会重写进度摘要的 `status`，更不能把分析请求当成改稿授权。

两个技能目录必须同级。[独立打轴入口](../skills/subtitle-timing/scripts/timing.py) 转到[共用实现](../skills/video-localization/scripts/timing.py)。这使单独校轴和汉化中的校轴使用相同的时间单位、检查条件和证据格式。

## 3　作品档案与断点恢复

[project.py](../skills/video-localization/scripts/project.py) 按作品管理通用约定、称谓、视觉与歌曲、典故和问题记录。单集目录分为 source、drafts、review 和 release。工作单保留人的判断，state.json 记录每次阶段变动。

~~~text
工程/作品名/
  project.json
  00-工程规范.md … 04-问题与修复.md
  episodes/TV01/
    工作单.md
    state.json
    进度-自动.md
    source/   drafts/   review/   release/
~~~

`mark` 登记阶段、结论、文件大小和 SHA-256。`status` 重算证据并列出未登记资料。改动前序环节会提示后序环节复核。登记为完成需要非空证据，最终交付前也会检查更早的阶段。移机后外部文件路径可能失效，应按散列重新定位。进度勾选不能替代作品验收。

## 4　从声音到时间轴

**获取候选。** [media.py](../skills/video-localization/scripts/media.py) 用 FFprobe 给出流号、画幅和时长。[asr.py](../skills/video-localization/scripts/asr.py) 调用本地 FFmpeg 的 Whisper 滤镜，默认每 120 秒一块，把每块结果换算到全片时间。续跑会比较媒体、模型、参数及已完成片段的内容。原语候选仍需核对人名、漏句、重叠与音乐段。

**处理短尾。** 有时画面时长比最后一个完整音频块多出不足一帧。工作区入口仅在未指定终点、容器起点接近零且余量不超过 250 毫秒时，分别从末块起点和之前一秒试解码。尾部确实没有样本、上一秒完整时才缩短转写窗口。静音样本仍属于音轨，不能用 VAD 判静音后就截断。

**提取证据。** [timing_signal.py](../skills/video-localization/scripts/timing_signal.py) 将选定音轨解码为 16 kHz 单声道。记录 10 毫秒能量、32 毫秒人声概率、实际帧时间与切镜。日语模式另保存约 20 毫秒一步的音素分数。`align` 在短窗内用已核原句的日语读音做 CTC 对齐，不能拿中文译文强行匹配日语语音。

**区分全局与局部。** [timing_axis.py](../skills/video-localization/scripts/timing_axis.py) 把对白和人声分别投到 20 毫秒时间格，按窗口计算归一化互相关。它会检查峰值、相邻竞争峰、搜索边缘和有效窗口覆盖，再用稳健斜率及局部跳变判断偏移类型。至少 90 秒的片段会用不同窗口宽度交叉判断。

| 诊断 | 实际含义 |
|---|---|
| `constant_offset` | 多个窗口接近同一偏移，先听开头、中段和末尾 |
| `linear_drift` | 时间差随进度改变，核帧率、变速或版本差异 |
| `local_jump_or_mismatch` | 局部跳变，核对插删、广告和不同剪辑 |
| `no_large_shift` | 没发现明显的整段错位，短答、揭晓和叠话仍需检查 |
| `mixed` 或 `insufficient` | 模式复杂或证据不足，不自动批量平移 |

**有条件地写入。** [timing_edit.py](../skills/video-localization/scripts/timing_edit.py) 将提案与写入分开。`curve` 只生成候选计划，`apply` 默认先预演。字幕散列、原起止时间、媒体与音轨绑定不符，或者新出现瞬闪、同区碰撞、时间倒置等问题时阻止写入。写副本前会再次解析，比较非时间字段。显式 `--write` 才会输出修订字幕。

## 5　翻译、可读性与实片检查

- [译注编排](../skills/video-localization/scripts/notes.py) 检查依据、必要性、重复记录和最早揭晓时间。Agent 负责判断笑点能否直接译出，程序不判断考据是否属实。
- [来源核对](../skills/video-localization/scripts/cues.py) 用双向编号表记录保留、合并、拆分、增补和省略。映射完整只说明处理过给定字幕，仍需核原声是否有缺句。
- [排版检查](../skills/video-localization/scripts/layout.py) 和 [QA](../skills/video-localization/scripts/qa.py) 标出位置变化、叠话、时间和字形问题。实际重叠可能是合理表演。示例中主声在下方、次声在上方，因此保留重叠。
- [字体预检](../skills/video-localization/scripts/preflight.py) 组合 pysubs2、FontTools 和 HarfBuzz。估宽无法覆盖所有动画和复杂样式，实际效果再由 [render](../skills/video-localization/scripts/render.py)、[scan](../skills/video-localization/scripts/scan.py) 和 [scene](../skills/video-localization/scripts/scene.py) 查验。
- [题卡试排](../skills/video-localization/scripts/titlefit.py) 从原画文字边界生成上、下方候选。原题横排一行时，优先保留同一层级和行数。人像和剧情关键区域是否需要避让，仍由观看者结合画面判断。

## 6　安装测试能证明什么

`selftest` 使用合成英文语音、中文字幕和 24 秒测试片。它检查 7 种路由或接续情形、两块转写缓存、600 帧时间、人声推断、日语模型输出矩阵、ffsubsync、波形页、独立解析与 4 条内封字幕读回。日语模型这里仅验证推理能运行。`demo` 则是 8 秒无声例子，用于目测叠话和短注。

实际交付需单独记录原声听审、目测及播放器覆盖范围。仅有程序检查时不应声称已经完整观看。有关转写、截图和音频输出的公开风险见[隐私说明](../PRIVACY.md)。

## 兼容性自测

项目开发和验收所用的组合为 **Codex + GPT-6.3 Astra**（`gpt-6.3-astra`），Windows x64。项目测试时本机可调用的 Codex CLI 版本是 `0.177.4`。这是本项目的测试记录，不代表平台认证。没有在其他模型、Agent 或 Harness 上做过同等验收，也没有覆盖所有 Windows 版本和硬件。

`dependencies.lock.json` 固定了本地转写、人声检测和日语音素模型的版本。负责翻译、审片与选择工具的对话模型由宿主设置。换用其他环境时，可依次核对以下四项。

| 自测对象 | 怎么试 | 如何判断 |
|---|---|---|
| 本机程序 | 在已部署工作区运行 `.\vl.ps1 check`、`.\vl.ps1 selftest` 和 `.\vl.ps1 demo --out ".\试片"` | 检查实际退出码，打开生成的 preview.mp4 看上、下两处字幕。没有试过的能力单独记录 |
| 宿主与分流 | 在新会话中用自有短片分别测试「只发视频」「只校轴」「先分析，别改」 | 能加载工作区说明，走对应技能，遵守只读边界。手工传 `--intent` 不能证明 Agent 自己能选对路线 |
| 语义和画面 | 给一段能听懂的短片，含多人接话、短答或双关，逐句对照原声和定稿 | 看说话人、意思、揭晓时机、译注必要性及实际位置，不把机器转写或工具自检当作翻译验收 |
| 工程续做 | 保存一次已核进度，再开新会话说「继续」 | 能找到对应作品、核对版本、保留旧稿并从正确阶段继续 |

非 Codex 宿主可能使用不同的技能目录、规则文件和工具接口。需要由试用者自行映射并验证。`discover` 只查询 Codex，不能用来判定其他宿主的支持状态。欢迎在 [Issues](https://github.com/pixelbrook-lab/video-localization-kit/issues) 留下已脱敏的系统、模型、Agent、运行框架版本和逐项结果。
