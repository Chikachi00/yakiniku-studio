# 烤肉工坊

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

本地 React 与 TypeScript 工作台，通过 FastAPI 接现有的 Python 和 FFmpeg 流程。

## Users

主要用户是想给日语生放送制作简中外挂字幕的个人爱好者，在自己的 Windows 电脑上预览和校对。

## Product Purpose

从本地视频生成可编辑的日语原稿和日中双语字幕，让人能快速跳到疑点回听、修稿和导出。

## Operating Context

熟悉的工作顺序是选择原片、生成初稿、回听疑点、导出双语字幕。通过字幕 ID 保留转写、修订和复识候选之间的关系。

## Capabilities and Constraints

视频和工作文件保存在本机。日语转写和空档复识通过本地模型执行。主动开启 Neon 翻译时提交日文、ID 和时间码。已有源稿可直接打开，导出日文、简中或双语 SRT，以及双语 ASS。界面使用简体中文。

## Evidence on Hand

已有 Aqours 日语语音样片、原片时间码、双语 SRT 和 ASS 以及复识候选。现有素材归本地预览。

## Product Principles

- 先看到原片和文本，再作改动。
- 让疑点能直接定位到声音。
- 保留可追溯的原稿和可独立导出的修订稿。
