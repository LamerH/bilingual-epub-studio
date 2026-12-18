# Bilingual EPUB Studio

> **纯本地、零服务器的通用双语 EPUB 合成与可视化校对工具**  
> *Zero-server Web App & Python CLI for building clean multilingual bilingual EPUBs — 100% client-side, flexible base layout, EPUB3 pop-up translations, and interactive paragraph review.*

🌐 **在线使用（GitHub Pages）**：**[https://lamerh.github.io/bilingual-epub-studio/](https://lamerh.github.io/bilingual-epub-studio/)**

---

## 项目简介

**Bilingual EPUB Studio** 用于将两本不同语言的电子书（如 **日+中**、**英+中**、**英+法** 等）按章节与段落精准对齐，合成为排版干净、严格符合 XML/EPUB3 规范的双语电子书；同时也支持对已有双语 EPUB 进行「译文换芯」。

项目同时提供两套完全对齐的实现：
1. **纯前端网页应用（`docs/`）**：无后端、无外部依赖、零 Node 构建，基于浏览器原生 ES Modules 与 `CompressionStream` 在本地完成全部解压、对齐、校对和打包，**电子书全程不会上传到任何服务器**。
2. **Python 命令行工具（`epub-merge`）**：适合批量脚本处理、自动化校验，或对日文汉字按需补充假名/罗马音 `<ruby>` 注音。

---

## 核心特性

- **自由指定母版（`embed` 自由融合模式）**
  - 任意两本单语（或双语 + 单语）EPUB 均可自由选择以哪一本作为 **母版（Base EPUB）**。
  - 完整保留母版原有的排版样式、高清插图、目录与独有特典章节。
  - **TOC 跨插图分章感知**：自动识别被全页插图拆分为多个 `.xhtml` 的同一逻辑章节（常见于英文官方轻小说 EPUB），完整合并对齐后再精准写回各自原文件。
- **双语书换芯（`swap` 替换模式）**
  - 以已有双语 EPUB 为底本，保留原外文段落与全书插图，将旧译文按段替换为更优质的译文版本，并自动将新译文多出的特典章节追加至书末及目录。
- **多语言智能对齐引擎**
  - 支持 **中日（JA ↔ ZH）**、**英中（EN ↔ ZH）**、**英法/拉丁语系（EN ↔ FR）** 及 **同语种（ZH ↔ ZH）**。
  - 融合日文新字体/繁简汉字同源词锚点、段长比例分布、对话引号与句末标点特征、数字/专名匹配，支持 **1:1 / 2:1 / 1:2 / 3:1 / 1:3** 动态规划段落合并与手动段落锚点分段锁定。
- **智能杂音剥离与 `<ruby>` 注音保留**
  - 当拿一本已有双语书作为「原文来源」提取单语时，可自动识别并滤除其中的旧译文段落，剥离 `koboSpan` / 内联 `opacity` 污染与重复 ID，同时**完整保留原文自带的 `<ruby>` / `<rt>` 振假名注音**。
- **三种译文展示模式（外语阅读友好）**
  - **直接上下对照（`parallel`，默认）**：默认原文在上防剧透，原文采用 `opacity: 0.4` 柔和淡色（亮/暗/护眼主题自适应），译文保持正常高对比度。
  - **EPUB3 弹窗译文（`popup`）**：正文仅展示清爽原文，段尾附小巧 `[译]` 角标；点击即弹出阅读器原生悬浮译文窗，不打乱分页排版。
  - **原生 `<details>` 折叠（`details`）**：零 JS 的标准 HTML5 `<details><summary>` 行内折叠块，按需点击展开。
- **待复查段落可视化校对工作台（网页端）**
  - 自动筛出低置信度或未匹配段落，按章节并排对比展示（实时显示配对比例与左右字数对比）。
  - 支持**上下相邻段落幽灵预览 + 一键向上/向下自由合并任意多段**、首尾独立移除、快速跳转起点、一键跳过或恢复自动匹配。
  - **一次校对，多次切换导出**：完成人工校对后，可直接在「上下对照 / EPUB3 弹窗 / `<details>` 折叠」三种模式间切换并重复导出，校对记录全程保留。
- **损坏 XHTML 自动修复与严格 XML 校验**
  - 自动修复野生 EPUB 常见的游离 `</br>`、未闭合 `<br>`、HTML 命名实体（`&nbsp;` 等）与裸 `&`，并在打包前对全书所有 XHTML / OPF / NCX / SVG 执行严格 XML 良构性校验（确保 0 错误）。

---

## 阅读器兼容性参考

| 展示模式 | Apple Books (iOS / macOS) | Koodo Reader (≥ 2.4.7) | Thorium / Readest / Foliate | 传统 EPUB2 阅读器 |
| :--- | :---: | :---: | :---: | :---: |
| **直接上下对照 (`parallel`)** | ✅ 完美支持 | ✅ 完美支持 | ✅ 完美支持 | ✅ 完美支持 |
| **EPUB3 弹窗译文 (`popup`)** | ✅ 原生悬浮弹窗 | ✅ 原生悬浮弹窗 | ✅ 原生悬浮弹窗 | ↪️ 退化为锚点跳转 |
| **原生折叠标签 (`details`)** | ✅ 行内展开/收起 | ⚠️ 点击被翻页层拦截（推荐用弹窗） | ✅ 行内展开/收起 | ↪️ 退化为默认常显 |

---

## 网页端使用指南

### 1. 直接在线使用
打开 **[https://lamerh.github.io/bilingual-epub-studio/](https://lamerh.github.io/bilingual-epub-studio/)** 即可使用：
1. **选择模式与文件**：拖入原文 EPUB 与译文 EPUB。
2. **设置母版与样式**：选择以哪本书为母版、段落上下顺序（默认原文在上）、语言对与译文展示方式（上下对照 / EPUB3 弹窗 / `<details>` 折叠）。
3. **对齐分析与可视化校对**：点击「开始对齐分析」，在「待复查段落可视化校对面板」中核对少量低置信度条目（可用 `▲ 并入上一段` / `▼ 并入下一段` 自由合并长段落，或点 `跳过`）。
4. **导出 EPUB**：点击「导出 EPUB」，通过严格 XML 校验后直接下载成品电子书（也可随时切换展示方式再次导出）。

### 2. 本地静态运行 / 离线使用
网页端位于 [`docs/`](docs/) 目录，无需安装 Node.js 或任何前端依赖，用任意静态服务器即可本地运行：

```bash
python -m http.server 8000 -d docs
```

浏览器访问 `http://localhost:8000` 即可。

---

## Python CLI 命令行用法

适合批量处理、脚本集成，或需要调用形态素分析器（`fugashi` + `unidic-lite`）为日文汉字额外生成假名/罗马音 `<ruby>` 注音的场景（需要 Python ≥ 3.11，推荐使用 [`uv`](https://docs.astral.sh/uv/)）：

```bash
# 安装环境
uv sync

# 1. 自由母版融合（例如：以精排中译本为母版，嵌入日文/英文原文，默认上下对照）
uv run epub-merge merge target_zh.epub source_orig.epub -o bilingual.epub --mode embed --report report.json

# 2. 导出 EPUB3 弹窗译文版（适合 Koodo Reader 2.4.7+ / Apple Books 外语学习）
uv run epub-merge merge target_zh.epub source_orig.epub -o bilingual_popup.epub --mode embed --display popup

# 3. 导出原生 <details> 折叠版
uv run epub-merge merge target_zh.epub source_orig.epub -o bilingual_fold.epub --mode embed --display details --fold-label "译文"

# 4. 双语书换芯模式（替换旧双语书中的译文并追加特典章节）
uv run epub-merge merge old_bilingual.epub better_zh.epub -o merged.epub --mode swap --report report.json

# 5. 单独对任意 EPUB 执行严格 XML 良构性校验
uv run epub-merge validate bilingual.epub
```

### CLI 主要参数说明

| 参数 | 可选值 / 默认值 | 说明 |
| :--- | :--- | :--- |
| `--mode` | `swap`（默认）\| `embed` | `embed`：将第二本书按段嵌入第一本母版书；`swap`：替换双语底本中的旧中文并追加特典 |
| `--lang-pair` | `auto`（默认）\| `ja-zh` \| `en-zh` \| `en-fr` \| `zh-zh` \| `cross` | 指定对齐语言对（默认自动检测文字脚本） |
| `--order` | `secondary-first`（默认）\| `base-first` | `embed` 模式下的段落顺序：默认嵌入文本在上、母版文本在下 |
| `--display` | `parallel`（默认）\| `popup` \| `details` | 译文展示方式：直接上下对照 / EPUB3 弹窗脚注 / `<details>` 折叠 |
| `--fold-label` | 字符串（留空自动匹配） | 自定义弹窗角标（默认 `译`）或折叠按钮文字（默认 `译文`） |
| `--extract-filter` | `auto`（默认）\| `all` \| `ja` \| `zh` \| `en` \| `opacity` \| `kobo` \| `css:<特征>` | 从双语副本提取单语时的过滤规则（`auto` 自动识别并剔除旧译文） |
| `--ruby` | `none`（默认）\| `hiragana` \| `romaji` | 是否为无注音的日文汉字额外生成平假名或 Hepburn 罗马音注音（原书自带 `<ruby>` 始终保留） |
| `--names` | CSV 路径（可选） | 配合 `--ruby romaji` 使用的专名读音覆盖表（每行 `汉字,Romaji`） |
| `--no-extras` | 布尔开关 | `swap` 模式下不追加译文书独有的末尾特典章节 |
| `--min-sim` | 浮点数（默认 `0.25`） | 低于该相似度的无锚点配对将跳过不写入 |
| `--report` | JSON 路径（可选） | 输出详细的章节与段落对齐诊断报告 |
| `--dry-run` | 布尔开关 | 仅执行对齐并输出报告，不写入 EPUB 文件 |

---

## 项目目录结构

```text
bilingual-epub-studio/
├── docs/                           # 纯前端零构建 Web 应用（直接由 GitHub Pages 托管）
│   ├── index.html                  # 主界面与待复查段落可视化校对工作台
│   ├── favicon.svg                 # 极简双色开本纯矢量网页图标
│   ├── style.css                   # 响应式亮/暗双主题样式
│   └── js/
│       ├── zip.js                  # 零依赖 EPUB ZIP 读写引擎（基于原生 CompressionStream）
│       ├── xmlfix.js               # XHTML 容错修复与严格 XML 校验
│       ├── epub.js                 # OPF / Spine / TOC 逻辑章节解析器
│       ├── align.js                # 多语言章节与段落动态规划对齐算法
│       ├── merge.js                # 两阶段分析/导出合成核心与 EPUB3 样式注入
│       └── app.js                  # 前端状态管理与可视化范围伸缩校对交互
├── src/bilingual_epub_studio/      # Python CLI 核心包（与前端逻辑对称）
│   ├── epubio.py                   # ZIP 容器读写、TOC 解析与严格 XML 校验
│   ├── xmlfix.py                   # 基于 lxml 的 XHTML 修复与规范化序列化
│   ├── align.py                    # 多语言对齐算法（支持 1:1 ~ 3:1 合并与手动锚点）
│   ├── merge.py                    # embed / swap 双模式管线与三种译文展示渲染
│   ├── ruby.py / romaji.py         # 可选日文分词注音与长音罗马音转换
│   └── cli.py                      # epub-merge 命令行入口
└── tests/
    └── test_core.py                # 核心对齐、修复、过滤、折叠与弹窗单元测试
```

---

## 开发测试与隐私版权说明

- 运行测试套件：
  ```bash
  uv run pytest -v
  ```
- **隐私与版权**：网页端所有处理均在用户本地浏览器内存中完成，无任何网络上传行为。本仓库不包含、也不接受提交任何受版权保护的电子书文件（`.gitignore` 已默认屏蔽 `*.epub`、`*.zip`、`local_samples/`、`output/` 与对齐报告 JSON）。

## License

[MIT License](LICENSE)
