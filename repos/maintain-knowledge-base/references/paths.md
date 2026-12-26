# 知识库定位、配置与初始化

## 解析顺序

1. 使用本次请求明确给出的路径。用户指定已登记的库名时，用 `python <skill-dir>/scripts/configure_kb.py resolve --name <name> --json`。
2. 未指定时查适用的项目、工作区及全局指令和 README 中已有的知识库声明。按声明上下文解释相对路径。若已有明确位置，直接核实该目录及其入口，跳过默认配置查询。
3. 没有指定或声明时才执行 `python <skill-dir>/scripts/configure_kb.py resolve --json`。脚本只查本机配置，不解析指令或 README。返回 0 且 `available=true` 只表示目录存在，使用前仍应核对库的身份。
4. 指定位置或声明失效、同级声明冲突、脚本返回 3（未配置或未知名称）或 4（目录不可用）时，说明情况并请用户确认目标。不要改用其他库、扫描磁盘猜测、自动初始化或修改配置。

## 搜索与写入边界

- 按实际位置核对挂载、别名及符号链接。Synology Drive 的本地副本可直接列目录、搜索文件名或正文并进行只读审计。Git 操作、缓存和批量改写放在同步目录外，写回前核实是否有其他设备改动。
- SeaDrive 仅按已知路径读取必要的单个文件或写回指定成果，禁止搜索、遍历、索引、整库复制、批量初始化与递归审计。搜索上级目录时排除挂载点及所有别名。需要检索未知位置时优先查已有本地索引、记录或副本。
- `audit_kb.py` 会拒绝扫描 SeaDrive 及其上级目录。Linux 下还会从挂载表识别 SeaDrive 的其他挂载点和绑定挂载。递归发现时跳过符号链接文件，库内其他入口仍须按实际存储核对。无法安全审计时说明受限范围，在可审计的本地副本上完成相关维护。

## 多知识库与默认值

只为本次任务选择路径或名称时无需登记。用户要求登记时可用第一条命令，首次登记也不会自动设默认库。后两条是设置默认库的两种方式，仅在用户明确要求时选用其中一条。

```text
python <skill-dir>/scripts/configure_kb.py set <name> "<path>"
python <skill-dir>/scripts/configure_kb.py set <name> "<path>" --default
python <skill-dir>/scripts/configure_kb.py default <name>
```

- 更改现有默认库名所指的目录也需 `--default`。注册其他名字不影响原默认值。
- `show --json` 查看全部配置。
- 写入前若多个候选会导致不同写入位置，先问用户。
- 配置保存库名、路径、登记及更新时间和默认选择，不保存知识内容或凭据。
- 配置位置：`$CODEX_HOME/maintain-knowledge-base/config.json`，可用 `MAINTAIN_KB_CONFIG` 覆盖；未设置 `CODEX_HOME` 时默认 `~/.codex`。

## 新建知识库

用户明确要求建库且位置已确定时，先用 `--dry-run` 预览。只要求预演时到此为止。

```text
python <skill-dir>/scripts/init_kb.py "<knowledge-base-root>" --name "知识库名称" --dry-run
python <skill-dir>/scripts/init_kb.py "<knowledge-base-root>" --name "知识库名称"
```

脚本只创建缺失目录和文件，不覆盖现有内容，不改配置。默认不创建 `AGENTS.md`。仅在用户明确要求生成该文件时，为预演和执行命令都追加 `--with-agents`。已有指令文件会跳过，缺少该文件不影响审计通过。

建库后运行 `python <skill-dir>/scripts/audit_kb.py "<knowledge-base-root>"` 核对基线。按需登记真实对象、扩展词表并复核受影响的条目，按[维护流程](maintenance.md)审计实际变更。

## 路径不可写或不可读

先只读检查目录内容与写入边界，再决定是否登记。路径含空格或中文时保留原样并加引号，不改名迁移；迁移按 `backup-restore.md` 的流程处理。
