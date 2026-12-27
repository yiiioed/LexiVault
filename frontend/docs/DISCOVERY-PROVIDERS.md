# 文献发现：当前已接入的数据源

## 使用方法与能力

启动 Python 后端，登录后进入文献发现，打开原有「来源与凭据」，勾选来源并点「应用来源」。本轮只增加来源能力，未修改 CSS、页面布局、字体或配色，也未增加前端或 Python 依赖。

| 来源 | 认证 | 检索与入库 |
| --- | --- | --- |
| arXiv（原有） | 无需 Key | 预印本检索、版本识别与 PDF 获取 |
| OpenAlex（原有） | 当前适配器需要个人 Key | 题录检索；公开 PDF 与账户可用的缓存全文 |
| Crossref（新增） | 无需 Key | 跨学科题录、DOI 精确查询；仅保存题录，不自动下载出版商全文 |
| Europe PMC（新增） | 无需 Key | 生物医学和生命科学题录、摘要与相关预印本；关键词、DOI、PMID、PMCID；尝试获取明确开放的 PDF |

Semantic Scholar 与 PubMed / PMC 直接接口的既有配置项仍处于未接入状态，在真实模式下不可勾选。Europe PMC 会包含 PubMed 等上游题录，但不代表直接接入了 NCBI 全部接口。

Crossref 当前只使用公共接口；配置面板的邮箱与 Plus Token 输入在真实模式中隐藏并禁用，不暗示已接入付费认证。Europe PMC 无需填写任何凭据。来源选择按当前账号保存在浏览器，移除 OpenAlex Key 或刷新发现 Key 未配置时保留其他已选的免费来源。

各来源返回后沿用既有 DOI / 标题作者年份合并去重逻辑；有 PDF 证据的来源优先作为队列的获取来源。开放全文、存在 PDF 与实际下载成功分别处理。Crossref 不根据 DOI、TDM 链接或单一许可证字段宣称 PDF 可用。Europe PMC 只有 `availabilityCode=OA`、`documentStyle=pdf` 且为合法 HTTPS 链接时才尝试下载。

获取时后端重新读取来源记录，不接受浏览器指定任意下载地址。PDF 走现有下载地址检查、大小限制、内容校验和工作空间入库流程；失败后保存题录和来源，允许重试。标题和摘要中的标记先转为纯文本，页面仍使用原有转义。新来源的编号在生成文件名时清除 Windows 不支持的字符。无需升级数据库。

## GitHub 调研与官方依据

- [CrossRef/rest-api-doc](https://github.com/CrossRef/rest-api-doc)：Crossref 官方公开接口文档仓库；实现使用 `/works` 关键词查询、日期过滤、排序、偏移分页与 `/works/{doi}` 单条查询。
- [Crossref 元数据使用说明](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-metadata-license-information/)：题录可用性与摘要等内容的许可不同，查询接口不等于全文授权。
- [ropensci/europepmc](https://github.com/ropensci/europepmc)：Europe PMC 的开源 R 客户端，证明该公开文献源有持续维护的开源生态；本项目不引入 R，也未复制该项目实现。
- [Europe PMC REST 服务](https://europepmc.org/RestfulWebService)：实际调用 EMBL-EBI 的 `/europepmc/webservices/rest/search`，读取 `core` 题录、摘要与全文链接。

这里区分公开 API、开源客户端和论文版权：接入的是公开文献服务，不声称服务收录的每篇论文均采用开源或开放许可。没有引入爬虫或第三方下载代理。

## 实现与检查

- `backend/app/integrations/public_literature.py`：两个无 Key 适配器，共用有界 JSON 请求、短缓存、请求串行化和限流退避。Europe PMC 正常继续加载使用原生游标；随机偏移用最多 1,000 条的有界前缀请求，避免错误使用不生效的 `page` 参数。年份以首次发表日期为准，兼容期刊卷期年份不同的情况。
- `backend/app/api/v1/discovery.py`、`services/discovery_service.py`、`schemas/discovery.py`：接入原有受登录与工作空间访问检查保护的检索和入库接口。
- `frontend/src/discover/catalog.js`、`live.js`：原有来源弹窗中启用 Crossref、加入 Europe PMC；结果、队列和来源偏好继续使用现有交互。
- `backend/tests/test_public_literature.py`：离线题录解析、精确 DOI、日期、排序、游标、异常数据、无 Key 检索、登录与路径检查、入库、重复获取、缓存与 429。
- `frontend/qa/discovery-app.test.mjs`：在既有来源弹窗选中两个无 Key 来源，验证恢复偏好、合并去重、来源链接与 PDF 队列。

测试使用临时工作空间与合成 PDF，不向用户工作空间写入测试内容。实时联测只读取公开题录，PDF 联测使用系统临时目录。

### 本轮实际验证结果

- 后端文献发现专项：`python -m pytest backend/tests/test_public_literature.py backend/tests/test_discovery.py -q`，14 项通过。
- 前端文献发现专项：`node --test qa/discovery-app.test.mjs qa/discovery-model.test.mjs`，34 项通过；`npm run build` 成功。
- 静态检查中 `discover.html` 的 132 个 ID、标签、ARIA 引用与 11 个资源通过；整站检查随后在其他页面的 `search` 输入缺少标签处失败。
- 真实公开 API 联测：Crossref 关键词与 DOI 单篇查询成功；Europe PMC 关键词、年份排序、连续游标分页和单篇查询成功。
- 本轮 Europe PMC 开放 PDF 示例请求返回 403；在临时工作空间确认返回 `metadata_only`、未创建假 PDF。实际成功 PDF 入库与同一题录重试补全由离线合成 PDF 测试覆盖，不能把它描述成本轮真实远端 PDF 下载成功。
- 全量前端测试存在研究计划页等非本轮模块的失败，未为本次来源接入修改这些模块。全量后端测试在旧目录选择测试仍模拟 `subprocess.run`、而当前选择器已走 Windows COM 的情况下等待原生目录窗口，已停止本轮启动的测试进程；不声明全量后端通过。
- 本轮修改文件的差异空白检查通过；仓库已有 `frontend/scripts/pages.mjs` 的空白提示未在本轮处理。保留任务开始前的现有改动。
