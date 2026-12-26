---
name: maintain-knowledge-base
description: "Query, record, continue, audit, and safely maintain durable local knowledge bases stored as Markdown + CSV. Use when the user asks what is recorded (inventory, status, decisions, past work), asks to remember or update a fact, decision, method, or lesson, continues an existing project and needs prior context, or asks to audit, migrate, back up, or restore a knowledge base. 负责知识库查询、补记、项目续接、审计迁移与领域 README 中的实体正文。目录导航交给 research-readme-index。"
---

# 维护长期知识库

先按下方路径优先级确定知识库，再区分纯查询、记录维护和结构操作。只查询时不写库、不改配置、不运行审计。

## 路径优先级

1. 优先使用本次请求明确指定的路径或命名库（`resolve --name <name> --json`）。
2. 否则按适用的项目、工作区或全局指令和 README 中已声明的位置定位。已有明确声明时直接使用，无需查本机默认配置。
3. 都未指定时才运行 `python <skill-dir>/scripts/configure_kb.py resolve --json` 查询本机默认库。
4. 指定位置失效、声明有歧义或没有可用配置时，说明问题并请用户确认位置。不要自动换库、扫盘猜测或在旧位置重建空库。

按实际存储位置判断，别名和符号链接沿用目标规则。Synology Drive 的本地资料可以按需搜索文件名与正文。SeaDrive 禁止搜索、递归审计、索引或整库复制，只按已知路径访问必要的单个文件。上级目录搜索也要排除该挂载及别名。范围受限时明确说明未查部分。

仅在用户明确要求时设默认库或生成代理指令文件。注册、初始化与失效处理见 [references/paths.md](references/paths.md)。

## 定位与边界

| 场景 | 归属 |
|---|---|
| 一条事实/经验是否入库、放哪个权威文件、怎么命名、以后怎么检索 | 本技能 |
| 目录 README 的入口、链接、层级导航 | `research-readme-index` |
| 会话收尾：多层文档/记忆是否过期、矛盾、重复 | `neat-freak` |
| 文件夹混乱、搬家、归档批次、项目结构重组 | `research-folder-organizer` |
| 实时待办、排期、提醒 | 看板/日历/任务系统；本技能只存长期承诺与决定 |

同一事实只维护一处；其他位置只放链接、ID 或可重建投影：

| 内容 | 唯一权威位置 |
|---|---|
| 身份、类型、生命周期状态（对象/项目） | `catalog/entities.csv`；项目专用字段在 `catalog/projects.csv`；`PROJECT.md` 的 status 必须与 CSV 一致 |
| 知识条目状态与日期（KN/MT/PTC） | 条目 YAML front matter；`entities.csv` 行是索引投影 |
| 关系 | `catalog/relations.csv` |
| 类型专用事实（型号、序列号、许可、地址、连接信息） | 对应领域条目 `domains/**/README.md` |
| 解释、方法、经验、限制 | 条目正文（`knowledge/`、领域条目、`PROJECT.md`） |
| 外部证据 | `sources/` 或 SRC 条目 |
| 日期 | `created_at` 创建、`updated_at` 记录修改、`verified_at` 实际重新核实；不得混用 |
| 导航 | 导航页只放入口和简述，交给 `research-readme-index`。按 `canonical_path` 定位的领域 README 可保存实体正文与元数据。同页兼有两种用途时只修改相关部分。 |
| 规则 | 遵循已有的库内布局和权威字段约定。`AGENTS.md` 可选，只有用户明确要求才新建或修改。 |
| 凭据 | 安全存储位置；库内只写「见某条目/脚本」 |

## 三种操作模式

先判断模式，只做该模式需要的动作。

| 模式 | 典型话 | 动作 | 写入与审计 |
|---|---|---|---|
| 查询 | 「我有哪些探头」「上次结论是什么」 | 按检索协议只读查找并回答 | 零写入、零审计 |
| 日常维护 | 「记一下」「这个值更新为…」「新增一台…」 | 按变化落点更新唯一权威位置，见下表 | 仅补正文时局部核对。新增对象、改 ID、目录表或关系均须审计。 |
| 结构操作 | 「搬到…」「合并重复」「改 schema/词表」「恢复备份」 | 预演 → 备份 → 执行 → 审计 → 复核入口 | 至少一次 `audit_kb.py`；恢复后必须审计 |

日常维护的落点判断（只改需要改的地方）：

| 变化 | 更新位置 |
|---|---|
| 已有事实的补充、修正、经验细节 | 该权威条目正文 + `updated_at`（实际重新核实才改 `verified_at`） |
| 对象/项目状态、项目负责人 | 状态写 `catalog/entities.csv`，项目负责人写 `catalog/projects.csv`。同步受影响的展示字段。 |
| 新对象（设备、软件、数据集、来源等） | 新条目 + `entities.csv` 行 + 未用 ID；按需写 `aliases` |
| 真实跨对象关系且未来会被查询 | `catalog/relations.csv` 一行；不为填满结构补关系 |
| 需长期引用的外部证据 | `sources/` 文件或 SRC 条目；用户口述/本次命令输出写成行内证据即可 |

写入前先检索，确认目标、证据和影响范围。不编造缺失事实，不静默覆盖冲突。优先归档，不复用 ID。仅要求草稿、预演或审查时不落库。

## 检索协议

1. 先查 `catalog/entities.csv` 中的 ID、名称、状态和 `canonical_path`，再查条目 front matter 的 `aliases`/`title`、正文中的型号和序列号等关键词，最后查 `catalog/relations.csv` 关系链。
2. 候选排序：ID 精确 > 名称/别名精确 > 名称/别名宽松（大小写、全半角、空格/连字符、中英）> 正文关键词 > 关系链。同分优先权威条目、已验证、更新时间新。
3. 正式名称见 `entities.csv` 的 `name`，别名只写在条目 front matter（见 `references/schema.md`）。IP、主机名、账号地址属于带 `verified_at` 的连接信息，不作为永久身份别名。
4. 零命中时说明检索词和已查范围，有相近候选再列出。多命中时用 ID、型号或项目等区分，仍有歧义再问用户。不猜测或静默合并。
5. 回答格式：结论 → 为什么匹配（命中 ID/别名/关键词）→ 权威文件链接 → 何时需核实（`verified_at` 陈旧、历史记录≠当前状态、与用户新说法冲突）。

## 审计时机

- 纯查询不审计。只更新既有条目正文和相应日期时，局部核对修改内容、来源、日期与直接引用。
- 新增对象、增删或修改 ID、关系、任何 `catalog/*.csv` 行（包括状态或日期）后，运行 `python <skill-dir>/scripts/audit_kb.py <kb-root>`。同一批改动可合并审计一次。
- 建库、移动/合并/改名条目、修改 schema/词表/模板/CSV 列、恢复备份后运行同一审计，迁移前后各一次。脚本会递归搜索，受限位置须先解决审计范围问题，不能把未审计说成已通过。
- 结构操作顺序：预演（列出将改的文件与 ID）→ 备份 → 执行 → 审计 → 复核入口；出问题按 [references/backup-restore.md](references/backup-restore.md) 恢复。
- 用户要求知识库体检时，结合脚本结果人工判断语义重复、结论过期或分类不当。仅审查时报告发现，不自动修复。普通交接按实际变更决定是否审计。

## 不做

- 不建向量库/嵌入索引：当前规模用 CSV + grep 足够；派生索引会漂移且恢复成本高。
- 不用数字置信度：用状态词（validated/candidate/unverified/conflicted）+ 日期 + 来源表达不确定性。
- 不为一次补充强制新建实体、关系或来源文件。
- 不在导航页、代理指令或多个条目之间重复维护状态、日期和数量。
- 不在 SKILL.md 写机器路径与个人偏好。

## 参考文件（按需加载，不要一次全读）

| 任务 | 读取 |
|---|---|
| 路径、配置、多库、失效处理 | [references/paths.md](references/paths.md) |
| 建库、目录与字段设计 | [references/architecture.md](references/architecture.md)、[references/schema.md](references/schema.md) |
| 登记、更新、晋升、冲突、审计清单 | [references/maintenance.md](references/maintenance.md)、[references/schema.md](references/schema.md) |
| 科研与事务项目流程 | [references/research-and-operations.md](references/research-and-operations.md) |
| 备份、恢复、迁移 | [references/backup-restore.md](references/backup-restore.md) |
| 设计依据与方法比较 | [references/research.md](references/research.md) |
