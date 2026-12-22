<p align="center">
  <img src="assets/stata-apps-mark.svg" width="72" alt="stata-apps 标识">
</p>

<h1 align="center">stata-apps</h1>

<p align="center">
  <b>面向 AI 智能体的交互式 Stata 计量工作台。</b><br>
  <i>Real Stata. Interactive analysis. Reproducible research.</i><br>
  在 AI 对话窗口或浏览器中直接运行 Stata、交互探索模型并导出论文级研究成果。
</p>

<p align="center">
  <img alt="版本 0.1.0（alpha）" src="https://img.shields.io/badge/version-0.1.0%20alpha-555">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-4A4FD6"></a>
  <img alt="Python 3.11 | 3.12" src="https://img.shields.io/badge/python-3.11%20%7C%203.12-4A4FD6">
  <img alt="测试环境：Windows 11 + Stata 18" src="https://img.shields.io/badge/tested%20on-Windows%2011%20%2B%20Stata%2018-555">
</p>

<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="#快速开始">快速开始</a> · <a href="#图表一览">图表一览</a> · <a href="VALIDATION.md">验证说明（英文）</a>
</p>

<p align="center">
  <img src="docs/demo/event-study-browser.gif" width="860" alt="配套浏览器工作台里的 Event Study Lab">
  <br>
  <sub>配套浏览器工作台里的 Event Study Lab · 真实 Stata 计算 · 合成数据 · <a href="docs/demo/event-study-browser.png">查看静图</a></sub>
</p>

> **不是 StataCorp 的官方项目。** stata-apps 是独立的开源项目。Stata 是 StataCorp LLC 的注册商标。
> 使用时需要你自己已授权的 Stata；本软件包不包含任何 StataCorp 的文件。

## 快速开始

**1. 安装**（Python 3.11 或 3.12）：

```bash
uv tool install --python 3.11 stata-apps
# 或者
pipx install --python 3.11 stata-apps
```

**不装 Stata 先体验（可选）：**

```bash
stata-apps demo --open
```

它会在浏览器里打开 Event Study Lab，显示的是事先用真实 Stata 录制的结果，只能使用录制好的设定，页面标有「Mock」。不加 `--open` 时会打印链接，自己复制打开；按 Ctrl+C 退出。

**2. 检查环境，接入 AI 客户端：**

```bash
stata-apps doctor          # 找到 Stata，检查环境
stata-apps setup           # 预览：各客户端配置会改什么
stata-apps setup --apply   # 写入
```

`setup --apply` 会在支持的客户端（Claude Desktop、Claude Code、Codex、Antigravity、OpenCode）配置里加一条 `stata-apps`，保留备份，不改其他条目。加 `--client claude-desktop`（或其他客户端）只改一个客户端；`stata-apps setup --rollback` 撤销。

> 接入后，AI 客户端可以通过 `stata_run` 在你的会话里以你的权限执行任意 Stata 代码。详见 [SECURITY.md](SECURITY.md)。

**3. 开一个新对话，直接说**，例如：

> **请先保存工作或使用新会话。** `sysuse auto, clear` 会清空内存中的现有数据并载入示例数据。

- 「用 stata-apps 运行 `sysuse auto, clear`，做 price、mpg、weight 的描述统计表。」
- 「把 price 对 mpg 和 weight 回归，存为 m1；加上 foreign 再回归，存为 m2；把 m1 和 m2 做成回归表。」
- 「画 price 对 mpg 的散点图，加二次项拟合。」

另开新会话，导入[合成面板数据](tests/data/es_main.csv)，再试试 Event Study Lab。

- 「打开 Event Study Lab，因变量用 y，个体用 id，时间用 year，首次处理年份用 g，控制变量用 x，按 id 聚类。固定基准模型，再与去掉 x 的模型比较。」

提示：

- 安装或升级之后，请**完全退出客户端**再打开，并**开一个新对话**。已经开着的对话会沿用旧的工具列表。
- 如果装了不止一个 Stata 工具，请说「**用 stata-apps**」。
- Event Study Lab 需要社区包 `reghdfe` 和 `ftools`；`stata-apps doctor` 会检查并给出安装方法。

<details>
<summary>从源码安装、手动配置、环境变量</summary>

从源码安装（需要 [uv](https://docs.astral.sh/uv/)；不需要 Node.js，构建好的面板已经提交在仓库里）：

```bash
git clone https://github.com/runletx/stata-apps.git
cd stata-apps
uv sync
uv run stata-apps doctor
uv run stata-apps setup --apply
```

手动 MCP 配置。下面是 `stata-apps setup` 给 Claude Desktop（`claude_desktop_config.json`）写入的内容；如果文件里已有 `mcpServers`，把 `stata-apps` 这一条合并进去，路径换成你自己的：

```json
{
  "mcpServers": {
    "stata-apps": {
      "command": "C:\\path\\to\\stata-apps.exe",
      "args": ["serve"],
      "env": {
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
        "STATA_APPS_STATA_DIR": "C:\\Program Files\\Stata18",
        "STATA_APPS_EDITION": "mp"
      }
    }
  }
}
```

其他客户端格式不同：Claude Code 多一个 `"type": "stdio"`，OpenCode 用 `command` 数组和 `environment`，Codex 用 TOML（`~/.codex/config.toml`）：

```toml
[mcp_servers.stata-apps]
command = "C:\\path\\to\\stata-apps.exe"
args = ["serve"]

[mcp_servers.stata-apps.env]
PYTHONUNBUFFERED = "1"
PYTHONIOENCODING = "utf-8"
STATA_APPS_STATA_DIR = "C:\\Program Files\\Stata18"
STATA_APPS_EDITION = "mp"
```

运行 `stata-apps setup`（不加 `--apply` 只预览）会打印每个客户端要写入的准确内容。

环境变量：`STATA_APPS_STATA_DIR`（Stata 安装目录）、`STATA_APPS_EDITION`（`mp` / `se` / `be`）、`STATA_APPS_LOG_FILE`（可选日志文件）、`STATA_APPS_PROJECT_DIR`（导出文件的建议目录）、`STATA_APPS_AUTO_OPEN`（默认 `fallback`，可设 `now` 或 `off`）。

运行 `setup` 之前请用 `uv tool install` 安装，不要用 `uvx`：`setup` 写进配置的是可执行文件的绝对路径，而 `uvx` 的环境是临时的。

</details>

## 为什么做这个

如果只是跑 do-file，命令行批处理加上让 agent 读 log 就很好用，stata-apps 并不打算替代这一步。它管的是跑完之后的事：实证研究要反复加控制变量、换固定效应、改聚类方式，看样本有没有变，再和上一列比。

- **数字来自 Stata，不经模型转述。** 通过 `stata_table` 和 `stata_chart` 生成的表和图，数值直接取自 Stata 的结果；模型只能选变量和选项，不能自己填统计量。表格可以导出成能继续编辑的 Word 三线表、LaTeX 等格式。
- **改设定不用再聊一轮。** 在 Event Study Lab 里改控制变量或事件窗口，Stata 会在校验过的参数范围内重新估计；中介效应图换变量后，按固定的 `sem` 模板重估。
- **变化会明说。** 不同设定之间样本变了会提示；回归表和系数图会核对估计之后数据有没有改动，核对不了也会说清楚。
- **导出的 do-file 复跑核对过。** 测试会在新的 Stata 会话里重跑导出的 do-file，再和面板上的数对比（见 [验证说明](VALIDATION.md)）。
- **会话一直开着。** AI 客户端和聊天面板或配套浏览器工作台共用**同一个常驻 Stata 会话**，数据和存好的估计结果都在，不用每次重新加载。

**探索模型设定，而不是追逐显著性。** Event Study Lab 展示样本、控制变量和固定效应的变化，不按显著性给结果上色或排序。

## 图表一览

这些面板里的数字都由本机 Stata 18 计算。数据来自 Stata 自带的示例数据（`sysuse auto`、`nlsw88`、`cancer`）和仓库里的合成数据。点缩略图看原图；数据来源和用到的命令见 [docs/demo/gallery](docs/demo/gallery/README.md)。

<table>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/fit-quadratic.png"><img src="docs/demo/gallery/fit-quadratic.png" width="260" alt="二次拟合、逐点 95% 置信区间与转折点"></a><br><sub>二次拟合、逐点 95% 置信区间与转折点</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/coefplot.png"><img src="docs/demo/gallery/coefplot.png" width="260" alt="多模型系数图"></a><br><sub>多模型系数图</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/kaplan-meier.png"><img src="docs/demo/gallery/kaplan-meier.png" width="260" alt="Kaplan–Meier 生存曲线"></a><br><sub>Kaplan–Meier 生存曲线</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/heatmap-corr.png"><img src="docs/demo/gallery/heatmap-corr.png" width="260" alt="相关系数热力图"></a><br><sub>相关系数热力图</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/scatter-matrix.png"><img src="docs/demo/gallery/scatter-matrix.png" width="260" alt="散点矩阵"></a><br><sub>散点矩阵</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/box.png"><img src="docs/demo/gallery/box.png" width="260" alt="分组箱线图"></a><br><sub>分组箱线图</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/mediation.png"><img src="docs/demo/gallery/mediation.png" width="260" alt="中介效应图"></a><br><sub>中介效应图</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/sem-path.png"><img src="docs/demo/gallery/sem-path.png" width="260" alt="SEM 路径图"></a><br><sub>SEM 路径图</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/network.png"><img src="docs/demo/gallery/network.png" width="260" alt="社会网络图"></a><br><sub>社会网络图</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/event-study.png"><img src="docs/demo/gallery/event-study.png" width="260" alt="Event Study Lab"></a><br><sub>Event Study Lab</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/regression-table.png"><img src="docs/demo/gallery/regression-table.png" width="260" alt="论文三线回归表"></a><br><sub>论文三线回归表</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/graph-viewer.png"><img src="docs/demo/gallery/graph-viewer.png" width="260" alt="Graph Viewer（Stata 原生图）"></a><br><sub>Graph Viewer（Stata 原生图）</sub></td>
  </tr>
</table>

**完整导览（67 秒）：** 看 Event Study Lab、Chart Kit、Table Kit 和 Graph Viewer 连着真实 Stata 的操作。

https://github.com/user-attachments/assets/575317ee-6ae3-47ad-af2e-859004a582f2

## 功能

- **Stata Core**：在持久会话里运行命令和 do-file，查看数据和存好的结果，导出和查看 Stata 原生图。出错时返回 `r()` 代码、出错的行和提示。
- **Table Kit**：描述统计、相关矩阵（Pearson / Spearman，逐对 / 统一样本）、用存好的估计结果做回归表。用 `e(sample)` 逐行比较样本，「N 相同但观测不同」会提示。可在交互浏览和论文三线表之间切换；导出 Word、Excel、LaTeX、Markdown、CSV 或 do-file。
- **Chart Kit**：折线、散点、柱状、直方图、核密度、点与区间、系数图，箱线、区间带、面积、针状、阶梯和 Kaplan–Meier，热力图、饼图、分面和散点矩阵，以及中介效应、SEM 路径图和社会网络图。拟合曲线（二次项和转折点、样条、`lpoly`、`lowess`）由 Stata 计算，面板自己不做平滑或分箱。
- **Scientific Apps · Event Study Lab**：`reghdfe` 双向固定效应事件研究：控制变量、固定效应、聚类、事件窗口、基期、端点合并或截断、固定或动态样本、前期联合检验、固定基准模型、模型设定历史。
- **Graph Viewer** 仅用于查看和导出 Stata 原生图。
- **导出**支持为已覆盖的分析生成 do-file，论文图可导出为 SVG、300 dpi PNG 和 PDF。
- **Mock 演示**：`stata-apps demo` 用真实 Stata 录制的结果打开工作台，始终显示「Mock」标记，不需要 Stata。

Chart Kit 和 Table Kit 使用固定的 Stata 模板计算，保留用户数据和已存估计；拟合曲线也由 Stata 临时估计，完成后恢复原状态。实时计算由 Stata 完成，Mock 模式使用录制结果。

<details>
<summary>架构</summary>

```mermaid
flowchart TD
    A["AI 客户端"] --> B["MCP / MCP Apps"]
    B -->|浏览器模式| W["配套浏览器工作台"]
    B --> P["面板工具"]
    W --> P
    P --> C["Scientific Apps"]
    P --> D["Chart Kit"]
    P --> E["Table Kit"]
    P --> F["Graph Viewer"]
    B -->|stata_run| G["Stata Core · 服务主进程 + worker 子进程"]
    C --> G
    D --> G
    E --> G
    F --> G
    G --> H["PyStata"] --> I["本机授权 Stata"]
```

</details>

<details>
<summary>模型可见的工具</summary>

| 工具 | 作用 |
|---|---|
| `stata_run` | 在持久的 Stata 会话里运行命令、多行代码或 do-file |
| `stata_output` | 取回被截断输出的全文 |
| `stata_inspect` | 数据结构、变量信息、`e()` / `r()` 结果 |
| `stata_graph` | 列出内存里的图；导出 PNG / SVG / PDF |
| `stata_graph_view` | 在面板里查看 Stata 原生图 |
| `stata_session` | 会话状态；重置（重启 Stata worker 并明确告知） |
| `stata_table` | 描述统计、相关矩阵和回归表 |
| `stata_chart` | 交互图和论文图 |
| `stata_open_panel` | 打开或续签某个结果的浏览器链接 |
| `stata_event_study` | 用内存里的数据打开 Event Study Lab |
| `stata_event_study_status` | 面板里当前选中的模型设定和结果 |
| `stata_event_study_export` | 为面板结果生成独立的 do-file（确认后才写文件） |

面板专用的工具（`kit_*`、`es_*`、`gv_*`）对模型隐藏。

</details>

<details>
<summary>计量展示原则</summary>

- 被省略的期数从不画成 0；基期标注为标准化基期。
- 识别不足的事件研究模型不出图，只给原因和修正方法。
- 前期检验分三种状态：不拒绝（「不代表平行趋势成立」）、拒绝、无法检验。从不说「通过」。
- 颜色不代表结论：没有显著 / 不显著的红绿色。
- 交错处理时提示异质性处理效应下 TWFE 的偏误。

</details>

## 支持的环境

**运行要求**　已授权且带 PyStata 的 Stata，Python 3.11 或 3.12。

**实测环境**　Windows 11 + Stata 18 MP，Python 3.11（完整测试）和 3.12（wheel 安装冒烟测试）。预计 Stata 17 及以上版本可用，除 18 外尚未实测。无需 Stata 的演示（`stata-apps demo`）另在 Ubuntu 24.04、Python 3.11 和 3.12 上手动验证过。

Claude Desktop、**Codex（桌面应用）** 和 Antigravity 已实测可内嵌面板。其他 MCP 客户端（如 OpenCode 和命令行客户端）默认自动打开配套浏览器工作台。两种模式共用同一个 Stata 会话。`setup` 支持写入客户端配置，并不表示已在该客户端验证所有交互。

## 怎么验证

验证覆盖：39 张图表的 10,956 个数值与独立计算逐一比较；回归结果提取检查了 15 个估计命令的 17 种配置；39 个导出的 do-file 或场景在全新的 Stata 会话中重新运行（其中图表 do-file 共运行 7,543 条断言）。数值结果通过 Stata 原生输出或独立参考计算进行验证，按测试案例设置数值容差，最严格的容差为 1e-12。具体范围及限制见 [VALIDATION.md](VALIDATION.md)。

导出的 do-file 可从原始数据或保存的快照复现已支持的分析。Table Kit 和 Chart Kit 的导出文件包含针对已覆盖结果的数值断言：Table Kit 每次导出最多核对 400 个数值（回归核对系数和标准误，另核对各模型 N）；Chart Kit 每层最多等距抽查 150 个点。Event Study 的导出文件会检查事件时间变量的构建，估计结果由测试套件在全新的 Stata 会话中独立核对。

维护者在本机使用授权 Stata 做数值验证。公开 CI 只覆盖 Mock、协议和前端测试。

## 演示与截图

点击封面查看动图。

| Chart Kit | Table Kit |
|---|---|
| [![Chart Kit](docs/demo/chart-kit.png)](docs/demo/chart-kit.gif) | [![Table Kit](docs/demo/table-kit.png)](docs/demo/table-kit.gif) |
| 散点加二次拟合，切换到线性和 lowess，再切到论文图 | 三个回归模型：括号改为 t 值，再切到论文三线表 |

| 内嵌在 MCP Apps 宿主里 |
|---|
| [![MCP Apps 参考宿主里内嵌的 Event Study Lab](docs/demo/main-reference-host.png)](docs/demo/main-reference-host.gif) |
| 内嵌在 MCP Apps 官方参考宿主（[`basic-host`](https://github.com/modelcontextprotocol/ext-apps/tree/main/examples/basic-host)）里的 Event Study Lab。工具由宿主自带的表单直接调用，宿主里没有 AI 模型。 |

中介效应换变量重估和 Word 导出见 [67 秒完整导览](https://github.com/user-attachments/assets/575317ee-6ae3-47ad-af2e-859004a582f2)。

| 聊天卡片，浅色 | 聊天卡片，深色 |
|---|---|
| <img src="assets/readme-chat-light.png" alt="聊天卡片，浅色主题"> | <img src="assets/readme-chat-dark.png" alt="聊天卡片，深色主题"> |

| 浏览器工作台 | 论文图（导出的 PNG） |
|---|---|
| <img src="assets/readme-workbench.png" alt="浏览器工作台"> | <img src="assets/readme-figure.png" alt="论文图"> |

## 安全

- 仅在可信的 AI 客户端中启用，仔细检查可能修改数据或文件的命令。
- Stata 在本机计算。返回给 AI 客户端的结果受该客户端服务商的数据处理和隐私政策约束。
- **`stata_run` 是受信任的本地代码执行**，和你自己在 Stata 里输入命令一样，没有沙箱。
- **面板接口是结构化的**：只接受参数，变量名要在数据里核对，没有能运行任意 Stata 代码的入口。
- **浏览器模式**只绑定 `127.0.0.1`，检查 `Host` 和 `Origin`，需要一次性链接加 CSRF 头和会话 Cookie。
- 导出要你确认后才写文件，默认不覆盖已有文件。

请通过 GitHub 私密漏洞报告提交安全问题，详见 [SECURITY.md](SECURITY.md)。

## 限制

- Event Study Lab 只做吸收型处理下的 `reghdfe` TWFE；异质性稳健的 DID 估计量在计划中。
- 每个服务器实例一个 Stata 会话。Worker 重启时会话会重置，并明确告知。
- do-file 无法复现此前未记录的数据清理，也不保证还原所有星号、脚注和排版细节。
- 更多见 [VALIDATION.md](VALIDATION.md#known-limitations)。

## 路线图

| 版本 | 计划 |
|---|---|
| v0.1.x | 根据实际使用修稳定性；更多测试环境 |
| v0.2 | 现代 DID（`did_imputation`、`csdid`、`eventstudyinteract`），和 TWFE 并排比较 |
| v0.3 | 规格曲线（specification curve） |

## 相关项目

社区里已有好几个 Stata MCP 服务器，大多侧重从 AI 客户端运行 Stata 代码。stata-apps 是独立实现，侧重在对话里做可交互、可复现的计量分析。可以和它们一起安装：`setup` 只改自己的 `stata-apps` 条目。

## 参与贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 引用

如果在研究中用到 stata-apps，请按 [CITATION.cff](CITATION.cff) 里的信息引用。

## 许可证

[MIT](LICENSE)。Stata 和 PyStata 是 StataCorp LLC 的产品，不在本许可证范围内。
