# pfscene-manager

pfSense 防火墙管理 Agent Skill（**基线：pfSense CE 2.7.2-RELEASE 中文界面实测**），核心是**端口转发（Firewall → NAT → Port Forward）的配置管理**：列表、新增、改、删、启停、应用，以及声明式同步（导出 → 对比 → 收敛）。

配套一个**仅用 Python 标准库**的 CLI：`skills/pfscene-manager/scripts/pfscene.py`，零安装、零依赖，Agent 直接 `python3` 调用。

[![skills.sh](https://skills.sh/b/iding2959/pfscene-manager)](https://www.skills.sh/iding2959/pfscene-manager)

## 为什么需要它

pfSense 没有官方 REST API。第三方 `pfSense-pkg-RESTAPI` 多数现场没装（`/api/v2/*` 直接 404），
所以默认通道只能是 WebGUI 表单；装了包则自动切到 JSON 接口（`--backend auto`）。

### 装了包（API 后端）

`GET /api/v2/firewall/nat/port_forwards` 直接吐结构化数据，还带 `created_by/updated_time` 这类审计字段。
安装、版本对应（**包版本必须和 pfSense 版本对齐**）、端点与字段映射见
[references/api.md](skills/pfscene-manager/references/api.md)。

### 没装包（GUI 表单后端，默认）

表单背后藏着一串反直觉的门槛：

- **`save=Save` 必填**：`POST firewall_nat_edit.php` 不带这个字段时 PHP 直接跳过保存分支，页面照常渲染、**没有任何报错**，实际什么都没写。照文档「照字段提交」的人几乎必然踩这一脚。
- **两段式生效**：保存只是写进 config.xml，规则要等列表页上那个「应用更改」横幅被提交（重载 filter）才真的生效。
- **删除/启停是 POST**：列表里的 `?act=del|toggle&id=N` 在前端带 `usepost`，被 jQuery 改写成 POST 并带 CSRF；用 GET 打过去只会拿到一张列表页。
- **CSRF 逐页取**：csrf-magic 的 token 带时间戳，跨页复用会失败。
- **端口是两件套**：`dstbeginport`（select，`其他` 的 value 是空串）+ `dstbeginport_cust`（文本框），只填一个就丢端口。
- **关联过滤规则**：新建时 `filter-rule-association` 决定要不要顺手生成放行规则；编辑时这个字段变成 `associated-rule-id`，不回填原值就会把关联冲掉。

本仓库把这些**实测结论**固化成 skill 文档 + 一个 CLI，并补上工程化能力：按名字解析目标主机、把规则当配置做 diff/同步。

## 安装

```bash
# 安装 skill（Claude Code / Cursor / Codex 等 Agent）
npx skills add iding2959/pfscene-manager

# 只装中文版
npx skills add iding2959/pfscene-manager --skill pfscene-manager

# 全局安装
npx skills add iding2959/pfscene-manager -g

# 装完 CLI 在 skill 目录里（中英两个 skill 会一起装）
~/.claude/skills/pfscene-manager/scripts/pfscene.py --help
```

## 本地开发 / DSH 软链安装

DSH（以及本机其它 agent）用**软链**指向仓库内的 skill 目录：改仓库即时生效，不用重装。
仓库里的 `skills/pfscene-manager/` 是唯一真源，`~/.agents/skills/` 下只是一个指针。

```bash
# 中文版（DSH 技能目录直接可见）
ln -sfn /home/iding/othrt/pfscene-manager/skills/pfscene-manager ~/.agents/skills/pfscene-manager

# 英文版（可选；装了会在技能列表里多一条 pfscene-manager-en）
ln -sfn /home/iding/othrt/pfscene-manager/skills/pfscene-manager-en ~/.agents/skills/pfscene-manager-en

# 验证
ls -l ~/.agents/skills/pfscene-manager
python3 ~/.agents/skills/pfscene-manager/scripts/pfscene.py --help
```

软链后改 `SKILL.md` / `references/` / 脚本，下一次会话直接生效，不需要重启 `dsh web`。
要卸载就 `rm ~/.agents/skills/pfscene-manager`（只删指针，不动仓库）。

## 配置

凭据只从参数/环境变量/配置文件读，**绝不写进代码**。优先级：命令行参数 > 环境变量 > 配置文件 > 默认值。

| 项 | 参数 | 环境变量 | 配置文件字段 |
|---|---|---|---|
| 地址 | `--url` | `PFSENSE_URL` | `url` |
| 用户名 | `--user` | `PFSENSE_USER` | `username` |
| 口令 | `--password` | `PFSENSE_PASS` | `password` |
| 超时 | `--timeout` | - | `timeout` |
| 校验证书 | `--verify` | - | `verify` |
| 后端 | `--backend auto\|api\|gui` | `PFSENSE_BACKEND` | `backend` |

```bash
export PFSENSE_URL=https://192.168.0.234:8442   # 端口随现场而定，常见 443 / 8442
export PFSENSE_USER=admin
export PFSENSE_PASS='***'                       # 别硬编码进脚本/仓库
```

或写 `~/.pfscene/config.json`（`chmod 600`）：

```json
{ "url": "https://192.168.0.234:8442", "username": "admin", "password": "***" }
```

> pfSense 出厂是**自签证书**，CLI 默认关闭 TLS 校验（`--verify` 可打开）。这不是偷懒：不关的话每个调用都要用户手工加参数。

## 命令全表

```
pfscene [--url U] [--user U] [--password P] [--config F] [--timeout S] [--verify] [--json] <命令>
```

| 命令 | 作用 |
|---|---|
| `health` | 连通性 + 版本 + 规则数 + 待应用状态 + WAN 地址 |
| `wan` | WAN 口 IP/网关/MAC（走 `status_interfaces.php` 的 `<dl>` 键值块） |
| `hosts [--search S]` | 内网主机索引：ARP + DHCP 租约 + 静态映射 + DNS 覆盖，按 IP 合并 |
| `aliases` | 防火墙别名（IP/端口/URL 三类，`?tab=all` 取全集） |
| `sep` | 端口转发列表里的人工分隔符（只读） |
| `pf list [--search S] [--state enabled\|disabled]` | 列出端口转发 |
| `pf get <id>` | 单条规则的完整字段（读编辑表单，权威值） |
| `pf add --port P --target T [...]` | 新增 |
| `pf set <id> [...]` | 修改（只改给了的参数，其余回填原值） |
| `pf del <id>... --yes` | 删除（连带删关联过滤规则） |
| `pf enable <id>...` / `pf disable <id>...` | 启停（幂等：已是目标状态就跳过） |
| `pf apply` | 应用待生效的 NAT 变更（重载 filter） |
| `pf export [--file F]` | 导出为声明式 JSON 清单 |
| `pf diff --file F` | 对比清单与现场（`--json` 出结构化差异） |
| `pf sync --file F [--prune --yes] [--apply]` | 按清单收敛现场 |
| `api <METHOD> <PATH> [--data JSON]` | 逃生口：直接调 REST API（路径自动补 `/api/v2`） |
| `raw --get PATH` / `raw --post PATH --data k=v` | 逃生口：直接读写任意 GUI 页面 |

### 端口转发参数（`add` / `set` 共用）

| 参数 | 说明 |
|---|---|
| `--port` | 外网端口；支持范围 `8000-8010` |
| `--port-end` | 范围终点（也可只给这个） |
| `--target` | 内网目标：IP，或主机名（走 `hosts` 索引反查），或 `IP:端口` |
| `--target-port` | 内网端口（缺省与外网端口相同） |
| `--proto` | `tcp`（默认）/ `udp` / `tcp/udp` / `any` |
| `--iface` | 外网接口，默认 `wan` |
| `--dst` | 目标地址：`wanip`（默认）/ `any` / 具体 IP / 别名 |
| `--src` | 允许的源地址，默认 `any` |
| `--desc` | 描述；**声明式同步的匹配键**，强烈建议填 |
| `--no-assoc` | 不生成关联放行规则（`filter-rule-association=none`） |
| `--pass-rule` | 关联规则设为 `pass`（多 WAN 少用） |
| `--nat-reflection` | `default`/`enable`/`purenat`/`disable` |
| `--disabled` | 建成后先停用 |
| `--apply` | 写完立刻应用（重载 filter） |
| `--dry-run` | 只打印将提交的表单字段 |

## 常见用法

```bash
# 看现场：55 条规则、5 个分隔符、WAN 地址
pfscene health && pfscene pf list

# 新增一条（先停用看效果，确认后再启用）
pfscene pf add --port 25565 --target 192.168.1.52 --desc "游戏服" --disabled
pfscene pf list --search 游戏服
pfscene pf enable <id> --apply

# 按名字找目标：ARP/租约/DNS 覆盖里能查到就不用记 IP
pfscene hosts --search argocd

# 改了宿主机端口 → 内网端口跟着改
pfscene pf set <id> --target-port 8081 --apply

# 删除（连带删关联过滤规则），再应用
pfscene pf del <id> --yes --apply
```

## 声明式同步

把端口转发当配置管：先导出现场做起点，改完再收敛。

```bash
pfscene pf export --file forwards.json      # 现场 → 清单（无描述的规则会跳过并提示）
pfscene pf diff  --file forwards.json       # 只看看差多少
pfscene pf sync  --file forwards.json       # 收敛（新增/更新），默认不重载 filter
```

```json
{
  "version": 1,
  "interface": "wan",
  "prune_descr_prefix": "psm:",
  "forwards": [
    {"name": "psm:argocd", "port": 20001, "target": "192.168.1.153", "target_port": 30880},
    {"name": "psm:mysql",  "port": 3306,  "target": "192.168.1.60", "proto": "tcp"}
  ]
}
```

- **匹配键是描述**（`name` ↔ 规则的 `descr`），不是端口——端口会漂移，名字是人给的语义标识。
- **删规则必须显式**：只有清单里声明了 `prune_descr_prefix`，且命令行同时给 `--prune --yes`，才会删「带该前缀但不在清单里」的规则。现场通常上百条手工规则，任何「全量对齐」语义都会误删业务。
- 清单里 `target` 可以写主机名，落地前统一解析成 IP。

## 安全边界

| 动作 | 保护 |
|---|---|
| 删除 | 必须 `--yes`；会连带删除关联的过滤规则 |
| 批量删（sync） | 必须 `prune_descr_prefix` + `--prune` + `--yes` 三重条件 |
| 生效 | 写操作默认**不**重载 filter，需 `--apply` 显式触发 |
| 改规则 | 先读编辑表单全量现值，只覆盖本工具管理的字段 |
| 凭据 | 只从参数/env/配置文件读，仓库里没有明文 |

## 目录结构

```
pfscene-manager/
├── skills.sh.json
├── skills/pfscene-manager/SKILL.md          # 中文入口（Agent 必读）
├── skills/pfscene-manager/references/       # api/端点映射/坑/剧本/curl
├── skills/pfscene-manager/scripts/pfscene.py
├── skills/pfscene-manager/scripts/pfscene_cli/   # backend/api/session/dom/nat/nat_api/hosts/spec/output
└── skills/pfscene-manager-en/SKILL.md       # 英文入口
```

## 已知限制

- **RESTAPI 包是第三方的**：版本必须与 pfSense 对齐，pfSense 升级后旧包可能直接失效（`/api/v2/*` 变 404），
  要换对应版本重装。装包属改防火墙动作，本工具只探测不安装；安装步骤见 `references/api.md`。
- **只覆盖端口转发**：1:1 NAT、出站 NAT、NPt、「应用更改」之外的 filter 规则管理（`firewall_rules.php`）都不在范围内；要动这些用 `raw` 自己打。
- **不改分隔符与排序**：分隔符只是阅读辅助，`sep` 只读；排序同理。
- **界面语言**：解析按表头中文/英文双关键字匹配；现场若用其他语言包，`hosts`/`wan` 的字段名可能对不上（端口转发本身靠 `id`/字段名，不受影响）。