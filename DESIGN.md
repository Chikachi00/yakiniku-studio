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
| `CueRow.tsx` / `VirtualCueList.tsx` | `React.memo` 字幕单行组件与超过 80 条自动启用的零依赖虚拟滚动列表（配合 `virtualWindow.ts`），保证长工程 60fps 与播放期零全量 diff |
| `CueEditor.tsx` | 独立单句字幕精校编辑器（起止时间微调、可读性/CPS 实时徽章、自然断行、术语提示、演唱者输入、语义告警与 Gemini 建议采纳） |
| `StudioModal.tsx` | 暖纸/深梅双主题统一的 `<dialog>` 确认与输入模态框（全面替换原生 `prompt`/`confirm`）及右下角自动消隐 `ToastBar` 轻提示 |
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

## 4. 视觉设计系统（暖纸手工场刊风）

界面借鉴**手工印刷场刊的暖纸底与克制墨色**，将高饱和颜色留给审校状态与主操作，在长时间高密度校对时降低视觉疲劳。设计令牌全部定义于 [web/src/style.css](web/src/style.css)。

### 4.1 色彩令牌

| 角色 | CSS 变量 | 色值 | 用途 |
| --- | --- | --- | --- |
| **全局底色 / 暖纸面** | `--ground` / `--paper` | `#f6f2e9` / `#fffcf6` | 工作区背景与卡片编辑表面 |
| **侧栏外壳 / 分隔线** | `--light-shell` / `--line` | `#eee7de` / `#e5dcd1` | 左侧工程列表与面板边框 |
| **深梅顶栏 / 品牌徽标** | `--plum` / `--brand-tile` | `#342335` / `#e7b49d` | 顶部全局导航栏与切换激活态 |
| **主操作绛红** | `--accent` / `--accent-hover` | `#842b37` / `#6e1c2c` | 主按钮、选中边框、播放器高亮 |
| **当前句紫粉体系** | `--lavender-soft` / `--lavender-ink` | `#f7e8ed` / `#6b344e` | 当前工程、选中字幕与术语提示 |
| **待复核琥珀体系** | `--review-bg` / `--review-ink` / `--review-edge` | `#f6ebd5` / `#79501e` / `#c48944` | 待复核字幕、漏句标记与疑点气泡 |
| **错误与拦截告警** | `--error-bg` / `--error-ink` | `#f9e4e1` / `#7f2c35` | 报错提示与漫画被拦截高风险气泡 |
| **完成 / 在线状态** | `--online` / 漫画完成态 | `#b8cf96` / `#3f7a4c` | 本地服务在线指示与已确认气泡 |
| **双语时间轴轨道** | `--track-ja` / `--track-zh` / `--track-selection` | `#dfc9d9` / `#edc6b1` / `#9b4b69` | 日语轨、简中轨与当前选中区间 |
| **播放器暗底** | `--video-ground` | `#261e29` | 视频播放区与 16:9 分享视频预览框 |

### 4.2 排版与可访问性

- **字体栈**：
  - 界面与数字（`--type-ui` / `--numbers`）：`"DM Sans Variable", "Microsoft YaHei UI", "PingFang SC", sans-serif`，时间码与页码采用清晰等宽数字节奏。
  - 日文文本（`:lang(ja)` / `--type-ja`）：优先 `"Yu Gothic UI", "Meiryo"`，避免日文假名与汉字在中文字体下笔画变形。
- **焦点与状态表达**：
  - 所有交互控件统一 `2px solid var(--focus)`（`#a34057`）且 `outline-offset: 3px` 的 `:focus-visible` 轮廓。
  - 关键状态**不单靠颜色区分**：漫画气泡同时配合线型（待复核虚线 `dashed`、未启用点线 `dotted`、选中 3px 实线 + 暖白外晕）与左上角编号徽章；字幕待复核配有明确图标与文本原因。

---

## 5. 双工作台版式与核心交互设计

### 5.1 全局顶栏

- 固定 `62px` 深梅顶栏，左侧为品牌徽标与面包屑，中间为「字幕工作台 / 漫画工作台」胶囊切换器（同步 `#manga` URL Hash），右侧显示本地服务在线状态。
- 跨工作台切换前自动检测未保存草稿（如 `mangaDraftPending`），防止误切丢稿。

### 5.2 字幕工作台版式与交互

- **桌面三栏结构**：左侧 `224px` 工程与系列导航栏 + 右侧最大 `1800px` 主工作区（上方工程标题与功能抽屉，中部「原片/波形监控 + 右侧字幕检视器」双栏，底部横跨双栏的真实时间分轨轴）。
- **核心交互原则**：
  - **点即跳**：点击任意字幕行、漏句候选、对白疑点或时间轴/波形位置，播放头立即跳转并同步高亮当前句。
  - **所见即所得样式**：预览字幕层仅在原片有效画面框内（自动剔除上下/左右黑边）接受拖拽与方向键定位，且与 `ShareVideo` 及导出的 ASS 使用同一份 `caption-layout.json` 数据源。
  - **非模态内嵌抽屉**：分集设置、系列词表、字幕样式与分享视频以可折叠卡片面板嵌入页顶，不打断下方原片与字幕列表的对照查阅。

### 5.3 漫画工作台版式与交互

- **工作流布局**：顶部工具条（页码跳转、原图/成品对比或单图视图切换、显示框/隐藏框、嵌字样式开关）+ 下方「左画布舞台（`1.55fr`）+ 右粘性检视器（`0.95fr`，`position: sticky`）」。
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

界面按工作密度提供四档响应式降级（定义于 [web/src/style.css](web/src/style.css)）：

| 断点 | 布局调整 |
| --- | --- |
| **`<= 1150px`** | 侧栏收缩至 `192px`；字幕主工作区收紧列宽比（`1.3fr / 1fr`）；漫画工作台转为上下单栏且检视器取消 `sticky` |
| **`<= 900px`** | 侧栏进一步收至 `160px`；字幕区与分享视频面板转为单列纵向排布（原片 → 时间轴 → 字幕检视器）；工程头部操作区换行堆叠 |
| **`<= 720px`** | 漫画原图/成品对比与嵌字样式面板转为单列，表单输入与按钮最小高度提升至 `44px` 以适配触控 |
| **`<= 570px`** | 左侧工程栏折叠为顶部紧凑条，工程列表改为横向滚动卡片；时间轴轨标签缩窄至 `45px`，保证窄屏下仍可跳转与编辑 |

---

## 相关文档

- [README.md](README.md) — 日常使用指南
- [PRODUCT.md](PRODUCT.md) — 产品定位、功能全景与演进路线
- [DEVELOPMENT.md](DEVELOPMENT.md) — 环境安装、本地模型配置、CLI 与测试
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) — 开发迭代与验收日志
