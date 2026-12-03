---
name: video-project
description: 根据工作目录中的 video-spec.md 和 design.md，在 video-project 中创建可检查的多场景 HyperFrames 工程。
---

# 课程版多场景视频工程生成方法

## 任务边界

本 Skill 只负责生成工程文件。不要执行 shell、npm、npx、HyperFrames CLI 或 FFmpeg，
不要声称已经完成检查、预览或渲染。

## 硬性契约优先级

- 本 Skill 中规定的目录、文件名、HTML 元素、`data-*` 属性、时间值和
  时间轴注册方式都是确定性校验契约，不是视觉建议。
- 必须把契约要求直接写在指定的 HTML 元素上。不能用 CSS、
  `<meta name="viewport">`、JavaScript 赋值、注释或说明文字替代必需的
  `data-*` 属性。
- 特别注意：顶层 `video-root` 自己必须同时拥有
  `data-width="1080"` 和 `data-height="1920"`。只给场景挂载点写画布
  属性，或只给 `#root` 写 `width: 1080px; height: 1920px;`，都不合格。
- 如果视觉实现与硬性契约冲突，先满足硬性契约，再调整视觉实现。

## 必须执行的步骤

1. 使用 `write_todos` 列出读取输入、规划时间轴、生成工程、读回检查四个阶段；
2. 读取完整的 `/video-spec.md` 和 `/design.md`，不得只处理前三幕；
3. 把 `design.md` 中的配色、字体、安全区与动效约束贯彻到全部场景；
4. 写文件前先整理逐场景契约表，至少包含 `scene_id`、文件名、
   `start_seconds`、`duration_seconds` 和 `end_seconds`；
5. 按 VideoSpec 顺序累计每幕的 `data-start`；第一幕从 0 开始，后一幕
   的开始时间必须等于前一幕的结束时间；
6. 为每幕创建一个独立 Sub-composition；
7. 创建顶层 `index.html`，连续挂载全部场景；
8. 创建配置、npm 脚本和 `build-report.md`；
9. 读回 `index.html`、`package.json`、`build-report.md` 和每个场景文件；
10. 确认场景数量、ID、开始时间、时长和总时长与 VideoSpec 一致；
11. `authoringSkill` 应该是固定值 `general-video`，不能理解为工程文件夹
    的名字。完成后读回 `hyperframes.json`，确认该字段完全一致；
12. 直接检查 `index.html` 中 `video-root` 的开始标签，确认同一个标签上
    明确写有 `data-width="1080"`、`data-height="1920"` 和正确的
    `data-duration`，不能根据 CSS 或 viewport 推断；
13. 读回 `index.html` 和全部场景文件，确认每一处
    `font-family` 都只使用 `system-ui, sans-serif`，并确认没有出现
    `PingFang`、`Hiragino`、`YaHei`、`Noto Sans`、`SF Pro`、
    `Helvetica Neue` 或 `-apple-system`。
    
例如，场景时长依次为 3、5、4 秒时：

```text
scene-01: start=0, duration=3
scene-02: start=3, duration=5
scene-03: start=8, duration=4
video-root: duration=12
```

## 必须生成的目录

```text
/video-project/
├── .gitignore
├── build-report.md
├── hyperframes.json
├── index.html
├── meta.json
├── package.json
└── compositions/
    ├── scene-01.html
    ├── scene-02.html
    └── ...与 VideoSpec 中的场景一一对应
```

不要生成音频、字幕、图片、网络素材或渲染输出。

## `package.json`

固定使用课程沿用的 HyperFrames 版本：

```json
{
  "name": "ai-video-project",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "npx --yes hyperframes@0.9.19 preview",
    "check": "npx --yes hyperframes@0.9.19 check",
    "timeline": "npx --yes hyperframes@0.9.19 timeline --json",
    "snapshot": "npx --yes hyperframes@0.9.19 snapshot --at 2,6,10,14 --output output/snapshots",
    "render": "npx --yes hyperframes@0.9.19 render --quality draft --fps 30 --strict --output output/preview.mp4"
  }
}
```

`.gitignore` 至少包含：

```gitignore
output/
.hyperframes/
.thumbnails/
```

## `hyperframes.json` 与 `meta.json`

`hyperframes.json` 必须是有效 JSON，并包含：

```json
{
  "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
  "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
  "paths": {
    "blocks": "compositions",
    "components": "compositions/components",
    "assets": "assets"
  },
  "media": { "autoProxy": true },
  "authoringSkill": "general-video"
}
```

`meta.json` 至少包含字符串字段 `id` 和 `name`，统一使用 `ai-video-project`。

## 顶层 `index.html` 契约

1. 顶层是 Standalone Composition，不使用 `<template>`；
2. `<body>` 中必须直接存在且只能存在一个顶层合成根节点；
3. 顶层根节点必须是 `<main>`，并在同一个开始标签上直接写全以下属性：

   ```html
   <main
     id="root"
     data-composition-id="video-root"
     data-width="1080"
     data-height="1920"
     data-duration="<全部场景时长的精确总和>"
   >
   ```

4. `data-width` 和 `data-height` 必须写在上面的 `<main>` 自身。CSS、
   `<meta name="viewport">`、JavaScript，以及只写在场景挂载点上的属性，
   都不能替代它们；
5. 顶层 `#root` 的 CSS 尺寸使用 `width: 100%; height: 100%;`，真实画布
   尺寸由根节点的 `data-width` 和 `data-height` 声明；
6. 根节点 `data-duration` 等于全部场景时长之和，写纯数字，不带单位；
7. 每幕有且只有一个挂载节点，类名包含 `clip`；
8. 挂载点的 ID、`data-composition-id` 与场景 ID 完全一致；
9. `data-composition-src="compositions/<scene-id>.html"`，scene id 与真实
   文件名完全一致；
10. `data-start` 使用累计开始时间，`data-duration` 使用本幕时长，二者都
    写纯数字秒数，不带单位；
11. 每个挂载点都写入 `data-track-index="1"`、`data-width="1080"`、
   `data-height="1920"`；
12. 第一幕 `data-start="0"`，后一幕开始时间等于前一幕结束时间，最后
    一幕结束时间等于 `video-root` 总时长；
13. 挂载点数量必须与 VideoSpec 场景数完全一致，不要创建占位、重复或
    额外场景；
14. 在 `<head>` 加载 GSAP 3.15.0；
15. 只创建一个 `gsap.timeline({ paused: true })`，并注册到
    `window.__timelines["video-root"]`；
16. 不把子场景时间轴手动加入顶层时间轴；
17. 不给 `video-root` 添加 `data-composition-src`。

场景挂载点应采用下面的结构，只替换本次场景的 ID、时间和序号：

```html
<div
  id="scene-01"
  class="clip"
  data-composition-id="scene-01"
  data-composition-src="compositions/scene-01.html"
  data-start="0"
  data-duration="4.2"
  data-track-index="1"
  data-width="1080"
  data-height="1920"
></div>
```

## 每个场景文件的契约

每个 `compositions/<scene-id>.html` 都是 Sub-composition：

1. 使用 `<template>` 包住运行时需要的 `<style>`、DOM 和 `<script>`；
2. 根节点必须是 `id="root"`，并使用 `#root` 设置样式；
3. `#root` 使用 `width: 100%; height: 100%`，画布由 `data-width` 和
   `data-height` 描述；
4. 根节点 Composition ID 与文件名一致，并写入本幕 `data-duration`；
5. 页面必须包含完整 narration，以及 `text_elements` 的每一项；
6. 画面只使用标题、视觉意图、关键词、口播、场景编号和简单几何装饰；
7. 设计参数必须来自 `/design.md`，不得用 Skill 示例值覆盖它；
8. 当前课程工程不提供字体文件。`index.html` 和所有
   `compositions/*.html` 中的 CSS `font-family` 只能使用
   `system-ui, sans-serif`。禁止使用任何具名字体或操作系统字体名，
   包括但不限于 `SF Pro Display`、`SF Pro Text`、`-apple-system`、
   `Helvetica Neue`、`PingFang SC`、`Hiragino Sans GB`、
   `Microsoft YaHei` 和 `Noto Sans SC`。

   如果 `/design.md` 中出现具名字体，只保留其视觉意图，例如字重、
   字号、字距、行距和排版风格，不得把字体名称写入 CSS。
   本条字体可渲染性规则优先于 `/design.md` 中的字体名称。

   只有当工程内真实提供 `.woff2` 字体文件，并且在每个使用该字体的
   Composition 中声明对应的 `@font-face` 时，才允许使用其他字体族。
9. 安全区必须满足 `/design.md` 的约束；
10. 每幕只创建一个 `gsap.timeline({ paused: true })`，注册键与场景 ID 一致；
11. 使用 `fromTo()` 明确动画起点和终点，不调用 `play()`；
12. 不使用 `Date.now()`、`performance.now()`、无种子的 `Math.random()`、网络读取
    或用户交互状态；
13. 不对 `.clip` 补间 `display`、`visibility` 或 `autoAlpha`；
14. 不用 CSS `transform` 设置随后还要由 GSAP 补间的初始位移；
15. 正文不用 `<br>` 强制换行，标题、说明和口播保持不重叠。

每个场景文件都应遵循下面的骨架。`<style>`、场景根节点和 `<script>`
必须位于同一个 `<template>` 内：

```html
<template>
  <style>
    #root {
      width: 100%;
      height: 100%;
      font-family: system-ui, sans-serif;
    }
  </style>
  <main
    id="root"
    data-composition-id="scene-01"
    data-width="1080"
    data-height="1920"
    data-duration="4.2"
  >
    <!-- narration 和全部 text_elements 必须作为可见文本写在这里 -->
  </main>
  <script>
    const timeline = gsap.timeline({ paused: true });
    window.__timelines["scene-01"] = timeline;
  </script>
</template>
```

场景根节点的 `data-width`、`data-height` 和 `data-duration` 必须是静态
HTML 属性。不能只写进 CSS、JavaScript、注释或 `meta viewport`。旁白和
`text_elements` 必须真正出现在可见 DOM 文本中，不能只放在注释、
`aria-label`、`data-*` 属性或 JavaScript 字符串里。

## HyperFrames 常见工程问题

- 不要用 CSS 画布尺寸替代 Composition 根节点的 `data-width` 和
  `data-height`；
- 不要把独立顶层合成放进 `<template>`，也不要让场景子合成脱离
  `<template>`；
- 不要在时间属性后加 `s` 或 `ms`，所有时间属性都使用纯数字秒数；
- 不要遗漏场景、重复场景，或在 `compositions/` 中留下 VideoSpec 未声明
  的额外 `.html` 文件；
- 挂载点的 `data-composition-id`、`data-composition-src` 必须与场景文件
  根节点的 `data-composition-id` 一致；
- 每个 Composition 只注册一个暂停的 GSAP 时间轴，注册键必须与该
  Composition ID 完全一致；
- 不要使用网络请求、当前时间、无固定种子的随机数、异步加载结果或用户
  交互状态决定渲染结果；
- 不要给媒体元素添加 `crossorigin`；如果出现音频元素，每个音频元素都
  必须有唯一 `id`；
- 子合成根节点 CSS 使用 `100%`，实际画布由 `data-width` 和
  `data-height` 提供，不要硬编码 1080px×1920px；
- 除契约要求的场景根 `id="root"` 外，场景内部元素 ID 应带场景前缀，
  例如 `scene-01-title`，避免拼装后冲突。

## `build-report.md`

报告必须记录真实输入、场景文件和累计时间，并明确哪些动作尚未执行：

```markdown
# Video Project Build Report

## Input
- video-spec.md
- design.md

## Scenes
- scene-01: compositions/scene-01.html, start=0s, duration=4s

## Files
- index.html
- package.json
- hyperframes.json
- meta.json

## Not Executed by Agent
- HyperFrames check
- preview
- render
```

场景列表必须来自本次 VideoSpec，不得照抄示例。

## 提交前强制自检

结束任务前必须重新读取实际生成的文件并逐项核对，不能凭记忆判断，也不能
因为 CSS 中出现 1080×1920 就认为画布契约已经满足。

1. 文件集合：固定文件全部存在；`compositions/*.html` 与 VideoSpec 的
   `scene_id` 一一对应，没有缺失或多余文件。
2. 顶层合成：`index.html` 中恰好有一个 `<main id="root"
   data-composition-id="video-root">`，并在同一个开始标签上直接写有
   `data-width="1080"`、`data-height="1920"` 和正确总时长。
3. 场景挂载：逐个核对 ID、src、start、duration、track index、width 和
   height；相邻场景时间连续，最后一幕结束时间等于总时长。
4. 顶层时间轴：恰好创建一个 `gsap.timeline({ paused: true })`，并注册为
   `window.__timelines["video-root"]`。
5. 场景子合成：每个文件都有 `<template>`，且 style、根节点和 script 都
   在模板内；根节点直接写有匹配的 composition id、1080×1920 属性和
   精确时长。
6. 业务文本：每幕 narration 和全部 `text_elements` 都能在可见 DOM 文本
   中找到。
7. 场景时间轴：每幕恰好创建一个暂停时间轴，注册键与场景 ID 完全一致。
8. 配置：五个 npm 脚本都锁定 `hyperframes@0.9.19`；
   `authoringSkill` 精确等于 `general-video`；`meta.json` 有字符串 id/name。
9. 报告：列出全部场景，并明确记录 check、preview 和 render 尚未执行，
   不能伪造成功。

最后重点直接查看这两个开始标签；属性可以换行，但必须位于根元素自身：

```html
<main id="root" data-composition-id="video-root" data-width="1080" data-height="1920" ...>
<main id="root" data-composition-id="scene-XX" data-width="1080" data-height="1920" ...>
```

## 完成条件

- 已读取 `/video-spec.md` 和 `/design.md`；
- 所有场景均实际使用当前运行的设计参数；
- 每个场景都有且只有一个同名 Composition；
- `index.html` 连续挂载全部场景；
- 总时长等于各幕时长之和；
- 每幕包含自己的 narration 和全部画面文字；
- 所有时间轴都暂停创建并使用匹配的 Composition ID 注册；
- 已写入并读回关键文件；
- 顶层 `video-root` 本身明确具有 `data-width="1080"` 和
  `data-height="1920"`，不是由 CSS、viewport 或子场景间接表示；
- 没有执行检查、预览或渲染。
