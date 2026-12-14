# 维护和本地复验

请在独立工作区制作字幕，避免在源码树中保存素材、工程、缓存、个人配置和测试日志。示例只用虚构文本。提交问题时给出可复现的最短步骤、预期和实际结果，事先检查[数据范围](PRIVACY.md)。

兼容性反馈请写明操作系统、模型、Agent、Harness 及版本，并对照[自测表](docs/how-it-works.md#兼容性自测)分别报告已通过、失败和未测试的项目。请区分本机命令运行结果与 Agent 实际执行表现。一台机器上的单项通过不自动扩大项目的验收范围。

## 项目布局

| 位置 | 作用 |
|---|---|
| `setup.ps1`、`runtime.py`、`deploy.py` | 引导、依赖校验、隔离部署和验收 |
| `workspace.md`、`start.py` | 专用目录规则模板与本地命令分流 |
| `skills/video-localization` | 作品管理、字幕处理、打轴与渲染核心 |
| `skills/subtitle-timing` | 独立打轴说明和共用引擎的入口 |
| `demo.py`、`smoke.py` | 可留存的无声演示与临时带声自检 |
| `tools/package-files.txt` | 允许打进安装包的文件名。发布前逐项复核 |
| `files.json` | 上述文件的 SHA-256 校验清单 |
| `dependencies.lock.json` | 固定的下载地址、文件长度、散列和关键组件校验值 |

## 开发测试

从源代码根目录执行，建议 Python 3.12。回归测试只使用标准库、合成文字和临时目录，不访问网络。若安装清单已变更，先按下一节审阅并刷新清单，再运行打包测试。

~~~powershell
python -B -m unittest discover -s tests -v
python -B tools/package.py
git diff --check
~~~

可选的代码风格检查使用 Ruff。

~~~powershell
ruff check --isolated --target-version py312 --select F,I001,E401 .
ruff format --isolated --target-version py312 --line-length 100 --check .
~~~

单元测试覆盖工程登记后文件变化、重复建档、ASS/SRT 的非时间字段保护、写入冲突、错误版本、叠话碰撞、重复译注、提前揭晓与打包范围。实际媒体功能还要在 Windows x64 上运行安装验收。使用独立的 CodexHome、RuntimeRoot 和空工作区，避免覆盖其他项目。验收后打开新工作区，检查两个技能的实际路径。执行 [TOOLS.md](TOOLS.md) 中演示片和改轴示例，确认原件未改、预演通过、只改一条时间。

## 构建发行包

1. 审查源码改动与 `tools/package-files.txt`。源码清单只列已审阅的项目文件。不要递归打包整个目录。真实视频、成品字幕、路径记录和日志不属于任何发行包。离线版另有固定的依赖清单。
2. 维护依赖时校对各发布源、授权、文件长度和 SHA-256。Python 引导散列还要与 setup.ps1 一致。不要在出现下载错误时直接把本地文件的新散列设为可信值。
3. 运行以下命令。`--refresh` 会改写安装清单，正常验收不要加此参数。每次打包使用新的输出目录。

~~~powershell
python -B tools/package.py --refresh
python -B -m unittest discover -s tests -v
python -B tools/package.py --out dist
~~~

4. 对源码树、暂存内容、提交记录和解压后的安装包分别做敏感信息检查。核对作者邮箱和远端目标。请保留 LF 换行，PowerShell 安装器使用 UTF-8 BOM。
5. 从打好的 ZIP 解压到空目录实测，检查工具和工作区，再验证复装及同名冲突。联网版对应 `VLKit-Windows-x64.zip` 与 `SHA256SUMS.txt`。离线版对应 `VLKit-Windows-x64-Offline.zip` 与 `SHA256SUMS-Offline.txt`。源码归档由 GitHub 自动提供。发布后分别通过匿名访问下载并重算散列。

## 公开离线版

从仓库根目录在联网机器上准备缓存及[第三方资料](THIRD_PARTY.md)。第一次执行需要 Python 3.12 和 64 位 PowerShell。各下载由独立清单控制，未列出的文件不会进入离线包。

~~~powershell
.\setup.ps1 -DownloadOnly -CacheDir ".\payload"
python -B tools/package.py --offline-cache ".\payload" --materials ".\upstream" --fetch-materials --out ".\dist-offline"
~~~

`--fetch-materials` 只负责补齐 `tools/offline-materials.json` 中的许可、模型说明与相关源代码包。已经准备好时可去掉该参数，构建时不再获取网络文件。`--offline-cache` 校验项目 `files.json` 和 `dependencies.lock.json`。材料缺失、校验不符或链接越界时终止打包。发布前复核上游许可和来源链接，并测试不依赖系统 Python 与 FFmpeg 的安装、工作区分流和渲染。

## 仅供本机的缓存快照

先按 [START_HERE.md](START_HERE.md) 准备本机 `payload`，然后使用完整源码树执行下列命令。

~~~powershell
python -B tools/package.py --private-cache ".\payload" --out ".\dist-local"
~~~

本地包名为 `VLKit-Private-Offline-Windows-x64.zip`，校验文件名为 `SHA256SUMS-private.txt`。此兼容选项不附带公开离线版的补充许可与源码资料。不要把该快照、工作目录或整个缓存上传到公共仓库。
