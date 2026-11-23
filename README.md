# 烤肉工坊

从本地视频的日语音轨生成带原片时间码的日文源稿，编辑译文后导出简中、日中对照字幕。输入视频、模型和字幕产物保存在 Git 忽略的 data 子目录。

## 本地字幕工作台

在项目根目录运行 `.\start-web.ps1`，打开 [字幕工作台](http://127.0.0.1:8765/)。页面会列出已有字幕工程和本地媒体库的视频。

- 新建工程时选原片、起始时间和处理时长。勾选 Neon 后会发送日文字幕及时间码做翻译。
- 任务会记录已完成的阶段。发生错误或重启工作台后，可选择未完成任务并点击「继续处理」。已生成的日语原稿可以先打开审校。
- 点击字幕或时间轴跳转原片。字幕列表可搜索和筛选待复核条目。漏句候选支持试听和加入编辑稿。
- 点击「拆分字幕」可对照词级时间码选择候选，回听拆分点附近，确认前后两段，再重新导出字幕。
- 点击保存将网页修订写到工程自己的 `web-edits` 目录。导出支持日文、简中和双语 SRT，以及双语 ASS。

首次在另一台电脑运行时，准备 Python 3.12、Node.js 和 FFmpeg，并将 FFmpeg 加入 PATH。安装依赖、构建网页，然后把自己的原片放进 `data/input/videos`。

~~~powershell
python -m pip install -r requirements.txt -r requirements-web.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\start-web.ps1
~~~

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
