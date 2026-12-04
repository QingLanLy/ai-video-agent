---
name: video-project
description: 根据 video-spec.md、design.md 和 audio-manifest.json，创建带逐幕配音、整幕字幕和真实时间轴的 HyperFrames 工程。
---

# 课程版多场景视频工程生成方法

## 任务边界

本 Skill 只负责生成工程文件。不要执行 shell、npm、npx、HyperFrames CLI 或 FFmpeg，
不要声称已经执行 snapshot、preview 或 render。

`/video-spec.md`、`/design.md` 与 `/audio-manifest.json` 是只读业务契约；
只允许修改 `/video-project/`。上一阶段的
`/multiscene-demo/` 只用于理解工程契约，不要复制或修改它。

VideoSpec 中的 `duration` 是 TTS 前的规划值。生成最终工程时，
`audio-manifest.json` 中每幕的 `duration_seconds` 才是唯一时长真值。

## 硬性契约优先级

- 本 Skill 中规定的目录、文件名、HTML 元素、`data-*` 属性、音频引用、
  时间值和时间轴注册方式都是确定性校验契约，不是视觉建议。
- 必须把契约要求直接写在指定的 HTML 元素上。不能用 CSS、
  `<meta name="viewport">`、JavaScript 赋值、注释或说明文字替代必需的
  `data-*` 属性。
- 特别注意：顶层 `video-root` 自己必须同时拥有
  `data-width="1080"` 和 `data-height="1920"`。只给场景挂载点写画布
  属性，或只给 `#root` 写 `width: 1080px; height: 1920px;`，都不合格。
- 所有画面、字幕和配音时间必须服从 `audio-manifest.json` 的实测时长；
  不能混用 VideoSpec 的估算时长。
- 如果视觉实现与硬性契约冲突，先满足硬性契约，再调整视觉实现。

## 必须执行的步骤

1. 使用 `write_todos` 列出读取输入、规划时间轴、生成工程、读回检查四个阶段；
2. 依次读取完整的 `/video-spec.md`、`/design.md` 和
   `/audio-manifest.json`，不得只处理前三幕；
3. 把 `design.md` 中的配色、字体、安全区与动效约束贯彻到全部场景；
4. 写文件前先整理逐场景契约表，至少包含 `scene_id`、场景文件名、音频
   文件名、`start_seconds`、音频清单中的 `duration_seconds` 和
   `end_seconds`；
5. 按 VideoSpec 顺序，使用音频清单的实测时长累计每幕 `data-start`；
   第一幕从 0 开始，后一幕的开始时间必须等于前一幕的结束时间；
6. 为每幕创建一个独立 Sub-composition；
7. 创建顶层 `index.html`，连续挂载全部场景；
8. 为每幕在顶层创建唯一 `<audio>`，使其与对应场景同起同止；
9. 把每幕 narration 原样放入 `data-role="subtitle"` 元素，作为全幕可见字幕；
10. 创建配置、npm 脚本和 `build-report.md`；
11. 读回 `index.html`、`package.json`、`hyperframes.json`、
    `build-report.md` 和每个场景文件；
12. 确认场景数量、音频数量、ID、开始时间、时长和总时长与音频清单一致；
13. 直接检查 `index.html` 中 `video-root` 的开始标签，确认同一个标签上
    明确写有 `data-width="1080"`、`data-height="1920"` 和音频清单的
    精确总时长，不能根据 CSS 或 viewport 推断；
14. 读回 `index.html` 和全部场景文件，确认每一处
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
├── assets/audio/        # WAV 由外层 Python 复制，Agent 只负责引用
└── compositions/
    ├── scene-01.html
    ├── scene-02.html
    └── ...与 VideoSpec 中的场景一一对应
```

不要生成或伪造 WAV 字节。不要引入图片、网络素材或渲染输出。
只能创建上述目录树中列出的工程文件，不要生成任何未列出文件、
子目录或占位物。`assets/audio/` 只需建立空目录，WAV 会由外层
Python 复制。

`vendor/` 不由 Agent 创建。后续沙箱会在断网环境中从镜像复制已锁版的
`gsap.min.js`，生成审核截图后再把同一文件下载到本地
`video-project/vendor/gsap.min.js`。

## `package.json`

固定使用课程沿用的 HyperFrames 版本：

```json
{
  "name": "ai-video-project",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "npx --yes hyperframes@0.9.19 preview",
    "timeline": "npx --yes hyperframes@0.9.19 timeline --json",
    "snapshot": "npx --yes hyperframes@0.9.19 snapshot --at 2,6,10,14 --output output/snapshots",
    "render": "npx --yes hyperframes@0.9.19 render --quality draft --fps 30 --output output/preview.mp4"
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
     data-duration="<audio-manifest.json 中的实测总时长>"
   >
   ```

4. `data-width` 和 `data-height` 必须写在上面的 `<main>` 自身。以下内容
   都不能替代这两个属性：
   - `<meta name="viewport" content="width=1080, height=1920">`；
   - `html, body { width: 1080px; height: 1920px; }`；
   - `#root { width: 1080px; height: 1920px; }`；
   - 只在各场景挂载点上写 `data-width` 和 `data-height`。
5. 顶层 `#root` 的 CSS 尺寸使用 `width: 100%; height: 100%;`。真实画布
   尺寸由根节点的 `data-width` 和 `data-height` 声明；
6. 根节点 `data-duration` 必须等于音频清单的实测总时长，写纯数字，
   不带 `s`、`ms` 或其他单位；
7. 每幕有且只有一个挂载节点，类名包含 `clip`；
8. 挂载点的 ID、`data-composition-id` 与场景 ID 完全一致；
9. `data-composition-src="compositions/<scene-id>.html"`，其中 scene id
   与真实文件名完全一致；
10. `data-start` 使用音频实测时长累计的开始时间，`data-duration` 使用
    本幕实测音频时长，二者都写纯数字秒数，不带单位；
11. 每个挂载点都写入 `data-track-index="1"`、`data-width="1080"`、
   `data-height="1920"`；
12. 第一幕 `data-start="0"`，后一幕开始时间等于前一幕开始时间与实测
    时长之和，最后一幕结束时间等于 `video-root` 的总时长；
13. 挂载点数量必须与 VideoSpec 和音频清单的场景数完全一致，不要创建
    占位、重复或额外场景；
14. 在 `<head>` 中使用 `<script src="vendor/gsap.min.js"></script>` 加载
    GSAP 3.15.0；不得使用 CDN、HTTP URL 或其他网络资源；
15. 只创建一个 `gsap.timeline({ paused: true })`，并注册到
    `window.__timelines["video-root"]`；
16. 不把子场景时间轴手动加入顶层时间轴；
17. 不给 `video-root` 添加 `data-composition-src`；
18. 每幕配音写为 `<audio id="voice-<scene-id>">`，`src` 指向
    `assets/audio/<scene-id>.wav`，`data-start` 和 `data-duration` 与场景挂载点
    完全一致，并使用 `data-track-index="2"` 与 `data-volume="1"`；
19. 每个 `<audio>` 必须有唯一且非空的 ID，不添加 `crossorigin`，不调用
    `play()`、`pause()` 或 seek，音频播放由 HyperFrames 管理。

场景挂载点应采用下面的结构，只替换本次场景的 ID、实测时间和序号：

```html
<div
  id="scene-01"
  class="clip"
  data-composition-id="scene-01"
  data-composition-src="compositions/scene-01.html"
  data-start="0"
  data-duration="3"
  data-track-index="1"
  data-width="1080"
  data-height="1920"
></div>
```

配音结构示例：

```html
<audio
  id="voice-scene-01"
  src="assets/audio/scene-01.wav"
  data-start="0"
  data-duration="3"
  data-track-index="2"
  data-volume="1"
></audio>
```

## 每个场景文件的契约

每个 `compositions/<scene-id>.html` 都是 Sub-composition：

1. 使用 `<template>` 包住运行时需要的 `<style>`、DOM 和 `<script>`；
2. 根节点必须是 `id="root"`，并使用 `#root` 设置样式；
3. `#root` 使用 `width: 100%; height: 100%`，画布由 `data-width` 和
   `data-height` 描述；
4. 根节点 Composition ID 与文件名一致，并写入本幕实测音频时长；
5. 页面必须包含完整 narration，以及 `text_elements` 的每一项；
6. 完整 narration 必须原样放在唯一的 `data-role="subtitle"` 元素中。
   该字幕元素不设置 `data-start`、`data-duration` 或 `data-hidden`，
   因此它会在整个 Sub-composition 窗口内持续可见；
7. 画面只使用标题、视觉意图、关键词、口播、场景编号和简单几何装饰；
8. 设计参数必须来自 `/design.md`，不得用 Skill 示例值覆盖它；
9. 当前课程工程不提供字体文件。`index.html` 和所有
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
10. 安全区必须满足 `/design.md` 的约束；
11. 每幕只创建一个 `gsap.timeline({ paused: true })`，注册键与场景 ID 一致；
12. 使用 `fromTo()` 明确动画起点和终点，不调用 `play()`；
13. 不使用 `Date.now()`、`performance.now()`、无种子的 `Math.random()`、网络读取
    或用户交互状态；
14. 不对 `.clip` 补间 `display`、`visibility` 或 `autoAlpha`；
15. 不用 CSS `transform` 设置随后还要由 GSAP 补间的初始位移；
16. 正文不用 `<br>` 强制换行，标题、说明和口播保持不重叠。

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
    data-duration="3"
  >
    <!-- 标题和全部 text_elements 作为可见文本写在这里 -->
    <div data-role="subtitle">这里原样放置本幕完整 narration</div>
  </main>

  <script>
    const timeline = gsap.timeline({ paused: true });
    window.__timelines["scene-01"] = timeline;
  </script>
</template>
```

场景根节点的 `data-width`、`data-height` 和 `data-duration` 必须是静态
HTML 属性。不能只写进 CSS、JavaScript、注释或 `meta viewport`。旁白和
`text_elements` 也必须真正出现在可见 DOM 文本中，不能只放在注释、
`aria-label`、`data-*` 属性或 JavaScript 字符串里。

每幕必须恰好有一个 `data-role="subtitle"` 元素。它的可见文本必须包含
完整 narration，且该元素不能带 `data-start`、`data-duration` 或
`data-hidden`，否则字幕不再覆盖整幕。

## HyperFrames 常见工程问题

生成工程时必须主动避开以下问题：

- 不要用 CSS 画布尺寸替代 Composition 根节点的 `data-width` 和
  `data-height`；
- 不要把独立顶层合成放进 `<template>`，也不要让场景子合成脱离
  `<template>`；
- 不要在时间属性后加 `s` 或 `ms`，所有时间属性都使用纯数字秒数；
- 不要混用 VideoSpec 估算时长和音频实测时长；顶层、挂载点、场景根、
  配音和报告的时间都必须来自同一份 `audio-manifest.json`；
- 不要遗漏场景、重复场景，或在 `compositions/` 中留下 VideoSpec 未声明
  的额外 `.html` 文件；
- 不要让挂载点的 `data-composition-id`、`data-composition-src` 与场景文件
  根节点的 `data-composition-id` 不一致；
- 不要注册未暂停的 GSAP 时间轴；每个 Composition 只注册一个时间轴，
  注册键必须与该 Composition ID 完全一致；
- 不要把配音 `<audio>` 嵌入另一个带 `data-start` 的普通计时元素；配音
  直接放在顶层 `video-root` 中，并自行声明开始时间和时长；
- 不要给 `<audio>` 添加 `crossorigin`，不要省略或重复音频 ID，也不要用
  JavaScript 手动控制播放、暂停或 seek；
- 不要只创建 `<audio>` 标签却遗漏实际 `src`，或让 src 偏离固定路径
  `assets/audio/<scene-id>.wav`；
- 不要给整幕字幕添加局部时间窗口或隐藏属性；
- 不要使用网络请求、当前时间、无固定种子的随机数、异步加载结果或用户
  交互状态决定渲染结果；
- 不要在子合成根节点上硬编码 `width: 1080px; height: 1920px;`；子合成
  根节点 CSS 使用 `100%`，实际画布由 `data-width` 和 `data-height` 提供；
- 除契约要求的场景根 `id="root"` 外，场景内部元素 ID 应带场景前缀，
  例如 `scene-01-title`，避免拼装后互相冲突。

## `build-report.md`

报告必须记录真实输入、场景文件和累计时间，并明确哪些动作尚未执行：

```markdown
# Video Project Build Report

## Input
- video-spec.md
- design.md
- audio-manifest.json

## Scenes
- scene-01: compositions/scene-01.html, start=0s, duration=4s

## Files
- index.html
- package.json
- hyperframes.json
- meta.json

## Not Executed by Agent
- snapshot
- preview
- render
```

场景列表必须来自本次 VideoSpec，开始时间和时长必须来自本次
`audio-manifest.json`，不得照抄示例。

## 提交前强制自检

结束任务前，必须重新读取实际生成的文本文件并逐项核对。不要凭记忆判断
已经写对，也不要因为 CSS 中出现 1080×1920 就认为画布契约已经满足。

### 1. 文件与场景集合

- `index.html`、`package.json`、`hyperframes.json`、`meta.json`、
  `.gitignore`、`build-report.md` 全部存在；
- `compositions/` 中的 `.html` 文件集合与 VideoSpec 的全部 `scene_id`
  一一对应，没有缺失或多余文件；
- Agent 不生成或伪造 WAV；它只引用固定路径。外层 Python 会在 Agent
  完成后把音频清单对应的冻结 WAV 复制进 `assets/audio/`。

### 2. 顶层合成

- `index.html` 中恰好有一个 `<main id="root"
  data-composition-id="video-root">`；
- 在同一个 `<main>` 开始标签上直接存在 `data-width="1080"`、
  `data-height="1920"` 和音频清单中的正确总时长；
- 逐个核对场景挂载点的 ID、src、start、duration、track index、width 和
  height；
- 相邻场景时间连续，最后一幕结束时间等于音频清单总时长；
- 文件中恰好创建一个 `gsap.timeline({ paused: true })`，并注册为
  `window.__timelines["video-root"]`。

### 3. 配音

- 顶层 `<audio>` 数量与场景数完全一致，每幕恰好一个；
- 每个音频 ID 精确为 `voice-<scene-id>`，且所有 ID 唯一、非空；
- 每个 src 精确为 `assets/audio/<scene-id>.wav`，没有 `crossorigin`；
- `data-start`、`data-duration` 与同幕画面完全一致，并使用
  `data-track-index="2"` 和 `data-volume="1"`；
- 没有任何手动 `play()`、`pause()` 或 seek 代码。

### 4. 逐场景子合成与字幕

- 每个文件恰好有一个 `<template>`，且 `<style>`、`<main id="root">` 和
  `<script>` 都在模板内；
- 场景根节点在同一个开始标签上直接写有匹配的
  `data-composition-id`、`data-width="1080"`、
  `data-height="1920"` 和本幕实测音频时长；
- 场景的 narration 和全部 `text_elements` 都能在可见 DOM 文本中找到；
- 每幕恰好有一个 `data-role="subtitle"` 元素，其中包含原样 narration，
  且没有 `data-start`、`data-duration` 或 `data-hidden`；
- 每个场景恰好创建一个 `gsap.timeline({ paused: true })`，注册键与场景
  ID 完全一致。

### 5. 配置与报告

- `package.json` 中 `dev`、`timeline`、`snapshot`、`render` 四个
  脚本都显式使用 `hyperframes@0.9.19`；
- `hyperframes.json` 的 `authoringSkill` 精确等于 `general-video`；
- `meta.json` 具有非空字符串 `id` 和 `name`；
- `build-report.md` 包含 `audio-manifest.json`、全部场景 ID，以及按音频
  清单计算的开始时间和时长；
- 报告明确记录 snapshot、preview 和 render 尚未由 Agent 执行，
  不能伪造成功。

### 6. 最后一眼检查

重点直接查看以下两个开始标签。属性可以换行，但必须位于对应的根元素上：

```html
<main id="root" data-composition-id="video-root" data-width="1080" data-height="1920" ...>
<main id="root" data-composition-id="scene-XX" data-width="1080" data-height="1920" ...>
```

只有以上检查全部通过，才能结束视频工程生成任务。

## 完成条件

- 已读取 `/video-spec.md`、`/design.md` 和 `/audio-manifest.json`；
- 所有场景均实际使用当前运行的设计参数；
- 每个场景都有且只有一个同名 Composition；
- `index.html` 连续挂载全部场景；
- 各幕 `data-start`、`data-duration` 和总时长都来自音频清单；
- 每幕都有一个唯一 ID 的配音 `<audio>`，与对应画面同起同止；
- 每幕 narration 原样显示为整幕字幕，并包含全部画面文字；
- 所有时间轴都暂停创建并使用匹配的 Composition ID 注册；
- 已写入并读回关键文件；
- 顶层 `video-root` 本身明确具有 `data-width="1080"` 和
  `data-height="1920"`，不是由 CSS、viewport 或子场景间接表示；
- 没有生成目录契约之外的文件、子目录或占位物；
- 没有执行 snapshot、preview 或 render。
