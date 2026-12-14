# VLKit · 影视字幕汉化与打轴

把一部片子的**翻译、校时、排版和审片**放进同一个 Codex 工作区。新作品先建人物表和制作规范，后续各集沿用已确认的译名与样式。已有 ASS 或 SRT 时，也能只查时间轴，保留对白和特效。

> **实测环境　Codex + GPT-6.3 Astra（`gpt-6.3-astra`） · Windows x64**
>
> 本项目在这套环境下完成开发和验收。其他模型、Agent 或 Harness（智能体运行框架）尚未验证，请自行测试，欢迎[反馈结果](https://github.com/pixelbrook-lab/video-localization-kit/issues)。工具包不指定或切换你的对话模型。安装自检通过，也要另验任务分流、翻译和审片效果。

[**下载完整离线版**](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/VLKit-Windows-x64-Offline.zip)　·　[下载轻量联网版](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/VLKit-Windows-x64.zip)　·　[安装说明](START_HERE.md)　·　[命令手册](TOOLS.md)　·　[实现原理](docs/how-it-works.md)

![VLKit 合成演示。左图的主对白位于底部，插话单独放在上方。右图的顶部短注解释日语双关。](docs/demo.png)

*同一段无声示例的第 2 秒和第 6 秒。灯塔、海面和台词由示例脚本生成，字幕由 FFmpeg 和 libass 实际渲染。*

## 第一次使用

需要 Windows 10 或 11 x64、64 位 PowerShell 5.1 或 7，以及能操作本机的 Codex。建议预留 **3 GB** 空间。无需预装 Python、FFmpeg 或独立显卡。两个安装包任选一个。

| Windows x64 发行包 | 适用场景 | 核对下载 |
|---|---|---|
| [完整离线版](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/VLKit-Windows-x64-Offline.zip) · 约 553 MiB | 已带齐 39 项依赖、模型、字体及许可资料。适合换机或网络受限的电脑 | [离线版 SHA-256](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/SHA256SUMS-Offline.txt) |
| [轻量联网版](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/VLKit-Windows-x64.zip) · 约 278 KiB | 首次安装时下载约 528 MiB 的依赖，可复用已校验的缓存 | [联网版 SHA-256](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest/download/SHA256SUMS.txt) |

**离线版完整解压后直接运行 `.\setup.ps1`。** 安装器自动识别同目录下的 `payload`。也可以显式运行 `.\setup.ps1 -Offline`。离线范围包括本地工具、语音模型和样片自检。Codex 客户端与翻译大模型由使用者提供，在线服务仍需要联网。

**交给 Agent 安装**　下载上方 ZIP，把文件路径连同这句话发给 Codex。

> 请完整解压这个 ZIP，按 START_HERE.md 在当前用户下安装两套技能、配套工具和模型，建立影视汉化专用工作区。完成样片自检与技能发现检查后，告诉我工作区位置。在这里我只发视频就按简中汉化处理，已有工程先续做，有明确要求时按本次要求来。

**自己安装**　从 [Releases](https://github.com/pixelbrook-lab/video-localization-kit/releases/latest) 下载 ZIP 和对应的校验文件，按[安装说明](START_HERE.md)核对散列，在解压目录运行下面的命令。

~~~powershell
.\setup.ps1
~~~

看到 `runtime_ready`、`selftest.passed` 和 `discovery.verified` 均为 `true` 后，在 Codex **打开安装器输出的工作区并新建会话**。默认目录为 `$HOME\影视汉化工作区`。若找不到 Codex 命令行，按[安装说明](START_HERE.md)核实技能发现状态。源代码克隆后也可直接运行同一个安装器。

## 先用 8 秒样片试试

在新工作区中执行下面两行。无需提供自己的文件。

~~~powershell
.\vl.ps1 demo --out ".\示例"
Invoke-Item -LiteralPath ".\示例\preview.mp4"
~~~

打开 `示例\sea.ass` 可以看到主对白、副声和译注三个样式。`qa.json` 会提示第 2 条与第 1 条重叠了 1.9 秒。这是特意安排的插话。工具标出需要核对的位置，是否保留交给审片者判断。示例还会输出 `proof.json`、`scan.json` 和两张实际渲染帧。重复运行时请换一个新目录。

## 日常怎么说

| 在专用工作区给出的任务 | Agent 对应的工作 |
|---|---|
| 只发一个本地视频或路径 | 查作品、字幕轨、原声与工程，默认制作简中外挂 ASS |
| “接着做下一集” | 核实季、集与版本，继承称谓和版式，复查片头片尾 |
| “继续上次那一集” | 核对登记文件、未完成阶段和未登记的草稿 |
| “字幕越到后面越慢，先分析” | 只检查是否存在漂移、偏移或剪辑差异，给出时间码 |
| “只校轴，别动台词” | 校验原稿与方案，预演后另写副本，保留原文、样式和效果 |
| “这句日语双关要不要解释？” | 对照语境和揭晓时点，能在对白里表达就直接译，必要时再加短注 |
| “只总结剧情” | 按明确要求处理，不进入字幕制作 |

默认规则只在专用工作区内生效。它依赖 Agent 读取 `AGENTS.md` 并理解本次要求，没有后台目录监听。只把视频拷到文件夹里不会自动执行任务。

换用其他模型或运行框架时，请先看[兼容性自测](docs/how-it-works.md#兼容性自测)。Windows 安装器和 `discover` 命令按 Codex 的目录及接口实现，其他宿主可能需要手动适配。

## 两个技能如何配合

[`video-localization`](skills/video-localization/SKILL.md) 管理作品档案、听译、中文表达、译注、题卡、排版和交付。[`subtitle-timing`](skills/subtitle-timing/SKILL.md) 负责原声建轴、偏移诊断、逐句修订与回看。两者共用一个打轴引擎，请保留两个同级目录。

~~~mermaid
flowchart TD
    A["素材与本次要求"] --> B{"任务范围"}
    B -->|汉化或续做| C["核对作品规范、集号与已有成果"]
    B -->|只查同步或改轴| E["提取人声、镜头与时间证据"]
    B -->|只分析| H["诊断与建议，保留原稿"]
    C --> D["核音轨与字幕轨，按需分段转写"]
    D --> E
    E --> F{"需要制作字幕吗"}
    F -->|需要| G["翻译、译注与 ASS 排版"]
    F -->|仅校轴| I["预演变更并另存副本"]
    G --> J["结构检查、逐帧渲染与人工复核"]
    I --> J
    J --> K["交付与工程登记"]
~~~

本地程序提供转写候选、波形、字幕读写、渲染和诊断。角色语气、双关、漏译与镜头效果仍需 Agent 或审片者判断。**样片通过只证明工具链可运行。** 实际作品应另行说明听过、看过和仅做程序检查的范围。

## 查阅与维护

- [安装与迁移](START_HERE.md) 包含无人值守参数、离线缓存、冲突处理与卸载。
- [命令手册](TOOLS.md) 给出从查轨到质检的示例和各组件来源。
- [核心实现](docs/how-it-works.md) 解释时间轴判断、工程续做、原声边界和复验方法。
- [隐私](PRIVACY.md)说明哪些输出可能包含台词、路径或原声。[第三方组件](THIRD_PARTY.md)列出离线版包含的材料、许可和源码位置。
- [开发与测试](https://github.com/pixelbrook-lab/video-localization-kit/blob/main/CONTRIBUTING.md) 包含无需影片的回归测试和发行包构建方法。

仅处理有权使用的素材。字幕程序在本机运行，在线 Agent 收到的文本、画面和其它输入仍受所用平台的数据政策约束。
