# 离线版的第三方组件与源码

[项目首页](README.md) · [安装与验证](START_HERE.md) · [运行组件清单](dependencies.lock.json)

完整离线版将项目程序和未修改的上游发行文件放在同一个 ZIP 中。所有第三方组件保留各自的版权和许可。工具在用户目录中安装。安装器不会要求上传影片，不附带第三方账号、Codex 客户端或对话大模型。

## 怎么核对

- `payload/` 是 39 项安装输入。每个文件的下载源、预期大小与 SHA-256 见 `dependencies.lock.json`。有些文件使用便于识别的本地名称，内容按发布源的字节校验。
- `third-party/manifest.json` 记录额外的许可、模型说明和源码归档，可以按文件名和散列复核。清单也可从[公开构建目录](https://github.com/pixelbrook-lab/video-localization-kit/blob/main/tools/offline-materials.json)读取。
- 下列 `licenses/`、`source/`、`model-cards/` 均位于离线包的 `third-party/` 下。它们供查阅与研究，不参与安装执行。运行库、字体和模型的许可不会因聚合打包而改变。若再次分发，请保留相应的版权与许可声明并核对适用条件。

## 媒体工具与源代码

### FFmpeg / FFprobe 9.0.2

`payload/ffmpeg.7z` 是 [Gyan 发布的 Windows x64 full build](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2)。版权归 FFmpeg 开发者和相关上游作者所有。FFmpeg 报告为 GNU GPL v3 或更新版本。VLKit 以独立进程调用 FFmpeg 和 FFprobe，未修改其二进制文件。

- 原归档中的 `ffmpeg-9.0.2-full_build/LICENSE` 为 GPL v3 全文。`README.txt` 列出构建配置、外部库及可用的版本标识。使用安装目录下的 `ffmpeg.exe -buildconf` 可查看配置参数。
- `source/ffmpeg-9.0.2.tar.xz` 来自 [FFmpeg 发布站](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz)，对应上游指明的 [946fcce07b](https://github.com/FFmpeg/FFmpeg/tree/946fcce07b6dcd0331c8cc609192aeff5e1924f8)。源码树中的 `configure`、`Makefile`、`ffbuild/` 和 `INSTALL.md` 提供构建入口。
- 外部库的版本应以该归档的 `release-full external libraries' versions` 为准。可在下面的项目中检出对应版本、标签或提交。构建发行方另提供[库列表与说明](https://www.gyan.dev/ffmpeg/builds/#libraries)和[发行支持页](https://github.com/GyanD/codexffmpeg)。这里提供上游源代码和构建资料，未验证逐字节重建整个 Windows 构建。

| 用途 | 上游项目和源代码 |
|---|---|
| 字幕、字形、文本 | [libass](https://github.com/libass/libass)、[HarfBuzz](https://github.com/harfbuzz/harfbuzz)、[FriBidi](https://github.com/fribidi/fribidi)、[FreeType](https://gitlab.freedesktop.org/freetype/freetype)、[Fontconfig](https://gitlab.freedesktop.org/fontconfig/fontconfig)、[Cairo](https://gitlab.freedesktop.org/cairo/cairo)、[libxml2](https://gitlab.gnome.org/GNOME/libxml2)、[libaribb24](https://github.com/nkoriyama/aribb24)、[libaribcaption](https://github.com/xqq/libaribcaption)、[zvbi](https://github.com/zapping-vbi/zvbi) |
| 语音、音频指纹与处理 | [whisper.cpp](https://github.com/ggml-org/whisper.cpp/tree/v1.9.4)、[Flite](https://github.com/festvox/flite)、[Chromaprint](https://github.com/acoustid/chromaprint)、[libsoxr](https://sourceforge.net/projects/soxr/files/)、[Rubber Band](https://github.com/breakfastquay/rubberband)、[libbs2b](https://sourceforge.net/projects/bs2b/files/)、[libmysofa](https://github.com/hoene/libmysofa)、[LADSPA](https://www.ladspa.org/download/)、[OpenAL Soft](https://github.com/kcat/openal-soft) |
| 视频编解码 | [x264](https://code.videolan.org/videolan/x264)、[x265](https://bitbucket.org/multicoreware/x265_git)、[AOM](https://aomedia.googlesource.com/aom/)、[dav1d](https://code.videolan.org/videolan/dav1d)、[libvpx](https://chromium.googlesource.com/webm/libvpx/)、[SVT-AV1](https://gitlab.com/AOMediaCodec/SVT-AV1)、[rav1e](https://github.com/xiph/rav1e)、[Theora](https://github.com/xiph/theora)、[Xvid](https://www.xvid.com/download/source-code/)、[OpenAPV](https://github.com/AcademySoftwareFoundation/openapv)、[SVT-JPEG-XS](https://github.com/OpenVisualCloud/SVT-JPEG-XS) |
| 其他视频格式 | [vvenc](https://github.com/fraunhoferhhi/vvenc)、[uavs3d](https://github.com/uavs3/uavs3d)、[davs2](https://github.com/pkuvcl/davs2)、[xavs2](https://github.com/pkuvcl/xavs2)、[xevd](https://github.com/mpeg5/xevd)、[xeve](https://github.com/mpeg5/xeve) |
| 音频编解码 | [Opus](https://github.com/xiph/opus)、[Vorbis](https://github.com/xiph/vorbis)、[Speex](https://github.com/xiph/speex)、[LAME](https://sourceforge.net/projects/lame/files/)、[TwoLAME](https://github.com/njh/twolame)、[Shine](https://github.com/toots/shine)、[libgsm](https://www.quut.com/gsm/)、[Codec2](https://github.com/drowe67/codec2)、[iLBC](https://github.com/TimothyGu/libilbc)、[LC3](https://github.com/google/liblc3)、[OpenCORE AMR 与 vo-amrwbenc](https://sourceforge.net/projects/opencore-amr/files/)、[libgme](https://github.com/libgme/game-music-emu)、[libmodplug](https://github.com/Konstanty/libmodplug)、[libopenmpt](https://github.com/OpenMPT/openmpt) |
| 图像、滤镜和色彩 | [WebP](https://chromium.googlesource.com/webm/libwebp/)、[OpenJPEG](https://github.com/uclouvain/openjpeg)、[JPEG XL](https://github.com/libjxl/libjxl)、[zimg](https://github.com/sekrit-twc/zimg)、[Little CMS](https://github.com/mm2/Little-CMS)、[libplacebo](https://code.videolan.org/videolan/libplacebo)、[Lensfun](https://github.com/lensfun/lensfun)、[vid.stab](https://github.com/georgmartius/vid.stab)、[VMAF](https://github.com/Netflix/vmaf)、[frei0r](https://github.com/dyne/frei0r)、[libcaca](https://github.com/cacalabs/libcaca)、[QRencode](https://github.com/fukuchi/libqrencode)、[quirc](https://github.com/dlbeer/quirc) |
| 输入、光盘和硬件接口 | [AviSynth+](https://github.com/AviSynth/AviSynthPlus)、[libbluray](https://code.videolan.org/videolan/libbluray)、[dvdnav](https://code.videolan.org/videolan/libdvdnav)、[dvdread](https://code.videolan.org/videolan/libdvdread)、[libcdio](https://www.gnu.org/software/libcdio/)、[SDL](https://github.com/libsdl-org/SDL)、[AMF](https://github.com/GPUOpen-LibrariesAndSDKs/AMF)、[nv-codec-headers](https://github.com/FFmpeg/nv-codec-headers)、[libva](https://github.com/intel/libva)、[libvpl](https://github.com/intel/libvpl)、[MediaSDK](https://github.com/Intel-Media-SDK/MediaSDK)、[OpenCL Headers](https://github.com/KhronosGroup/OpenCL-Headers)、[Vulkan Loader](https://github.com/KhronosGroup/Vulkan-Loader) |
| 网络与基础库 | [GnuTLS](https://gitlab.com/gnutls/gnutls)、[GMP](https://gmplib.org/)、[libssh](https://gitlab.com/libssh/libssh-mirror)、[SRT](https://github.com/Haivision/srt)、[RIST](https://code.videolan.org/rist/librist)、[ZeroMQ](https://github.com/zeromq/libzmq)、[libiconv](https://www.gnu.org/software/libiconv/)、[zlib](https://github.com/madler/zlib)、[bzip2](https://sourceware.org/bzip2/)、[XZ](https://github.com/tukaani-project/xz)、[Snappy](https://github.com/google/snappy) |

### 解压与计算机视觉

- **7-Zip 26.04** © 1999–2026 Igor Pavlov。安装器调用 [7zr.exe](https://github.com/ip7z/7zip/releases/tag/26.04)。适用的 LGPL、BSD 和 unRAR 相关说明保留在 `licenses/7zip-*.txt`，源代码见 `source/7z2604-src.tar.xz`。unRAR 相关限制见随附文件。
- **OpenCV Python Headless 5.0.0.93** 的 [源代码包](https://pypi.org/project/opencv-python-headless/5.0.0.93/#files)和发行 wheel 保留各自许可。wheel 中 `cv2/LICENSE.txt` 和 `cv2/LICENSE-3RD-PARTY.txt` 包括其余组件的说明。它携带的 FFmpeg 视频插件与上述独立 CLI 不同。插件使用的 FFmpeg n7.1 原始源码见 `source/ffmpeg-7.1.tar.xz`。对应的[脚本与源码版本](https://github.com/opencv/opencv_3rdparty/tree/06dc20cad65dc7fcf784f70c95d46750520889a7/ffmpeg)列出 FFmpeg、OpenH264、libvpx 和 AOM 的构建输入。另见 `licenses/opencv-ffmpeg*.txt`。

## 模型和字体

| 文件或组件 | 说明 |
|---|---|
| `whisper.bin` | OpenAI Whisper small，ggml Q5_1 量化版。[上游模型](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1)，MIT，见 `licenses/whisper*.txt` 和 `model-cards/whisper-cpp.txt` |
| `phoneme.onnx`、`vocab.json` | [日语 HuBERT CTC v4 的 Q4 转换版](https://huggingface.co/air-air/japanese-hubert-base-phoneme-ctc-v4-ONNX/tree/a36617c5fbf7cfde02caa067716961c03cf4d87e)，Apache-2.0。保留 `model-cards/ja-hubert-ctc.txt` 中的转换说明、基础模型与署名 |
| Silero VAD 6.3 | [原始 wheel](https://pypi.org/project/silero-vad/6.3/)，内有 MIT 许可。安装时只提取 ONNX 模型 |
| Noto Sans CJK SC | [Noto CJK](https://github.com/notofonts/noto-cjk/tree/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans)，保留原字体与 `payload/Noto-LICENSE.txt` 中的 SIL Open Font License 1.1 |

## Python 及相关发行包

- [Python 3.12.10 嵌入版](https://www.python.org/downloads/release/python-31210/)保持原始 ZIP，其中 `LICENSE.txt` 包含 PSF 及相关声明。
- [msvc-runtime 14.51.36231](https://pypi.org/project/msvc-runtime/14.51.36231/) 作为 Windows 程序的安装组件提供。运行库文件保留原样，只安装到本工具的用户目录。微软组件适用相应的专有许可及[可再发行代码条款](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution)，不授予对其独立再分发的额外许可。
- [auditok](https://pypi.org/project/auditok/0.1.5/) 随附 GPL v3 源码发行包。`source/faust_cchardet-3.2.0.tar.gz` 带有 cChardet 和 uchardet 两份 COPYING。`source/tqdm-4.70.1.tar.gz` 保留 tqdm 的 MPL 和 MIT 许可。FlatBuffers 的 Apache-2.0 许可见 `licenses/FlatBuffers.txt`。
- 其他 Python 组件以未修改的 wheel 或源码发行包提供，版本、原始下载 URL 与哈希均列入 [dependencies.lock.json](dependencies.lock.json)。可将 wheel 作为 ZIP 查看 `.dist-info` 下的 LICENSE、COPYING、NOTICE 和 METADATA 等文件。NumPy、ONNX Runtime、Pillow 等第三方声明随原始包保留。
