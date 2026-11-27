# 开发、部署与命令行指南

本文档面向首次部署、换机配置、命令行（CLI）操作以及本地开发测试。日常网页工作台使用请见 [README.md](README.md)。

## 1. 环境要求与首次安装

准备以下基础环境（Windows 推荐 PowerShell 7）：

- **Python 3.12**
- **Node.js**（用于构建前端工作台与运行漫画 OCR）
- **FFmpeg**（需启用 `libx264`，并加入系统 `PATH`，或在 `data/cache/runtime.json` 中指定路径）

在项目根目录运行一键初始化脚本（默认自动创建隔离的 `.venv` 虚拟环境、探测 Python / FFmpeg / Node、建立 `data/` 目录、写入 `data/cache/runtime.json`、安装字幕与漫画全部依赖、构建前端并在结束后运行环境体检）：

```powershell
# 一键完整安装（默认使用 .venv 并包含字幕 + 漫画全部依赖）
.\setup.ps1

# 一键安装并自动下载离线模型与 llama.cpp（国内可加 -HfEndpoint https://hf-mirror.com）
.\setup.ps1 -DownloadModels
.\setup.ps1 -DownloadModels -HfEndpoint https://hf-mirror.com

# 仅安装字幕工作台（跳过漫画依赖）或仅预览步骤
.\setup.ps1 -SkipManga
.\setup.ps1 -DownloadModels -DryRun
```

常用参数、离线模型下载与环境体检：
- `.\setup.ps1 -NoVenv`：安装到系统 Python，并把该选择保存到 `runtime.json`，启动工作台、命令行工具和自检时沿用该模式。重新运行默认的 `.\setup.ps1` 会切回项目虚拟环境。
- `.\download-models.ps1`：单独下载并校验离线模型与 `llama.cpp`（支持 `--profile subtitle|manga|all`、`--only whisper,kotoba,hymt,llama,tessdata,pyannote`、`--llama-backend vulkan|cpu|auto`、`--hf-endpoint https://hf-mirror.com`、`--dry-run`；内置 `.part` 断点续传、GGUF 文件头校验与已存在跳过）。
- `.\doctor.ps1`：随时一键体检本机 Python、FFmpeg（含 `libx264`）、Node/npm、前后端依赖、`web/dist`、各离线模型/语言包、GPU 加速与本机字体，并输出 4 项能力就绪摘要与精确修复建议（支持 `--json` 与 `--strict`）；网页工作台顶栏也提供只读「环境自检」入口（`GET /api/diagnostics`）。
- `.\setup.ps1 -ForceRuntime`：换机迁移或重装 Python / FFmpeg 后，强制刷新 `data/cache/runtime.json` 中的可执行路径（自动保留 `recheck_device`、`local_translation_gpu_layers` 等自定义配置）。
- 手动分步安装命令：

```powershell
# 1. 字幕与网页工作台 Python 依赖
python -m pip install -r requirements.txt -r requirements-web.txt

# 2. 构建网页前端（产物输出到 web/dist）
npm.cmd --prefix web ci
npm.cmd --prefix web run build

# 3. 漫画汉化功能依赖（可选）
python -m pip install -r requirements-manga.txt
npm.cmd --prefix manga_ocr ci

# 4. 环境体检并启动本地工作台（默认 http://127.0.0.1:8765/）
.\doctor.ps1
.\start-web.ps1
```

---

## 2. 启动脚本与 `runtime.json` 配置

五个 PowerShell 启动器共用同一解释器选择规则。默认优先使用可运行的项目 `.venv`，其次使用 `data/cache/runtime.json` 指定的解释器，再回退到系统 Python。用 `-NoVenv` 安装后，启动器跳过虚拟环境。

| 脚本 | 用途 |
| --- | --- |
| `.\setup.ps1` | 首次安装与换机初始化（探测工具、建目录、写 `runtime.json`、装依赖、构建前端、可选下模型并体检） |
| `.\download-models.ps1` | 下载并校验离线模型、Tesseract 语言包与最新 `llama.cpp`（`download_models.py`，支持断点续传与 HF 镜像） |
| `.\doctor.ps1` | 一键环境体检（`env_doctor.py`，仅用 Python 标准库，安装依赖前即可运行） |
| `.\start-web.ps1` | 启动 FastAPI 网页工作台（`studio_web.py`），默认监听 `http://127.0.0.1:8765/` |
| `.\yakiniku.ps1` | 字幕转写、空档复识、分批翻译、审校与导出 CLI（`subtitles.py`） |
| `.\manga.ps1` | 漫画 OCR、去字、翻译与嵌字渲染 CLI（`manga.py`） |

`data/cache/runtime.json` 常用字段示例（按本机实际路径调整）：

```json
{
  "python": "python",
  "ffmpeg": "ffmpeg",
  "node": "node",
  "recheck_device": "cuda",
  "local_translation_gpu_layers": "auto"
}
```

- **CUDA 加速（可选）**：已配置 CUDA 与 cuDNN 的电脑可在 `runtime.json` 中设置 `"recheck_device": "cuda"`。Windows 运行库 DLL 可放入 `data/cache/cuda-runtime/` 或由系统 `PATH` 提供；网页空档复识优先尝试 GPU，失败时自动回退 CPU。兼容要求见 [faster-whisper GPU 说明](https://github.com/SYSTRAN/faster-whisper#gpu)。
- **本地翻译回退 CPU**：若 GPU 无法启动 `llama-server`，在 `runtime.json` 中设置 `"local_translation_gpu_layers": "0"`，重启工作台后新建任务即可。

---

## 3. 本地模型与语言包目录

所有模型与第三方二进制均放在 Git 忽略的 `data/cache/` 下，无需账号或 API Key 即可离线运行：

| 用途 | 来源 | 目标路径 |
| --- | --- | --- |
| 默认日语转写 | [faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) | `data/cache/models/faster-whisper-small/` |
| 空档与对白复识 | Kotoba Whisper v2.0（faster-whisper 格式） | `data/cache/models/kotoba-whisper-v2.0-faster/` |
| 叠话检测（可选） | [sherpa-onnx pyannote 3.0](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/models.html#sherpa-onnx-pyannote-segmentation-3-0) | `data/cache/models/pyannote-segmentation-3.0/model.int8.onnx` |
| 本地翻译引擎 | [llama.cpp Windows Vulkan/CPU 发布包](https://github.com/ggml-org/llama.cpp/releases) | `data/cache/local-translation/llama/`（`llama-server.exe` 与同包 DLL 同层） |
| 本地翻译模型 | [腾讯 HY-MT1.5-1.8B Q4_K_M](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF) | `data/cache/models/HY-MT1.5-1.8B-Q4_K_M.gguf` |
| 漫画日语 OCR（可选） | [Tesseract 日语语言包 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0) | `data/cache/manga/tessdata/jpn.traineddata` 与 `jpn_vert.traineddata` |

> 网页工作台通过本机环回地址调用 `llama-server`。漫画翻译直接复用已配置的本地 Hy-MT 模型与 `llama.cpp`。

---

## 4. 命令行工具（CLI）

### 4.1 转写、翻译与导出

以下时间参数以原素材起点为零点，单位为秒；省略 `--duration` 时处理至文件结尾。新转写请使用新的空目录：

```powershell
$video = (Get-ChildItem 'data/input/videos/*二年级篇*.mp4').FullName
$model = 'data/cache/models/faster-whisper-small'
$out = 'data/output/subtitles/year2-next'

.\yakiniku.ps1 transcribe $video --start 420 --duration 300 --model $model --out $out
```

- 默认使用 CPU `int8`，已配置 CUDA 时可加 `--device cuda`。
- 使用 Kotoba 等模型整段独立复核时，可加 `--no-word-timestamps` 跳过逐词对齐（避开部分环境下的原生崩溃），仍保留句级起止时间。网页默认转写保留词级时间供漏句检查与拆分使用。
- 单独运行 `transcribe` 时也支持 `--glossary <TSV路径>` 注入术语提示。

编辑 `translation.json` 后可离线导出字幕；若配置了北京地域的 `DASHSCOPE_API_KEY`，也可主动调用百炼翻译（每批落盘，重跑跳过已有中文的条目）：

```powershell
.\yakiniku.ps1 translate --out $out
.\yakiniku.ps1 export --out $out
```

### 4.2 复识字幕空档与叠话

`recheck-gaps` 默认检查 3 秒及以上空档（含片头片尾），读取原始音轨并切窗用第二套日语模型复识：

```powershell
$video = (Get-ChildItem 'data/input/videos/*一年级篇*.mp4').FullName
$out = 'data/output/subtitles/aqours-year1-02m00s-validation'

.\yakiniku.ps1 recheck-gaps $video --out $out --model 'data/cache/models/kotoba-whisper-v2.0-faster'
```

常用选项：
- `--min-gap <秒>`：调整最小空档阈值。
- `--short-gaps`：开启短句间空档与长句内部未对齐片段检查（先检语音证据再局部复识）。
- `--confirm-model <路径>`：指定独立的 faster-whisper 模型二次确认候选。
- `--overlap-model <ONNX路径>`：启用 pyannote 叠话检测。
- `--glossary <TSV路径>`：为长空档复识提供术语上下文。
- `--device cuda`：在已将 CUDA DLL 目录加入当前终端 `PATH` 时启用 GPU 复识。

候选结果写入 `gap-review/candidates.json` 与 `gap-review/candidates.ja.srt`，确认后可在编辑稿 `insertions` 中补入或配合 `batch-translate --repair` 自动应用。

### 4.3 后台分批翻译与续跑

`batch-translate` 从已有工程提取待译字幕并按批落盘，`$out` 为含 `source.ja.json` 与 `translation.json` 的工程目录，`$run` 为独立的检查点目录（省略 `--start` 与 `--duration` 时处理整条工程；需要词表时加 `--glossary`）：

```powershell
# 使用本地 Hy-MT 模型批译（可加 --repair 应用已确认的空档补句）
.\yakiniku.ps1 batch-translate --out $out --run $run `
  --local-model data/cache/models/HY-MT1.5-1.8B-Q4_K_M.gguf `
  --llama-server data/cache/local-translation/llama/llama-server.exe

# 手动导出请求批次并回填外部返回
.\yakiniku.ps1 batch-translate --out $out --run $run --start 510 --duration 90 --batch-size 8
.\yakiniku.ps1 batch-translate --out $out --run $run --start 510 --duration 90 --batch-size 8 --responses $responses

# 使用 Gemini API 后台批译（默认 gemini-4-hydrogen）
.\yakiniku.ps1 batch-translate --out $out --run $geminiRun --start 510 --duration 90 --batch-size 8 --gemini
```

- `$responses` 中每份返回文件需与 `requests` 同编号，包含 `request_id` 和 `cues` 数组（每项含 `id`、`zh` 及可选 `note`），时间码始终从本地底稿读取。
- 校验发现少译、重复 ID、空译文、外来 ID 或非法时间字段时会停在当前批次；修正后用相同参数重跑，已通过校验的批次从 `accepted` 目录直接复用。
- `--gemini` 模式遇 `502`/`503`/`504` 单批最多重试 3 次，权限或计费错误会立即暂停。全部通过后在 `translated/` 输出独立工程与双语 SRT/ASS。

### 4.4 Antigravity 独立审校（Neon）

安装并登录 Antigravity CLI 后，可在已有转写目录上运行独立审校（默认 Gemini 4 Neon Medium，按批缓存，相同输入与模型重跑直接复用）：

```powershell
$out = 'data/output/subtitles/aqours-year2-02m00s-v2'
.\yakiniku.ps1 neon-review --out $out --jobs 3
```

- 审校结果位于 `neon-review/comparison.json`（含原译、独立译文、疑点及 3 秒以上空档提示）。
- 将同目录 `decisions.template.json` 另存为 `decisions.json`，按字幕 ID 写入要采纳的 `zh`、`ja` 或 `note`（已有中文时省略 `zh` 沿用当前译文；中文留空的首次转写默认采用 Neon 译文）。
- 导出审校成品到 `neon-reviewed/`：

```powershell
.\yakiniku.ps1 neon-export --out $out --decisions "$out/neon-review/decisions.json"
```

### 4.5 Gemini API 短片段原声复核

在 PowerShell 7 中将 Gemini API Key 写入用户环境变量（或当前终端设置 `GEMINI_API_KEY` / `GOOGLE_API_KEY`）后运行：

```powershell
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', (Read-Host 'Gemini API Key' -MaskInput), 'User')
.\yakiniku.ps1 gemini-audio-review $video --start 120 --duration 10 --out $out
```

- 本地裁取最多 60 秒音频发送给 Gemini Developer API（默认 `gemini-4-neon`，可用 `--track` 指定音轨索引、`--model` 切换模型）。
- 输出 `gemini-audio-<音轨>-<起始毫秒>-<实际时长毫秒>.json`，包含日文候选、简中译文、叠话标记与换算回原片的近似时间码，仅作回听和审校参考。
- 接口与密钥说明见 [Gemini 音频文档](https://ai.google.dev/gemini-api/docs/audio) 与 [Gemini API Key 文档](https://ai.google.dev/gemini-api/docs/api-key)。

### 4.6 漫画汉化 CLI

将 PNG、JPG 或 WebP 放入 `data/input/manga` 后执行：

```powershell
# 识别、去字、翻译与初次渲染
.\manga.ps1 build .\data\input\manga --out .\data\output\manga\my-chapter

# 修改 pages.json 中的 ja/zh 并将已确认层的 enabled 设为 true 后重渲染
.\manga.ps1 render --out .\data\output\manga\my-chapter
```

常用选项：
- `--reference <目录>`：指定同版、逐页同名同尺寸的中文参考图片目录，辅助识别小气泡、排除静态画面与拆分相连气泡（翻译仍读取日文 OCR；PDF 需先按同一比例转为图片）。
- `--review-layout <JSON>`：指定人工标注的阅读顺序和文字区（`width`、`height` 为参考尺寸，`pages` 按图片名保存 `[id, type, [x1, y1, x2, y2]]`，`type` 为 `dialogue` / `narration` / `effect`），漏框记录在每页 `missing_layout_ids`。
- `--tessdata` / `--cache` / `--font`：分别覆盖默认语言包、缓存与字体路径。

---

## 5. 本地开发与测试

### 前端构建

```powershell
npm.cmd --prefix web run build
```

执行 `tsc --noEmit && vite build`，产物输出到 `web/dist/`，由 `studio_web.py` 直接托管。

### 后端单元测试

在项目根目录运行全量测试（若依赖安装在 `data/cache/*-libs`，需先将其加入 `PYTHONPATH`）：

```powershell
$env:PYTHONPATH = "data/cache/manga-libs;data/cache/web-libs;data/cache/asr-libs"
python -m unittest discover -s tests -v
```

### 本地样片核对

如果本机已有《悠闲漫步 Aqours 二年级篇》样片与产物，可在播放器加载 `data/output/subtitles/aqours-year2-02m00s/ja-zh.ass` 并跳转至 `02:00`（覆盖 `02:00–07:00`，日文在上、中文在下，位于画面顶部避开原片底部硬字幕）。

---

## 相关文档

- [README.md](README.md) — 工作台使用指南
- [PRODUCT.md](PRODUCT.md) — 产品定位与功能规划
- [DESIGN.md](DESIGN.md) — 架构与界面设计说明
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) — 开发迭代与验收日志
