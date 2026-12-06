# 烤肉工坊架构与界面设计说明

本文档说明烤肉工坊（Yakiniku Studio）的**系统架构、核心模块边界、数据文件契约、HTTP API 结构、视觉设计系统以及双工作台交互与响应式规范**。

---

## 1. 系统总体架构

工作台采用**单机前后端分离 + 文件系统持久化 + 子进程隔离推理**架构：前端构建产物（`web/dist/`）由本地 FastAPI 服务直接托管；所有重计算（转写、空档复识、本地翻译、FFmpeg 压制、漫画 OCR 与嵌字）均运行在后台线程或受控子进程中，确保界面响应流畅且支持故障恢复。

```mermaid
flowchart LR
    subgraph UI["前端 SPA (React 19 + TS + Vite)"]
        SubUI["字幕工作台\nmain.tsx / WaveformTrack /\nCaptionOverlay / ShareVideo"]
        MangaUI["漫画工作台\nMangaWorkbench /\nMangaRegionDrawing / MangaStylePanel"]
    end

    subgraph API["本地 FastAPI 服务 (127.0.0.1:8765)"]
        SubAPI["studio_web.py / video_export_web.py\n字幕 / 媒体 / 词表 / 视频导出 API"]
        MangaAPI["manga_web.py\n漫画库 / 页面 / 框编辑 / 样式 API"]
        JobMgr["web_jobs.py\n任务注册与断电恢复"]
    end

    subgraph Core["Python 核心流水线"]
        ASR["subtitles.py / audio_media.py\n分块转写 & 接缝去重"]
        Recheck["dialogue_review.py / overlap_review.py\nKotoba 复识 & pyannote 叠话"]
        Trans["batch_translation.py / local_translation.py\nHy-MT 分批落盘 & 断点续跑"]
        Review["semantic_review.py / subtitle_repair.py\nmanual_review.py / cue_split.py"]
        Export["caption_layout.py / share_video.py / burn_video.py\nASS 样式、MP4 渲染与软字幕封装"]
        MangaCore["manga.py\n气泡检测 / OCR / 翻译 / 保守嵌字"]
    end

    subgraph Runtime["本地引擎与模型 (data/cache/)"]
        FFmpeg["FFmpeg (libx264 / AAC)"]
        Whisper["faster-whisper & Kotoba"]
        Llama["llama-server + HY-MT1.5-1.8B"]
        OCR["Tesseract.js (manga_ocr) + pyannote ONNX"]
    end

    FS[("本地文件系统\ndata/input/ · data/cache/ · data/output/")]

    SubUI <--> SubAPI
    MangaUI <--> MangaAPI
    SubAPI --> JobMgr
    MangaAPI --> JobMgr
    SubAPI --> ASR & Recheck & Trans & Review & Export
    MangaAPI --> MangaCore
    MangaCore --> Review & Trans
    ASR & Recheck --> Whisper & OCR
    Trans --> Llama
    Export & ASR --> FFmpeg
    MangaCore --> OCR
    Core <--> FS
```

### 1.1 后端模块职责划分

| 模块 | 职责说明 |
| --- | --- |
| `studio_web.py` | 主 FastAPI 应用入口，托管前端静态资源、安全响应头中间件与路径边界校验，并注册字幕工程、媒体、波形、审校和后台任务路由 |
| `glossary_presets_web.py` | 注册跨工程通用术语库 CRUD、工程叠加词库绑定与跨工程字幕样式/应援色预设库路由 |
| `lyrics_timing_web.py` | 注册外部 `.srt`/`.ass` 字幕导入、高清原片换绑、时间轴平移与 Live 官方歌词对齐/唱段管理路由 |
| `video_export_web.py` | 注册音频分享、视频硬压与软字幕封装路由，共用压制队列、进度和结果发布 |
| `manga_web.py` | 挂载到主应用的漫画子路由，管理漫画 PDF 上传、后台构建任务、页面图/掩码图读取、框坐标与阅读顺序更新、样式预览、整册重嵌与 PDF/ZIP 导出 |
| `web_jobs.py` | 轻量级 `JobStore`：持久化异步任务状态并在服务重启时将残留 `running` 回收为 `interrupted`，支持网页端一键续跑 |
| `env_doctor.py` | 纯 Python 标准库环境体检与路径安全解析模块（供 `doctor.ps1`、`studio_web.py`、`manga_web.py` 复用）：检测 Python / FFmpeg `libx264` / Node / 依赖 / 前端构建 / GGUF 与 Whisper 模型 / GPU 与字体，并对缺失或跨机失效的 `runtime.json` 路径执行安全回退 |
| `download_models.py` | 纯 Python 标准库离线模型与 `llama.cpp` 下载校验模块（供 `download-models.ps1` 与 `setup.ps1 -DownloadModels` 调用）：支持 `.part` 断点续传、HF 镜像切换、GGUF 文件头校验与免 GitHub API 限流的 `llama.cpp` 资产解析 |
| `subtitles.py` | 字幕 CLI 与核心转写/导出引擎，含 >30 分钟素材 5 分钟分块转写、`dedupe_chunk_cues()` 接缝去重与单调重编号、SRT/ASS 生成及 Neon 审校 |
| `audio_media.py` | 基于 FFmpeg 实测解码的音频/视频探测、时长读取、试听 M4A 缓存与音频波形峰值采样 |
| `local_translation.py` | 管理 `llama-server.exe` 本地环回进程与 Hy-MT1.5-1.8B 推理协议、GPU/CPU 回退、单句/批量局部重译及高频口语误译守护规则（含 `結構 → 结构/构造`） |
| `cloud_translation.py` | 可选自带 API Key 在线大模型翻译通道（OpenAI 兼容 & Google Gemini API），密钥脱敏存储于 `data/cache/llm-api.json`，支持连通性测试、带前后 5 句上下文的字幕批量润色与漫画单框重译 |
| `batch_translation.py` | 分批翻译调度器与检查点状态机（`requests/` → `accepted/` → `translated/`），支持本地模型、手动回填与 Gemini API 三种模式 |
| `dialogue_review.py` | 音频工程「对白疑点」独立分析（Kotoba 复识分歧、疑似接话/叠话），输出只读参考标记，不覆盖译稿 |
| `speaker_cluster.py` | 零额外模型依赖的离线声学说话人聚类辅助（FFmpeg 16 kHz PCM + NumPy MFCC/基频 K-means++），生成候选分组与代表句供回听确认与批量角色映射 |
| `overlap_review.py` | 基于 `sherpa-onnx` pyannote 3.0 ONNX 模型的本地同时说话（叠话）片段检测 |
| `semantic_review.py` | 日中语义与质量审校引擎（繁简归一化、数值/小数/单位/角色数量匹配、反问与否定反转、截断检测），同时服务字幕与漫画 |
| `subtitle_repair.py` | 自动漏句补入决策（比对 Kotoba 与 faster-whisper 文本/时间/语音活动，过滤重叠与相邻重复）与词表安全替换 |
| `cue_split.py` | 词级时间码拆分候选与非破坏式字幕结构操作：一分为二（`apply_split`）、紧邻合并（`apply_merge`）、逻辑删除（`apply_delete`）与恢复（`apply_restore`） |
| `glossary.py` | 解析 `.glossary.tsv` 与系列词表 JSON，执行按优先级合并、命中检索与完整话题标签优先匹配 |
| `glossary_store.py` | 跨工程通用术语库存储（`data/output/.glossary-library.json`）与漫画逐框术语提示计算（`manga_term_hints()`），统一服务字幕与漫画工作台 |
| `term_discovery.py` | 纯标准库日语专名与高频词发现引擎：提取未入库的高频片假名、人名称谓、地名/机构、话题标签与低置信重复词并返回代表例句，同时服务字幕与漫画「提取专名」向导 |
| `live_scene.py` | 纯标准库视频场景模式引擎（生放送 vs Live 演出）：内置场景基础词库、Live 间奏幻觉过滤、歌词句末标点清洗，以及单曲/多曲目（`=== 曲名 ===`）官方歌词假名模糊对齐 |
| `caption_layout.py` | 最多 8 层的字幕与自定义文字样式模型（`caption-layout.json`）、视频/音频默认样式模板及 ASS 样式脚本序列化 |
| `burn_video.py` | 视频工程硬压与软字幕封装引擎：基于纯 `ffmpeg -i` 分辨率探测、Pillow 透明 RGBA PNG 字幕叠加层与 FFmpeg `concat` + `overlay` 实现零 `libass` 依赖的片段/全片硬压（带实时进度/ETA），并提供 `-c copy` 秒封 MKV（ASS）/ MP4（`mov_text`）软字幕 |
| `share_video.py` | 将音频字幕与 `caption-layout.json` 渲染为 `1280×720`（16:9）或 `1080×1920`（9:16）、`25fps` H.264/AAC MP4（带 `-progress` 实时进度/ETA、可选 `showwaves` 动态波形与底部进度条，及对 >`2000ms` 静态尾段自动切片） |
| `manual_review.py` | 免 API Key 的 Gemini 校对材料包打包（`audio.wav` + `frame.jpg` + `prompt.txt`）与返回 JSON 的工程/字幕 ID 一致性校验 |
| `gemini_api.py` / `gemini_audio.py` | Gemini Developer API 封装与 60 秒以内短音频片段原声复核 |
| `live_scene.py` / `vocal_separation.py` | 生放送/Live 内置词库、幻觉过滤、多曲目双语/LRC/分唱成员歌词对齐，以及零 PyTorch 的 UVR MDX-Net ONNX 离线人声分离（纯 NumPy STFT/iSTFT + ONNX Runtime + FFmpeg 重采样，仅用于 Live 转写） |
| `caption_presets.py` / `subtitle_import.py` | 跨工程字幕样式与成员应援色预设库（`.caption-presets.json`）及纯标准库外部 `.srt` / `.ass` 双语字幕解析导入引擎 |
| `manga.py` | 漫画汉化全链路引擎（PDF 拆页、参考图配准、气泡与文字区域检测、Tesseract OCR、清字掩码生成、Hy-MT 翻译、安全区与字迹偏离检查、本机字体排版渲染、PDF/ZIP 打包） |

### 1.2 前端组件结构（`web/src/`）

| 组件 | 职责 |
| --- | --- |
| `main.tsx` | 顶层应用壳、顶栏工作台切换（字幕 ↔ `#manga`）、字幕工作台三栏编排、12 个次级抽屉/工作台的 `React.lazy` + `Suspense` 按需加载、50 步编辑撤销/重做栈、倍速播放与任务轮询控制 |
| `CueRow.tsx` / `VirtualCueList.tsx` | `React.memo` 字幕单行组件与零依赖虚拟滚动列表，支持点击原地展开行内编辑器与播放自动跟随高亮 |
| `CueEditor.tsx` | 紧凑型行内字幕编辑器（单行可折叠起止时间胶囊、`⋯` 弹簧操作菜单、可读性/CPS 实时徽章、自然断行与术语提示） |
| `StudioSheet.tsx` / `StudioModal.tsx` | 居中自适应工具浮窗（含最小化浮标与关闭焦点自动回退）、统一确认/输入模态框与弹簧 `ToastBar` |
| `components/`（`PopoverMenu`、`StudioSelect`、`StudioSwitch`、`ScrubSlider`、`PresetThumbGrid`） | 全站统一基础交互原语（彻底替代原生 `<select>` 与数字微调框，基于 `motion/react` `LazyMotion` 弹簧物理） |
| `hooks/useStudioPreferences.ts` / `hooks/useCueHistory.ts` | 封装双主题、侧栏折叠、分栏比例持久化与 50 步字幕编辑撤销/重做栈的自定义 Hook |
| `Timeline.tsx` | 底部双语分轨时间轴组件，整合 `WaveformTrack`、对白疑点标记、日/中双轨色块点击跳句与播放头同步 |
| `NewProjectDialog.tsx` | 「AI 转写新建 / 导入已有 SRT·ASS」双模式新建工程弹窗，管理素材拖拽导入、场景模式、人声分离、参考歌词与预设选择 |
| `TimingToolsPanel.tsx` | 行内时间轴整体/区间平移与高清原片重新绑定面板 |
| `ProjectGlossaryPanel.tsx` | 行内工程叠加术语库快捷开关面板 |
| `WaveformTrack.tsx` | 视频与音频共用的波形画布渲染、播放头拖动、当前字幕左右边缘拖拽调轴（防重叠吸附）与 `Shift`/模式框选加句 |
| `subtitleMetrics.ts` | 字幕单行视觉宽度与阅读语速（CPS）计算引擎，及按中/日文标点与语义居中换行的自然断行/合并单行工具 |
| `CaptionOverlay.tsx` | 播放器画面有效区域（排除黑边）内的多图层实时预览、拖拽与方向键微调 |
| `CaptionSettings.tsx` | 8 层字幕样式编辑器、「观前说明」快捷模板、Live 歌词样式与成员/角色应援色配置（内置 12 色板 + 自定义取色），状态持久化至后端 `caption-layout.json` |
| `SplitEditor.tsx` | 词级时间码拆分弹窗与拆分点前后局部试听 |
| `EpisodeEditor.tsx` / `SeriesGlossary.tsx` | 音频系列/分集设置与系列词表行内编辑面板 |
| `ShareVideo.tsx` | 音频分享视频 16:9/9:16 双画幅与片段/整集切换、封面上传、实时预览 Scrub 条与异步压制下载 |
| `BurnVideo.tsx` | 视频工程硬压成品面板：片段试压/全片压制切换、播放头取时、字幕轨道/层开关、CRF 画质档位、成片回看与 MP4/ASS 下载 |
| `http.ts` | 分享与硬压面板共用的 HTTP 检查与 JSON 请求构造，支持请求取消和二进制响应 |
| `SubtitleSearchReplace.tsx` | 字幕跨句批量查找替换面板：日/中范围搜索、差异高亮预览、逐条勾选批量保存及替换日文后一键局部重译 |
| `SpeakerClusterPanel.tsx` | 音频离线说话人聚类辅助面板：候选分组、代表句回听与定位、批量角色映射 |
| `GeminiReview.tsx` | 免 API Key Gemini 校对材料包导出、JSON 粘贴预览与选择性采纳 |
| `MangaWorkbench.tsx` | 漫画工作台主视图：工程/PDF 导入、页码缩略图导航、翻页与对比视图、气泡检视器、单框拟声词样式预设与逐框校对 |
| `MangaSearchReplace.tsx` | 漫画全册跨页搜索与选择性批量替换面板（仅原子重嵌受影响页面） |
| `MangaRegionDrawing.tsx` | 原图交互画框层：补框、拆成两框、重画框坐标采集与清字掩码覆盖预览 |
| `MangaMaskEditor.tsx` | 单框清字掩码局部放大画布：提供「补擦画笔 / 保留橡皮」、笔刷滑块与撤销，原子保存并重嵌本页 |
| `MangaStylePanel.tsx` | 漫画整册嵌字样式面板：本机字体选择、字号/字色/描边控制与当前气泡实时预览 |
| `GlossaryLibrary.tsx` | 顶栏跨工程通用术语库抽屉：支持新建/编辑/删除可复用作品词表、查看并一键复制内置生放送/Live 场景基础词库，供字幕工程热叠加与漫画工程复用 |
| `JobsPanel.tsx` | 顶栏统一后台任务队列与诊断日志抽屉：合并展示字幕与漫画任务进度、阶段日志、stderr 尾段复制、续跑与工程直达 |
| `EnvDoctorPanel.tsx` | 顶栏只读环境自检抽屉：展示 Python / FFmpeg / 模型 / GPU / 字体就绪状态与修复指引 |
| `LlmSettingsDrawer.tsx` | 顶栏可选在线模型 API 配置抽屉：OpenAI 兼容 / Gemini 预设、脱敏密钥保存、连通性测试与清除 |
| `TermDiscoveryPanel.tsx` | 字幕与漫画双工作台共用的「专名与高频词自动提取向导」面板：候选分类展示、回听/跳句核对、规范日文/译名/别名编辑、一键入库及可选同步日文纠偏与重译 |
| `LyricsAlignPanel.tsx` | Live 演出官方歌词对齐与唱段管理面板：支持单曲/多曲目歌单、中日双语对照、`.lrc` 文件导入与时间邻近对齐、直填官方中文译文、区间批量标歌词/MC、一键生成 `♪ 歌名` 角标与句末标点清洗 |

---

## 2. 核心数据流与文件契约

项目以**透明、可人工检查的本地文件**作为唯一事实源（不依赖外部数据库）：

### 2.1 字幕工程目录（`data/output/subtitles/<project>/`）

```text
<project>/
├── source.ja.json          # 不可变日语转写源稿（含单调 ID u0001..uNNNN、起止毫秒、词级时间戳、来源媒体、可选 scene / vocal_separated 标记）
├── source.ja.srt           # 源稿 SRT 副本
├── translation.json        # 初版译稿（ja_edit / zh / note / insertions）
├── web-edits/              # 网页端人工保存的修订稿与导出产物，与源稿隔离
├── caption-layout.json     # 最多 8 层字幕样式、位置百分比与观前说明配置
├── gap-review/             # 空档/短空档复识候选与叠话标记（candidates.json / candidates.ja.srt）
├── dialogue-review/        # 音频「对白疑点」独立分析缓存
├── local-translation/      # Hy-MT 分批翻译检查点（requests/ -> accepted/ -> translated/）
├── speaker-clusters.json   # 音频离线说话人聚类候选分组缓存
├── burn-video/             # 视频硬压配置及最新压制成品 MP4 / 同样式 ASS
└── share-video/            # 分享视频配置、上传封面与最新导出 MP4 / 零起点 SRT
```

字幕导出文件为 `ja.srt`（日文）、`zh-Hans.srt`（简中）、`ja-zh.srt`（双语）和 `ja-zh.ass`（带样式的双语）。

关键工程约束：
- **字幕 ID 贯通全链路**：`u0001` 等 ID 绑定源稿、修订稿、审校建议、拆分来源与语义告警，避免时间微调导致关联错位。
- **长素材接缝处理**：>30 分钟素材按 5 分钟分块转写后，由 `dedupe_chunk_cues()` 按 `(start_ms, end_ms)` 排序、移除被包含/重叠的重复段、利用词级时间戳裁掉跨缝重复前缀，并重排单调 ID。
- **断点续跑契约**：`batch_translation.py` 仅将通过完整性校验（无漏译、无重复/外来 ID、无空译文）的批次原子写入 `accepted/`；重跑时直接跳过已有 `accepted/` 批次，原文件 `mtime` 保持不变。

### 2.2 漫画工程目录（`data/output/manga/<project>/`）

```text
<project>/
├── pages.json              # 全册结构（页面尺寸、style 整册字体配置、各页 regions 坐标/阅读顺序/OCR 溯源/审校状态）
├── render-status.json      # 渲染拦截记录
├── review-queue.json       # 待复核条目与计数
└── 001/                    # 逐页目录，后续为 002/、003/ 等
    ├── original.png        # 原始日文页
    ├── clean.png           # 清字修复后的底图
    ├── mask-<id>.png       # 对应气泡的清字掩码
    └── translated.png      # 最终嵌字成品页
```

PDF 和工程 ZIP 在导出时生成，由浏览器下载。

关键安全兜底逻辑：
- 保留 OCR 溯源字段（`ja_raw_ocr`、`ja_primary_ocr`、`ja_recheck`）与初始译文（`zh_initial`），便于审校时追溯误译源头。
- 自动嵌字前依次校验：OCR 置信度 → `semantic_review.py` 语义与数值校验 → 文本框安全区溢出检查 → 嵌字区域与原字迹偏离度检查；任一高风险触发均**回退保留原图**并写入 `needs_review`，重译保存后会立即重跑校验并清理已解除的旧告警。

---

## 3. HTTP API 设计概览

所有接口挂在 `http://127.0.0.1:8765/api/` 下，遵循「短操作同步返回 JSON，耗时任务返回 `202 Accepted` + 任务状态轮询」约定：

| 分组 | 核心端点 | 说明 |
| --- | --- | --- |
| **字幕库与任务** | `GET /api/library`、`POST /api/jobs`、`POST /api/jobs/{key}/retry`、`GET /api/jobs/{key}` | 列出素材/工程/任务；创建或续跑异步转写与翻译任务 |
| **工程编辑与导出** | `GET/PUT /api/projects/{p}`、`PUT /api/projects/{p}/caption-layout`、`POST /api/projects/{p}/export/{name}` | 读取工程（含语义/术语提示）、保存网页修订、保存 8 层样式、导出 SRT/ASS |
| **音频辅助能力** | `GET /api/projects/{p}/waveform`、`POST/GET /api/projects/{p}/dialogue-review`、`GET /api/projects/{p}/split-hints/{id}`、`POST /api/projects/{p}/split` | 波形峰值、对白疑点异步扫描、词级拆分候选与执行拆分 |
| **系列与词表** | `PUT /api/projects/{p}/radio-episode`、`GET/PUT /api/radio-series/{s}/glossary`、`GET /api/projects/{p}/term-hints` | 分集归属、系列词表读写、按句术语命中建议 |
| **分享视频** | `GET/PUT /api/projects/{p}/share-video`、`POST .../cover`、`POST .../preview`、`POST .../render`、`GET .../status` | 配置读写、封面上传、单帧预览图生成、异步 MP4 压制与下载 |
| **视频硬压与软封** | `GET/PUT /api/projects/{p}/burn-video`、`POST .../render`、`GET .../status`、`POST .../softsub` | 硬字幕 MP4、进度查询与 MKV/MP4 软字幕下载 |
| **Gemini 校对包** | `POST /api/projects/{p}/gemini-review/packet`、`POST .../import` | 打包单句/候选音频帧材料，校验并预览导入结果 |
| **漫画工作台** | `GET /api/manga/library`、`POST /api/manga/upload`、`POST /api/manga/projects`、`GET /api/manga/jobs/{id}` | 漫画库枚举、PDF 上传与异步构建任务 |
| **漫画逐页编辑与样式** | `GET /api/manga/projects/{p}`、`PUT .../pages/{i}/layout`、`PUT .../regions/{r}`、`POST .../batch-replace`、`POST .../render`、`POST .../style-preview`、`PUT .../style`、`GET .../export/{kind}` | 页面/原图/成品/掩码读取、画框与顺序更新、单框保存与跨页批量替换（仅原子重嵌受影响页）、气泡样式实时预览、整册重嵌与 PDF/ZIP 下载 |

---

## 4. 视觉设计系统（v3.1 Obsidian & Mica Floating Studio）

界面以中性底板承载悬浮圆角岛屿面板，突出视频、漫画与文字内容。黑曜石暗色为首次打开时的默认值，云母日间可在顶栏切换，选择持久化在本机。设计令牌定义在 [web/src/styles/tokens.css](web/src/styles/tokens.css)，光学与空间层定义在 [web/src/styles/recordly-craft.css](web/src/styles/recordly-craft.css)。

| 角色 | 黑曜石暗色（Dark） | 云母日间（Light） |
| --- | --- | --- |
| 画布底板与悬浮卡片面 | `#090a0e` / `#13161d` | `#eef1f6` / `#ffffff` |
| 控件槽与低对比分隔线 | `#1b1f29` / `rgba(255,255,255,0.08)` | `#f4f6fa` / `rgba(15,23,42,0.08)` |
| 主强调色与播放头 | `#e11d48`（带顶部 `1px` 内高光倒角） | `#e11d48`（带顶部 `1px` 内高光倒角） |

- **圆角与空间阶梯**：统一采用 `--radius-sm: 6px`（标签/小控件）、`--radius-md: 10px`（输入框/列表卡/弹出菜单）、`--radius-lg: 14px`（悬浮岛屿面板）、`--radius-pill: 999px`（胶囊切换器与播放按钮），面板间保持 `10px` 呼吸间距。
- **统一基础原语**：全站零原生 `<select>`，所有下拉、开关、数值滑杆与预设网格统一由 `StudioSelect`、`StudioSwitch`、`ScrubSlider`、`PresetThumbGrid` 与 `PopoverMenu` 承担。
- **弹簧动效与减弱动态**：全局接入 `<MotionConfig reducedMotion="user">` 与 `LazyMotion + domAnimation` 轻量弹簧物理；系统开启减弱动态效果时，取消滑块位移、弹窗缩放及悬停位移。

---

## 5. 双工作台版式与核心交互设计

### 5.1 全局顶栏

- 桌面顶栏高 `52px`（毛玻璃质感），容纳品牌标识、胶囊式双工作台切换、**弹簧弹出式工程切换器**、场景徽章、内联查找替换、硬压/分享入口、防抖自动保存状态与唯一高光「导出」主 CTA；全局工具（术语库、任务队列、模型 API、环境自检）收进右侧 `PopoverMenu`。
- 切换字幕和漫画前检查当前草稿。漫画工作台使用 `#manga` URL Hash。

### 5.2 字幕工作台版式与交互

- **全宽 `100dvh` 悬浮岛屿**：默认隐藏左侧常驻工程侧栏（按 `Ctrl+B` 或在工程切换器中可随时固定/收起），让视频点阵舞台、右侧检视器与底部全宽时间轴占满视口。
- **行内直接编辑 + 播放自动跟随**：点中字幕列表任意卡片即原地平滑展开 `CueEditor`，不再在底部弹出独立表单抢占列表空间；开启「跟随」后，播放视频时当前句带柔和指示并自动滚入视野（不抢占编辑焦点）。
- **内联查找替换 + 居中自适应工具弹窗**：搜索与替换在右侧搜索栏下方原位展开，完全不遮挡视频；硬压、分享、歌词对齐、调轴与词库等工具使用居中 `StudioSheet` 弹窗（支持点击背景与 `Escape` 关闭并自动回退焦点至原触发按钮，也可最小化至右下角浮标）。
- **舞台磁吸与双击编辑**：字幕层在有效画面内拖动接近水平/垂直中线（`50%`）时自动磁吸并显示 `1px` 虚线参考线（按住 `Alt` 跳过吸附）；双击画面字幕直接定位并展开对应句的行内编辑框。
- **直觉时间轴**：播放头逐帧同步媒体位置；支持选中字幕条边缘拖拽调时长、中间区域整块平移（邻句防重叠钳制 + 悬浮等宽时间气泡）、`Ctrl + 滚轮` `1×–8×` 丝滑缩放以及双击轨道空白处快速插句。
- 字幕层仅在实际画面范围内接受拖放和方向键定位。中日文本的显示区域相交时，预览自动留出间距。项目保存、ASS 与视频导出继续使用 `caption-layout.json` 中的手动锚点与样式。

### 5.3 漫画工作台版式与交互

- **与字幕工作台一致的 `100dvh` 悬浮岛屿架构**：默认隐藏左侧常驻工程侧栏（`Ctrl+B` 切换），工程标题升级为 `PopoverMenu` 工程切换器；上方为紧凑工程头与翻页工具条，下方左侧为点阵底板双栏对比画布、右侧为独立滚动的气泡检视器。
- **工具弹窗统一**：「提取专名 / 全册替换 / 工程词表 / 嵌字样式」统一使用居中 `StudioSheet` 浮窗，不再下推画布；「导出整册」使用 `PopoverMenu`；单框字号倍率使用 `ScrubSlider`，清字/确认开关使用 `StudioSwitch`。
- **画布双模切换**：
  - 常规校对模式：原图与嵌字成品双栏并排（`.manga-compare`），点击任意气泡框双向联动右侧编辑器。
  - 画框模式（补框 / 拆成两框 / 重画框）：自动切为单栏原图（`.manga-compare.drawing`），开启十字准星绘制层（`touch-action: none`）；勾选「显示清字范围」时以半透明琥珀橙掩码层（`.manga-mask-layer`）直接覆盖在原图上核对去字边界。
- **气泡视觉状态编码**：

| 状态 | 边框样式 | 语义 |
| --- | --- | --- |
| 默认 | 2px 半透明紫红实线 | 常规已识别气泡 |
| 选中（`selected`） | 3px 绛红实线 + 暖白外描边 | 当前编辑中的气泡 |
| 待复核（`review`） | 2px 琥珀虚线 + 淡琥珀底 | OCR/语义审校存疑，需人工确认 |
| 拦截（`blocked`） | 2px 告警红实线 + 淡红底 | 超安全区、偏离原字迹或高风险错译，已回退保留原图 |
| 已完成（`done`） | 2px 青绿实线 | 人工确认通过 |
| 未启用（`disabled`） | 2px 灰褐色点线 | 仅保留原图不嵌字 |

- **嵌字样式面板**：左栏为字体、字号上限、字色、描边色及「载入推荐样式」操作，右栏实时展示当前气泡的真实后端渲染裁剪图，确认后一键「应用到整册」。

---

## 6. 响应式断点设计

双工作台的响应式规则定义在 [web/src/styles/desktop-studio.css](web/src/styles/desktop-studio.css) 与 [web/src/styles/recordly-craft.css](web/src/styles/recordly-craft.css)。

| 视口宽度 | 布局 |
| --- | --- |
| `> 1180px` | 完整桌面态：单行 `52px` 顶栏、悬浮岛屿并排、全宽时间轴。 |
| `<= 1180px` | 半屏紧凑态：顶栏次级按钮折叠文字保留图标与提示，保护工程切换器可读宽度。 |
| `<= 1000px` / `<= 900px` | 解除 `100dvh` 锁定为自然纵向流：视频、时间轴、检视器依次排列，漫画对比与检视器纵向排列。 |
| `<= 620px` | 触屏小窗态：悬浮岛屿间距收紧至 `6px`、圆角 `10px`，浮窗与菜单自动适配屏幕宽度。 |

---

## 相关文档

- [README.md](README.md) — 日常使用指南
- [PRODUCT.md](PRODUCT.md) — 产品定位、功能全景与演进路线
- [DEVELOPMENT.md](DEVELOPMENT.md) — 环境安装、本地模型配置、CLI 与测试
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) — 开发迭代与验收日志
