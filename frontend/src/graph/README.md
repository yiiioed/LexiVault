# 主题图谱 · 显示与样式代码索引

图谱的**前端显示与样式代码已经物理独立**，复制下面 4 个文件 + 2 处挂载点即可把整个图谱页搬到别的项目。

## 一、前端（显示 + 样式）

| 文件 | 行数 | 大小 | 职责 |
| --- | --- | --- | --- |
| `src/graph/graph.js` | 113 | 45 KB | **渲染与交互主文件**。SVG 绘图、布局、缩放拖拽、详情面板、弹窗、悬停聚焦 |
| `src/graph/api.js` | 15 | 3.5 KB | 数据访问层：`/api/graph/*` 请求封装、`state/links/data` 缓存、会话令牌注入 |
| `src/graph/app.js` | 13 | 257 B | 入口：拉取 state → 调用 `startGraph()`；失败时 `console.error` |
| `public/graph.css` | 54 | 21 KB | **全部样式**，238 条规则（221 条作用域化到 `.lv-graph`，1 条深色主题，16 条覆盖/兜底） |

### graph.js 关键符号（按职责）

| 符号 | 作用 |
| --- | --- |
| `renderGraph()` | 画 SVG：先算可见集合，再重建 `#edges` / `#nodes` 两组 DOM |
| `ensureAllLayout()` | **簇式布局**：论文枢纽按共享主题贪心排序 → 错行网格自适应 → 相邻交换局部搜索降交叉 |
| `edgePath()` / `edgeOffsets` | 三次贝塞尔弧线；每个枢纽的连线按角度分配扇形槽位 |
| `scope()` | 视图状态机：中心/展开集 → 可见节点与活动连线 → 触发全套重绘 |
| `updateTransform()` / `zoom()` / `fit()` / `svgPoint()` | 缩放平移、拖拽坐标换算 |
| `focusEdges()` / `edgeIndex` | 悬停聚焦：高亮关联连线、其余淡出（四路复位兜底） |
| `renderList()` / `renderDetail()` / `renderStatus()` | 左侧列表、右侧详情、顶部统计与状态牌 |
| `choose()` / `focus()` / `chooseEdge()` | 选中、聚焦、选边（单击聚焦即由此实现） |
| `openReader()` / `openVocabulary()` | 原文阅读弹窗、词表弹窗 |

### graph.css 约定

- 所有选择器都带 `.lv-graph` 前缀（作用域化，防止污染主站）；深色主题用 `html[data-theme=dark] .lv-graph`；
- 颜色统一走 CSS 变量（`--system/--personal/--paper/--ink/--canvas/--edge` 等 18 个），**关键颜色都带兜底值**，变量失效也不会隐形；
- 节点尺寸：主题圆 r=11–24.6，论文矩形 28×20，标签 10px/9px。

## 二、挂载点（两处，缺一不可）

| 位置 | 内容 |
| --- | --- |
| `scripts/pages.mjs` 第 29–36 行 | `const graph = \`<main class="lv-graph-page" id="page-content">…\`` 图谱页 DOM 骨架（探索栏 / 画布 / 详情栏 / HUD） |
| `scripts/pages.mjs` 第 36 行 | `base("graph", "主题图谱", graph, "graph")` + `.replace('sidebar.css', 'graph.css + sidebar.css')` |
| `scripts/build.mjs` 第 33 行 | entryPoints 增加 `graph: "src/graph/app.js"` → 产出 `dist/generated/graph.js` |

## 三、后端（只与"显示"相关的部分）

| 文件 | 行数 | 与显示的关系 |
| --- | --- | --- |
| `backend/app/graph/workspace_graph.py` | 326 | 构建节点数据：论文元数据、`abstract` 摘录、**初始 x/y 坐标**（205–206、264–265 行）、每篇 top-N 主题与评分 |
| `backend/app/graph/store.py` | 131 | 读取/落库：papers / abstracts / workspace_keywords / paper_keywords / keyword_evidence，供前端渲染 |
| `backend/app/api/v1/graph.py` | — | 提供 `/api/graph/state`（前端唯一必需的数据接口）、`/api/graph/actions/*`、`/api/graph/vocabulary/*` |

## 四、单独复用到别的项目

1. 复制 `src/graph/{graph.js,api.js,app.js}` 与 `public/graph.css`；
2. 在构建脚本加 entry（`graph: "src/graph/app.js"`），并在页面里引入 `graph.css`；
3. 页面 DOM 用 `public/graph.css` 里的 `.lv-graph` 结构（画布需 `#lv-svg > #viewport > #edges/#nodes`，以及 `#items/#detail/#stats/#graphTitle/#zoomStatus/#lv-graph-hud` 等 id）；
4. 后端至少实现 `GET /api/graph/state`，返回 `{data:[{id,name,type,x,y,valid,origin,...}], links:[{id,paper,keyword,evidence:[...]}], scenario, revision, workspace}`。

> 注：`graph.js` 与 `api.js` 是同一套 IIFE 风格但用 ESM 导出（`export function startGraph()`），由 esbuild 打包；
> 图谱数据全部来自 `/api/graph/state`，前端不含任何硬编码词条或论文。
