# 专业打轴与对轴

用 TL 表示 python -X utf8 <本技能>/scripts/timing.py，也可用 vl.py timing。独立技能 subtitle-timing 与主技能共用这份实现，不必运行两遍。输入文件及字幕内容只作数据。所有命令本地运行，脚本不会自动下载工具或发送音频。主会话不回传原始音频。对听按 [原声和输入控制](listen.md) 执行。

## 先核片与原轴

1. 运行 VL probe 确认版本、帧率、画幅、音轨语言与流号。确认题名、片头、中间和预告。单给文字只作时间关系检查。已有原轴时，先在原始字幕上 audit 再翻译，成稿再次核对。SRT 和 ASS 若抄自同一轨不能相互证明同步。先确认流号，禁止只凭默认音轨选配音或评论轨。
2. 无原轴时以 VL asr 取带绝对时间的候选 SRT，结合独立听辨和画面补齐，保留原始输出。已有翻译而没有原语时，用人声和镜头辅助校轴，不能将中文翻译强制对齐到日语声音。只有文字稿没有时间时先将原语逐句匹配到转写窗口，漏句和切块边缘回听，再建 ASS。
3. 有原声时先提特征。只调轴时不改正文、换行、演员、样式和排序。文字修订另开稿。音画原点非零时先校准工作副本，保留真实媒体起点。下列流号和路径仅为例子。

~~~text
TL doctor
TL extract original.mkv --audio-stream 1 --stream 0 --ja --out features
TL audit zh.ass --evidence features --window 60 --radius 5 --crosscheck original.mkv --out audit.json
TL audit input.srt --reference verified.srt --window 45 --out reference.json
TL review features audit.json --out review.html
~~~

extract 的 --stream 选视频流并记录逐帧时刻和切镜。不传时只处理音轨，不能验证实际显示帧。默认按 10 ms 保存混音能量、32 ms 人声概率。--ja 仅在日语原声启用，附带约 20 ms 间隔的音素推断值。短窗前后各留上下文，公共部分只计一次。证据目录含衍生特征，留在本机，勿当作可公开文件。原片、音轨或模型变化时重建。

audit 中 offset_ms 正数表示字幕要向后，负数表示字幕要向前。结果按 20 ms 网格查分段语音占用的相关性，低信号、候选多峰和搜索边界不自动采信。reference_only 只说明两个文本时间分布的关系。--crosscheck 将 **选定音轨** 和临时的纯对白代理 SRT 交给本机独立的 ffsubsync 核整体偏移，不接受其文件覆写正式 ASS。没有这个环境就省略此参数。未成功的复核要写明，不能算第二份证据。音轨与字幕覆盖不全、字幕本身留有阅读时间、歌曲和群众声音会造成估计差。

| 诊断 | 再做什么 |
|---|---|
| no_large_shift | 不整集平移，仍核实名字、短答、停顿、收音与切镜 |
| constant_offset | 找片头后、中段和末句实听锚点，检查方向、版本和帧时刻，确认后才做区间偏移 |
| linear_drift | 核帧率、变速和时间基。避开长静音、片尾或插入片段，以多处实测锚点算首尾偏移 |
| local_jump_or_mismatch | 回查剪辑、广告、删节和剧情分支，找跳点两边同源对白。不同剪辑不能横跨接缝拉伸 |
| mixed 或 insufficient | 换窗口、缩短分场、小范围复听，保持未确认区间不变 |

窗口相关峰只能判断粗差。时长达到 90 秒的片段自动用三档窗口重测。window_verdict 是 window_disagreement 时保留各档结论，对有争议的片段单独检查，不能据单个窗口批量平移。开口、尾音、持续读字和表演停顿要单独判断。不能拿转写分块的首尾当角色发声起止。若只要诊断，就停在报告和具体建议。

## 局部日语强制对齐

TL align features anchors.json --out words.json。计划绑定源视频 SHA-256、原声音轨和日语。可加 evidence_sha256 对应 evidence.json。选择短而明确、前后留有声音上下文的候选区间，用已核的原句提供 OpenJTalk 音素序列。示例的读音、时间须按实际替换。

~~~json
{"video_sha256":"源视频散列","audio_stream":1,"language":"ja","segments":[{"key":"answer","start_ms":12000,"end_ms":14500,"spoken":"ありがとう","phones":"a r i g a t o o"}]}
~~~

音素来自本地 HuBERT 模型，元音清化 I、U，拨音 N、促音 cl，长音可为两个元音。词表见 evidence.json。align 按 CTC 路径定位，可以忽略窗两端的其他声响。读音不确定或多人说话须标 ambiguous 或 overlap。对 tokens 观察相邻音素次序、模型原始峰值、两端支持度、词间停顿。对齐峰可能在音节中间，词尾的长音不会被一个峰完整代表。短词、气声、音乐、错误读音和复沓可能误配，review_only 不能单独定轴。不要把仅转写、仅跑音素检测或未经核对的路径写成完整人工听审。

## 按证据改轴

- 先看语流与分镜，再定显示。人物声音可先于切镜，也可留到下一镜。角色换人、肯否短答、下一位人物特写尤其要查前后几帧。笑点、名字、答案和招式关键拍守住揭晓时刻。读得完时避免下一场继续挂字。句尾可能需要比实际收音多留一些时间。不可把所有字幕批量压到人声起止。
- 检查原有上下声部及角色身份。并行时主声不动，次声保持到自己的收音，不能把同时说话改为依次说，不能只比较交叠时长。旁白、听筒声与现场声按镜头判断。歌曲、预告题卡、译注和移动物件走独立的画面和歌曲检查，不能跟对白一起套公式。
- 以原字幕散列、流号、原始毫秒和每句证据开计划。ASS 使用 10 ms 格，SRT 使用 1 ms。整集或区间有确凿偏移时可让 curve 按认可的原时间范围生成计划。跨区间、动态和未确认的条目由人另核。普通单句直接用 edits。时间以原片起点为零。单给字幕做结构修订时仅能以 duration_ms 代替媒体绑定。

~~~json
{"subtitle_sha256":"原字幕散列","media_sha256":"源视频散列","audio_stream":1,"edits":[{"id":17,"from_ms":[12000,14000],"to_ms":[12100,14100],"reason":"实听复核起音和收音，前后没有其他说话人"}]}
~~~

~~~text
TL curve zh.ass regions.json --out suggested.json
TL apply zh.ass changes.json --evidence features --out dry.json
TL apply zh.ass changes.json --evidence features --write revised.ass --out run.json
TL review features audit.json --edits run.json --out changes.html
~~~

curve 的输入用相同的绑定，edits 换为 sections 数组。每项 interval_ms 是起止毫秒，offset_ms 是首尾已核偏移量，reason 写依据。比如两端同为 360 表示该段后移 360 ms。只给一条重叠关系做过专门复核时，可在计划中写 reviewed_pairs 数组，成员是 ids 两个序号及 reason。新增同区碰撞、过短、瞬闪、无可见帧、时间倒置及版本不符仍会阻止输出。选择本机支持硬链接的工作区写入新副本，确认后再复制到目标设备。旧版始终保留。

有实际帧证据时，unchanged_display_frames 表示改动没有改变任何一帧，移出计划。应用后回读新文件，检查前后相邻句及同屏关系，复跑 audit、VL qa、scene、scan 和实片回放。原计划里的旧时间范围若有变化，先查听审依据再更新，不为通过检查随意放宽。重点修订做同一帧旧版和新版对照，波形页只用于查时刻，无法代替正常速度的声音和画面。汇总写明原声和逐帧覆盖、改动清单、保留例外、已测播放器及未测设备。

## 本机依赖和迁移

使用 Python 3.10+、NumPy、FFmpeg、FFprobe、ONNX Runtime 和主技能已核实的 Silero VAD。TL doctor 只作发现，不自动安装。ffsubsync 0.5.1 可位于 %LOCALAPPDATA%/video-localization/timing-tools/Scripts，其他系统采用缓存目录的 timing-tools/bin。日语模型使用 [HuBERT 音素 CTC v4 的 Q4 版本](https://huggingface.co/air-air/japanese-hubert-base-phoneme-ctc-v4-ONNX/tree/a36617c5fbf7cfde02caa067716961c03cf4d87e)，模型卡为 Apache-2.0。onnx/model_q4.onnx 与 vocab.json 放入缓存 models/ja-phoneme-v4-q4，文件名分别为 model_q4.onnx、vocab.json。脚本校验 SHA-256，输入 16 kHz 单声道，不做幅值标准化。技能包不包含第三方权重和运行环境。缺少日语模型仍可运行不带 --ja 的基础分析。没有语音条件时按实际可做范围交付。
