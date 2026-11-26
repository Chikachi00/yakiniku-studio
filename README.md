# 烤肉工坊

从本地音频或视频的日语音轨生成带原片时间码的日文源稿，编辑译文后导出简中、日中对照字幕。输入素材、模型和字幕产物保存在 Git 忽略的 data 子目录。

## 本地字幕工作台

在项目根目录运行 `.\start-web.ps1`，打开 [字幕工作台](http://127.0.0.1:8765/)。页面会列出已有字幕工程和本地媒体库的素材。

- 新建工程时选原片、起始时间和处理时长。安装本地翻译模型后，默认使用「本地翻译并导出双语字幕」。选 Neon 时会把日文、时间码和命中词表交给 Antigravity。
- 任务会记录已完成的阶段。发生错误或重启工作台后，可选择未完成任务并点击「继续处理」。已生成的日语原稿可以先打开审校。
- 点击字幕或时间轴跳转原片。字幕列表可搜索和筛选待复核条目。漏句候选支持试听和加入编辑稿。
- 点击「拆分字幕」可对照词级时间码选择候选，回听拆分点附近，确认前后两段，再重新导出字幕。
- 点击保存将网页修订写到工程自己的 `web-edits` 目录。导出支持日文、简中和双语 SRT，以及双语 ASS。

把 MP3、WAV、M4A、AAC、FLAC、OGG、Opus、WMA、AIFF 等文件放进 `data/input/audio`，然后重新加载工作台。程序用安装的 FFmpeg 实际解码音轨，识别范围也包括无扩展名文件和作为纯音轨处理的 MP4。解码失败的文件在「新建字幕工程」里显示。工作台缓存为试听生成的 M4A 副本，转写从原文件读取第一条音轨。

在「新建字幕工程」选中音频后，可选「处理完整音频（最长 2 小时）」或手动填起点和时长。完整音频从零秒开始，生成后可在「分享视频」选择整集 MP4。超过 30 分钟的长音频或长视频转写按五分钟分块，字幕保留原素材时间码。视频选段同样支持最长 2 小时。

音频工程的时间轴显示所选片段的波形。点击或拖动波形跳转到对应原声，选中一句可点击「回听原句」。逐句填写「角色」后保存，已有名字可以继续选用，也能按角色搜索。角色名随工程保存，字幕导出仍使用日中对白。

音频工程的「对白疑点」可以用本机 Kotoba 复识。在波形下点击疑点标记可定位回听，打开候选可查看对应原句。转写分歧展示两种写法，疑似接话和叠话用于辅助定位。分析不会替换日语、译文或角色名。

在音频工程标题旁打开「分集设置」，可以新建或选用系列，填写集数和分集标题。左侧选中一个系列后，工程按集数排序。同一集可以保留多个片段工程。编辑已有系列的名称会同步更新所属分集，取消分集归属后仍可在「未分集音频」中打开工程。

已分集的音频工程可以编辑「系列词表」。每条填写日文、简中和可选别名。新建同系列工程时先选择系列，生成任务会保存合并后的词表快照，用于日语转写和翻译。术语冲突时素材旁的同名 TSV 优先。旧工程在编辑字幕时可查看命中的术语，并按句采用日文建议和核对简中写法。

打开音频工程的「分享视频」，可在「片段（1–180 秒）」与「整集导出（最长 2 小时）」间切换，填写标题、可选片头署名及显示时长（1–30 秒），并可上传 JPG、PNG 或 WebP 封面（横屏模板中按正方形居中裁切）。预览与成片共用工程的「字幕样式」（`caption-layout.json`），同步使用同一套字体、字号、颜色、描边、阴影、对齐、位置、各轨道开关以及观前说明和自定义文字层；也可直接按轨道筛选或选择无字幕，并控制是否显示角色名。设置和最近一次导出保存在该工程。成片为 1280×720、25fps 的 H.264/AAC MP4，字幕与片头署名直接压入画面，另可下载零起点 SRT。需要启用 libx264 的 FFmpeg 和本机中日文字体，Windows 会自动匹配已安装字体并默认回退微软雅黑。

「原片预览 → 字幕样式」可为同一工程添加最多 8 层。日语、简中和按时段显示的自定义文字都能单独开关，支持本机字体、字号、粗体、颜色、描边、阴影和对齐。可以在画面内拖动各层，也可以输入位置百分比。「添加观前说明」加入两层可编辑的标题和正文，默认从工程起点显示 6 秒，可修改时间。保存样式写入工程的 `caption-layout.json`。导出「当前样式 ASS」保留这些设置，SRT 提供对白的文字和时间轴。

首次在另一台电脑运行时，准备 Python 3.12、Node.js 和 FFmpeg，并将 FFmpeg 加入 PATH。安装依赖、构建网页，然后把素材放进 `data/input/audio` 或 `data/input/videos`。

~~~powershell
python -m pip install -r requirements.txt -r requirements-web.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\start-web.ps1
~~~

### 本地自动翻译

将 [llama.cpp 的 Windows Vulkan 或 CPU 发布包](https://github.com/ggml-org/llama.cpp/releases) 解压到 `data/cache/local-translation/llama`，确保 `llama-server.exe` 和同包的 DLL 在同一层。将 [腾讯 Hy-MT1.5-1.8B Q4 模型](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF) 保存为 `data/cache/models/HY-MT1.5-1.8B-Q4_K_M.gguf`。工作台通过本机环回地址调用该模型，无需账号或 API Key。

本地翻译分批落盘，重试时沿用原片、底稿和已接受批次。自动补漏句会比较 Kotoba、faster-whisper 的文字与时间，检查语音活动，并排除与已有字幕重叠或相邻重复的候选。自动补入的句子会标为待复核，其余候选仍可逐条回听。节目词表中的明确别名只写入可编辑修订稿，原始日语和人工修订保留。双语 SRT、ASS 生成后可在工作台直接下载。GPU 无法启动翻译时，可在 `data/cache/runtime.json` 加入 `"local_translation_gpu_layers": "0"` 后重启工作台，新建一个 CPU 任务。

已有日语底稿可直接用 PowerShell 批译。下面的 `$out` 指现有工程目录，`$run` 指独立的检查点目录。

~~~powershell
.\yakiniku.ps1 batch-translate --out $out --run $run --local-model data/cache/models/HY-MT1.5-1.8B-Q4_K_M.gguf --llama-server data/cache/local-translation/llama/llama-server.exe
~~~

手动出稿时可以先在 `recheck-gaps` 加 `--confirm-model` 指定独立的 faster-whisper 模型，再在 `batch-translate` 加 `--repair` 应用确认的候选。两步可传入同一份 `--glossary`。重试使用原运行参数与同一份词表。

## 漫画汉化原型

在网页中打开「漫画工作台」，可以导入日文 PDF 及可选的中文参考版，逐框编辑并确认，再下载整册 PDF 或 ZIP。要继续校对已导出的工程，将 ZIP 解压到 `data/output/manga` 下的一个新工程目录，让 `pages.json` 直接位于该目录内，刷新工作台后打开该工程。

打开「嵌字样式」可从本机已安装的字体中选择，设置字号上限、字色和描边色，并在当前气泡上预览。「应用到整册」会重嵌全部页面，PDF 和 ZIP 随之更新。日常对白可用「载入推荐样式」，优先选用 Noto Sans SC Medium（思源黑体同源）。

漏框时点「补框」，在日文原图拖出文字区域。合框时选中原框，点「拆成两框」，按阅读顺序在原图上分别圈出两段文字。现有框可用「重画框」修正，也可在「阅读顺序」中选择本页序号。保存手动画框后，可用「显示清字范围」核对掩码，再填写文字、勾选嵌字并确认完成。画面上的浅色描边文字可切换对应字色，确认前先看掩码和原图。偏离原字迹的自动嵌字框会保留原图并进入复核，旧工程可用「重渲染本页」应用这项检查。

Windows 本机已装好依赖时，把 PNG、JPG 或 WebP 放入 `data/input/manga`，在项目目录执行：

```powershell
.\manga.ps1 build .\data\input\manga --out .\data\output\manga\my-chapter
```

输出目录保留 `original.png`、`clean.png`、`translated.png` 和可编辑的 `pages.json`。可以修改 `ja` 和 `zh`，将已确认的文字层 `enabled` 设为 `true`，再运行 `.\manga.ps1 render --out .\data\output\manga\my-chapter`。OCR 置信度低时保留原字，文字超出安全区时保留原气泡并写入 `render-status.json`。当前检测适用于闭合、浅底的气泡，样张为自制验收素材。

有同版中文版时，可用 `--reference` 指定逐页同名、同尺寸的参照图片目录。程序检查画面匹配度，再用变化像素辅助识别小气泡、排除静态画面和拆分相连气泡。翻译仍读取日文 OCR。PDF 需先将两版按同一比例转成图片。

可用 `--review-layout` 指定人工标注过的阅读顺序和文字区。标注 JSON 的 `width`、`height` 是参考尺寸，`pages` 按图片文件名存储 `[标识, 类型, [左, 上, 右, 下]]` 列表，类型用 `dialogue`、`narration` 或 `effect`。多余候选保留供复核，嵌字只处理与标注匹配的区域，漏框记录在每页的 `missing_layout_ids`。

在另一台机器用 `python -m pip install -r requirements-manga.txt` 安装包括 PDF 解析在内的 Python 依赖，再运行 `npm ci --prefix manga_ocr` 安装 OCR 依赖。把官方 `jpn.traineddata` 与 `jpn_vert.traineddata` 放进 `data/cache/manga/tessdata`。翻译复用已配置的本地 Hy-MT 模型和 llama.cpp。也可以分别通过 `--tessdata`、`--cache` 或 `--font` 指定位置。 [Tesseract 日语语言包](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0)

## 查看本地样片

如果本机已有《悠闲漫步 Aqours 二年级篇》的样片和产物，可手动加载 `data/output/subtitles/aqours-year2-02m00s/ja-zh.ass`，跳到 02:00。日文在上、中文在下，两行放在画面顶部，避开底部已有的硬字幕。这一版覆盖 02:00–07:00。

## 字幕文件

- `source.ja.json` 保存识别出的日文、句子 ID、毫秒时间、词级时间、模型和来源视频名。`source.ja.srt` 可以用字幕编辑器打开。
- `translation.json` 是编辑稿。每条可以填 `ja_edit` 修订日文，`zh` 存简中，`note` 记疑点。保留源文件和 ID，编辑后再导出即可。
- `ja.srt` 为修订后的日文，`zh-Hans.srt` 为纯简中，`ja-zh.srt` 和 `ja-zh.ass` 为双语。

## 在项目根目录运行

当前机器的启动器会读取本地缓存中的运行环境配置。其他电脑可使用 Python 3.12 虚拟环境，安装 `pip install -r requirements.txt`，并将 FFmpeg 加入 PATH。以下时间以原视频开始为零点，单位是秒。去掉 `--duration` 会处理到文件结尾。新转写使用新的空目录。

~~~powershell
$video = (Get-ChildItem 'data/input/videos/*二年级篇*.mp4').FullName
$model = 'data/cache/models/faster-whisper-small'
$out = 'data/output/subtitles/year2-next'
.\yakiniku.ps1 transcribe $video --start 420 --duration 300 --model $model --out $out
~~~

可以直接编辑 translation.json，也可以在设置好北京地域的 DASHSCOPE_API_KEY 后主动运行下面的 translate 命令。该命令向百炼发送当前批次日文、邻句和可选词表。每批成功后保存，重跑跳过已有中文的条目。导出本身离线运行。样片中文由本次会话翻译，未调用付费 API。

~~~powershell
.\yakiniku.ps1 translate --out $out
.\yakiniku.ps1 export --out $out
~~~

本地推理使用 [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 和 [多语 small 模型](https://huggingface.co/Systran/faster-whisper-small)。默认使用 CPU int8。已配置兼容 CUDA 环境时可指定 `--device cuda`。日语多人重叠、听不清的专名和长句边界需要试听校对。

用 Kotoba 等模型整段独立复核时，可以加 `--no-word-timestamps`，跳过逐词对齐并保留每条字幕的起止时间。在本机，这个选项可避开 Kotoba 逐词对齐时的原生崩溃。工作台的默认转写仍保留词级时间，供句内漏句检查使用。

## 用 Antigravity 做独立审校

安装并登录 Antigravity CLI 后，可以在已有转写的目录上运行。默认使用 Gemini 4 Neon Medium，每批提交日文、字幕 ID 和时间码，并附上相邻日文作上下文。每批成功后缓存，重跑时复用输入和模型相同的结果。

~~~powershell
$out = 'data/output/subtitles/aqours-year2-02m00s-v2'
.\yakiniku.ps1 neon-review --out $out --jobs 3
~~~

`neon-review/comparison.json` 包含每条的原译、独立译文和疑点，并标出句间 3 秒及以上的空档供回听。空档可能是停顿或转场。把同目录的 `decisions.template.json` 另存为 `decisions.json`，以字幕 ID 为键写入要采纳的 `zh`、`ja` 或复核记录 `note`。对已有中文的字幕，省略 `zh` 会沿用当前译文。中文留空的首次转写默认使用 Neon 译文，可先作为待校样稿。底稿有变动时再运行审校命令，以新的模板核对并保存决定。

在网页的「待复核」中打开一条字幕，点击「回听原句」可试听当前时间段。Neon 提供具体修改时会显示建议日文和简中。点「采纳建议」把两项带入编辑器并标为已复核，再点「保存」写入工程。已有文字备注可继续回听和手动编辑。

~~~powershell
.\yakiniku.ps1 neon-export --out $out --decisions "$out/neon-review/decisions.json"
~~~

成品在 `neon-reviewed`，包含日文源文件、可编辑译稿、日文 SRT、简中 SRT、双语 SRT 和顶部双语 ASS。

### 在工作台用 Gemini 校对（无需 API Key）

在字幕编辑器或「漏句候选」里点「Gemini 校对」，下载并解压材料包。在 Gemini 桌面应用或网页端，把 `audio.wav` 和可选的 `frame.jpg` 加入对话，再粘贴 `prompt.txt` 的内容。Gemini 返回后，把 JSON 粘贴回工作台，先点「查看建议」，确认内容后再采纳。

校对材料包含原片时间码、目标字幕 ID 和附近台词。工作台会检查导回的建议是否仍对应当前工程和字幕。独立漏句可以作为新字幕加入，疑似叠话的结果可以记录在相关主句的备注里。采纳结果写入网页修订稿。

### 后台分批翻译与续跑

`batch-translate` 从现有工程提取待译字幕，按原片时间选段，把独立批次写到 `--run` 下的 `requests`。每批包含待译字幕 ID、日语、时间码、附近台词和命中的可选词表条目。已有中文的字幕会保留。

```powershell
.\yakiniku.ps1 batch-translate --out $out --run $run --start 510 --duration 90 --batch-size 8
.\yakiniku.ps1 batch-translate --out $out --run $run --start 510 --duration 90 --batch-size 8 --responses $responses
```

`$out` 是含 `source.ja.json` 和 `translation.json` 的工程目录。`$run` 选新的目录来保存批次和导出。省略 `--start` 和 `--duration` 时处理整个工程。需要使用词表时，两条命令都加 `--glossary`。

`$responses` 中的返回文件与 `requests` 使用相同的编号。每份返回需有请求的 `request_id`，以及 `cues` 数组。数组中的每项提供 `id`、`zh` 和可选的 `note`。时间从本地底稿读取。发现少译、重复 ID、空译文、外来 ID 或时间字段时，任务停在该批。修正后用相同参数重跑，已接受的批次会从 `accepted` 复用。全部有效后在 `translated` 输出独立字幕工程和双语 SRT／ASS。

本机配置 API Key 后，可直接在后台调用 Gemini，默认使用 `gemini-4-hydrogen`。给该模式单独使用一个 `$geminiRun`。后台只发送待译日语、时间码、附近字幕及命中的词表条目。

```powershell
.\yakiniku.ps1 batch-translate --out $out --run $geminiRun --start 510 --duration 90 --batch-size 8 --gemini
```

遇到 502、503 或 504 时，单批最多请求三次。权限或计费问题会直接暂停。服务恢复后，用同一个运行目录和原命令继续，已通过校验的批次会直接复用。

### 用 Gemini API 复核短片段原声

用 PowerShell 7 将 Gemini API Key 保存到本机用户环境。已经在当前终端设置 `GEMINI_API_KEY` 或 `GOOGLE_API_KEY` 时，可以直接运行审校命令。

```powershell
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', (Read-Host 'Gemini API Key' -MaskInput), 'User')
.\yakiniku.ps1 gemini-audio-review $video --start 120 --duration 10 --out $out
```

命令在本地裁取指定音轨和区间，然后把最多 60 秒的音频交给 Gemini Developer API，默认模型为 `gemini-4-neon`。`--track` 从 0 开始，也可以用 `--model` 选择其他支持音频的模型。结果写到 `gemini-audio-<音轨>-<起始毫秒>-<实际时长毫秒>.json`，其中包含日文候选、简中译文、叠话标记和换算到原片的近似时间码。用作回听和审校建议，正式字幕依然由原流程导出。

接口用法和密钥获取见 [Gemini 音频文档](https://ai.google.dev/gemini-api/docs/audio) 和 [Gemini API Key 文档](https://ai.google.dev/gemini-api/docs/api-key)。

### 每部作品的词表

在本地素材旁加一个同名 `.glossary.tsv` 文件，例如 `live.mp4` 对应 `live.glossary.tsv`。UTF-8 文件每行写日文术语、期望的简中写法和可选的误识别写法，各列用制表符分隔，同一术语的多个别名用 `|` 分隔。新建网页任务时会读取词表，继续任务时沿用创建时的版本。

~~~tsv
スクフェス	SIF	スクーベース|スクベス
Aqours	Aqours	アクア
~~~

网页先生成原始日语底稿。词表为部分长空档的复识提供术语上下文。开启 Neon 时，命中的术语条目会一同发送。对于能匹配到的误识别写法，校对建议只替换对应术语，保留句子的其余文字和时间轴。完整话题标签优先匹配。CLI 的 `recheck-gaps` 和 `neon-review` 均可用 `--glossary <TSV 路径>` 指定词表；单独运行 `transcribe` 时也可用该选项比较带术语提示的转写。

## 复识字幕空档

`recheck-gaps` 默认检查至少 3 秒的空档，包括片段前后。它按原始转写记录读取同一条音轨，将空档切成短窗，通过第二套日语模型复识。用 `--min-gap` 可以调整要检查的空档时长。

网页新建工程也会检查较短的句间空档和长字幕内部未对齐的片段。程序先检查是否有语音证据，再局部复识。CLI 可用 `--short-gaps` 开启同样的检查。网页中可以回听候选，句间候选可加入字幕，句内候选可跳到原句校对。

~~~powershell
$video = (Get-ChildItem 'data/input/videos/* 一年级篇*.mp4').FullName
$out = 'data/output/subtitles/aqours-year1-02m00s-validation'
.\yakiniku.ps1 recheck-gaps $video --out $out --model 'data/cache/models/kotoba-whisper-v2.0-faster'
~~~

候选句和原片时间码写入 `gap-review/candidates.json`，播放器可载入 `gap-review/candidates.ja.srt` 辅助回听。候选中可能有重复、误听和近似时间。确认后可以在可编辑译稿的 `insertions` 里添加带独立 ID 的新条目，再运行审校和导出。

叠话检测为可选的本地复核步骤。将 [sherpa-onnx 的 pyannote 3.0 ONNX 模型](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/models.html#sherpa-onnx-pyannote-segmentation-3-0) 中的 `model.int8.onnx` 放到 `data/cache/models/pyannote-segmentation-3.0/` 后，网页新建工程会标记疑似同时说话的片段。CLI 可用 `--overlap-model <ONNX 路径>`。提示可回听或跳到原句，原有日语底稿和字幕导出照常使用已有校对内容。

已配置 CUDA 和 cuDNN 的电脑可以在本地 `data/cache/runtime.json` 中加上 `"recheck_device": "cuda"`。Windows 运行库 DLL 可置于 `data/cache/cuda-runtime/`，或由系统环境提供。网页优先用 GPU 跑 Kotoba 空档复识，若执行失败则使用 CPU 继续该阶段。从命令行运行时，将 DLL 所在目录加入当前终端的 `PATH`，再用 `recheck-gaps --device cuda`。驱动及运行库的兼容要求见 [faster-whisper 的 GPU 安装说明](https://github.com/SYSTRAN/faster-whisper#gpu)。
