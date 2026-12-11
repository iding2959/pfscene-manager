---
name: pfscene-manager
description: "pfSense 防火墙运维指南：管理端口转发（Firewall → NAT → Port Forward）——列出/新增/修改/删除/启停/应用，按主机名定位目标，导出与声明式同步；含 GUI 表单协议（save=Save、usepost、csrf-magic、端口两件套、关联过滤规则）与实测坑。当用户提到 pfSense、端口转发、NAT、映射外网端口到内网、防火墙放行、pfscene、DNAT 时加载。"
license: MIT
metadata:
  author: iding2959
  version: "0.1.0"
  language: zh
  tested: "pfSense CE 2.7.2-RELEASE（中文界面，自签证书，8442）"
---

# pfSense 管理（pfscene-manager）

给 Agent 用的 pfSense 操作面。核心能力是**端口转发**：查、增、改、删、启停、应用，外加把规则当配置做 diff / 同步。

**两条后端，自动选**：

| 后端 | 条件 | 说明 |
|---|---|---|
| `api` | 现场装了 `pfSense-pkg-RESTAPI` | JSON 接口，快且稳；`--backend auto`（默认）自动探到就用 |
| `gui` | 没装包（常见） | WebGUI 表单自动化；pfSense 官方无 API，装包是可选动作 |

`--backend gui` 可强制表单、`--backend api` 强制 API（不可用会明确报错）。装包流程/版本对应/端点映射见
[references/api.md](references/api.md)；表单协议见 [references/endpoints.md](references/endpoints.md)；坑见 [references/pitfalls.md](references/pitfalls.md)。

## 快速开始

```bash
# 三条最常用（CLI 就在本 skill 目录里，零依赖，python3 直接跑）
export PFSENSE_URL=https://192.168.0.234:8442 PFSENSE_USER=admin PFSENSE_PASS='***'

python3 scripts/pfscene.py health                 # 后端/版本/规则数/待应用/WAN 地址
python3 scripts/pfscene.py pf list                # 全部端口转发（ID/接口/协议/外网端口/目标/内网端口/状态）
python3 scripts/pfscene.py pf add --port 25565 --target 192.168.1.52 --desc "游戏服" --apply
```

`--target` 可以写主机名（走 ARP/DHCP 租约/静态映射/DNS 覆盖反查），也可以写 `IP:端口`：

```bash
python3 scripts/pfscene.py hosts --search argocd   # 先看内网谁是谁
python3 scripts/pfscene.py pf add --port 20001 --target 192.168.1.153:30880 --desc argocd
```

## 配置

优先级：命令行参数 > 环境变量 > 配置文件 > 默认值。凭据绝不硬编码。

| 项 | 参数 | 环境变量 | 配置文件字段 |
|---|---|---|---|
| 地址 | `--url` | `PFSENSE_URL` | `url` |
| 用户名 | `--user` | `PFSENSE_USER` | `username` |
| 口令 | `--password` | `PFSENSE_PASS` | `password` |
| 超时 | `--timeout` | - | `timeout` |
| 校验证书 | `--verify` | - | `verify` |
| 后端 | `--backend auto\|api\|gui` | `PFSENSE_BACKEND` | `backend` |

配置文件默认 `~/.pfscene/config.json`：

```json
{ "url": "https://192.168.0.234:8442", "username": "admin", "password": "***" }
```

**TLS**：pfSense 出厂自签，CLI 默认不校验；`--verify` 才校验。

**退出码**：0 成功 / 1 会话或页面错误 / 2 参数错误 / 130 Ctrl-C。

## 命令表

| 命令 | 说明 |
|---|---|
| `health` | 地址/版本/规则数/待应用状态/WAN IPv4 |
| `wan` | WAN 口 IP、网关、MAC、状态 |
| `hosts [--search S]` | 内网主机索引（ARP + DHCP 租约 + 静态映射 + DNS 覆盖，按 IP 合并） |
| `aliases` | 防火墙别名（IP/端口/URL 三类） |
| `sep` | 列表里的人工分隔符（只读） |
| `pf list [--search S] [--state enabled\|disabled] [--json]` | 列规则 |
| `pf get <id> [--json]` | 单条规则完整字段（读编辑表单，权威值） |
| `pf add --port P --target T [...] [--apply] [--dry-run]` | 新增 |
| `pf set <id> [...] [--apply] [--dry-run]` | 修改（只改给了的参数） |
| `pf del <id>... --yes [--apply]` | 删除（连带删关联过滤规则） |
| `pf enable <id>...` / `pf disable <id>...` | 启停（幂等） |
| `pf apply` | 应用待生效变更（重载 filter） |
| `pf export [--file F] [--iface wan]` | 导出声明式清单 |
| `pf diff --file F [--json]` | 对比清单与现场 |
| `pf sync --file F [--prune --yes] [--apply] [--dry-run]` | 按清单收敛 |
| `api <METHOD> <PATH> [--data JSON]` | 逃生口：直接调 REST API（需装包；路径自动补 `/api/v2`） |
| `raw --get PATH` / `raw --post PATH --data k=v [--out F]` | 逃生口：直接读写 GUI 页面 |

### 端口转发参数（`pf add` / `pf set` 共用）

| 参数 | 说明 |
|---|---|
| `--port` | 外网端口；范围写 `8000-8010` |
| `--port-end` | 范围终点 |
| `--target` | 内网目标 IP / 主机名 / `IP:端口` |
| `--target-port` | 内网端口（缺省 = 外网端口） |
| `--proto` | `tcp`(默认) / `udp` / `tcp/udp` / `any` |
| `--iface` | 默认 `wan` |
| `--dst` | `wanip`(默认) / `any` / 具体 IP / 别名 |
| `--src` | 允许源，默认 `any` |
| `--desc` | 描述（同步匹配键，必填才有意义） |
| `--no-assoc` | 不建关联放行规则 |
| `--pass-rule` | 关联规则设 `pass` |
| `--nat-reflection` | `default`/`enable`/`purenat`/`disable` |
| `--disabled` | 建成即停用 |
| `--apply` | 立刻应用（重载 filter） |
| `--dry-run` | 只打印将提交的表单字段 |

## 语义要点（照做就不会错）

1. **写操作分两段**：CLI 提交表单只写 config.xml；**要点 `--apply` 或事后 `pfscene pf apply` 才生效**。列表页那句「NAT配置已更改。必须应用更改才能使其生效。」就是这个状态。
2. **启停幂等**：`pf enable/disable` 已经处于目标状态时明确打印「跳过」，不重复提交。
3. **删除会连带删关联过滤规则**（实测：删 NAT 规则后 `firewall_rules.php` 里对应放行规则一起没了）。
4. **`pf set` 是增量改**：先读编辑表单全量现值，只覆盖你给的字段；不认识的字段原样回填。
5. **目标主机名解析依赖现场数据**：ARP / DHCP 租约 / 静态映射 / DNS 覆盖。若现场全是静态 IP 且 ARP 里没有主机名（很常见），就用 IP。

## 常见剧本

详见 [references/playbooks.md](references/playbooks.md)，这里是最高频的几条：

**新增一条转发并上线**

```bash
pfscene pf add --port 25565 --target 192.168.1.52 --desc "游戏服" --dry-run   # 先看字段
pfscene pf add --port 25565 --target 192.168.1.52 --desc "游戏服"            # 提交（未生效）
pfscene pf list --search 游戏服                                              # 确认规则
pfscene pf apply                                                            # 生效
```

**排查「规则建了但不通」**——按顺序看：

```bash
pfscene health                     # 有没有待应用变更（最常见原因）
pfscene pf list --search <关键字>   # 规则是不是停用、有没有关联过滤规则
pfscene pf get <id>                # 协议/端口/目标是否与预期一致
```

**存量审计 / 迁移**

```bash
pfscene pf export --file forwards.json     # 现场 → 清单
pfscene pf diff --file new.json            # 目标清单 vs 现场
pfscene pf sync --file new.json            # 新增/更新
pfscene pf sync --file new.json --prune --yes   # 再删掉带 prune 前缀的多余规则
```

**备份现场配置再动大手术**（配置文件含密钥，自己掌握存放位置）

```bash
pfscene raw --get "/diag_backup.php?download=xml" --out config.xml.bak
```

## 待应用 / 应用（两条后端行为不同）

| 后端 | 判待应用 | 应用 | 注意 |
|---|---|---|---|
| gui | 列表页出现「NAT配置已更改」横幅 | `POST /firewall_nat.php (apply=1)` | 同步，立刻可复核 |
| api | `GET /api/v2/firewall/apply` 的 `applied=false` | `POST /api/v2/firewall/apply` | **响应里的 `applied` 是调用前快照**，要轮询 1~3 秒才翻 true |

## GUI 表单协议速查（要自己写 curl 时看这里）

```
登录   GET /                                  → 取 csrfMagicToken
       POST /  usernamefld=…&passwordfld=…&login=Login&__csrf_magic=…
列表   GET  /firewall_nat.php                 → table#ruletable，行 tr#fr<id>
新建   POST /firewall_nat_edit.php            → 必须带 save=Save（否则静默不保存）
编辑   POST /firewall_nat_edit.php?id=<id>    → save=Save + id + associated-rule-id 回填
删除   POST /firewall_nat.php?act=del&id=<id> → 前端是 usepost，GET 无效
启停   POST /firewall_nat.php?act=toggle&id=<id>
应用   POST /firewall_nat.php  (apply=1)      → 仅当列表页出现「NAT配置已更改」横幅
```

字段全集与取值见 [references/endpoints.md](references/endpoints.md)；纯 curl 片段见 [references/curl.md](references/curl.md)。

## 关键坑（摘要，全量见 references/pitfalls.md）

- **不带 `save=Save` 的 POST 什么都不发生**：页面照常渲染、无报错、无新规则。这是最容易浪费一小时的一条。
- **`?act=del|toggle` 必须 POST + CSRF**，GET 只会拿回列表页。
- **CSRF token 逐页现取**（带时间戳，跨页复用会失败）。
- **端口是两件套**：`dstbeginport`（select，`其他` 的 value 是空串）+ `dstbeginport_cust`。只填 select 会丢端口。
- **单端口规则的 `dstendport` 会被 pfSense 回填成 begin**，读回时要归一成「非范围」。
- **编辑带关联规则的规则时** `filter-rule-association` 变成 `associated-rule-id`，不回填就冲掉关联。
- **`/api/v2/*` 未装包就是 nginx 404**，别以为地址写错了。
- **WAN 地址不在表格里**：`status_interfaces.php` 用的是 `<dl><dt>IPv4地址</dt><dd>…</dd>`。
- **别名页默认只列 IP 类**，要 `?tab=all` 才是全集。
- **列表页很大（200KB+）**：100+ 条规则 + 分隔符，别用「grep 端口号」判存在，同端口可能出现多次。

## 安全边界

| 动作 | 保护 |
|---|---|
| 删除 | 必须 `--yes` |
| 批量删 | 清单须有 `prune_descr_prefix` + `--prune` + `--yes` |
| 生效 | 默认不重载 filter，需 `--apply` |
| 改规则 | 全量回填原值，只覆盖受管字段 |
| 凭据 | 只从参数/env/配置文件；仓库无明文 |

**绝不**在没有用户确认的情况下：改 WAN/接口配置、改 filter 规则（`firewall_rules.php`）、动 1:1 NAT 或出站 NAT、重启/关机（`diag_reboot.php` / `diag_halt.php`）。这些不在本 skill 范围内，`raw` 也不该拿来干这些。

## 相关文件

| 文件 | 内容 |
|---|---|
| [references/api.md](references/api.md) | RESTAPI 包：版本对应、安装、鉴权、端点与字段映射、坑 |
| [references/endpoints.md](references/endpoints.md) | GUI 页面清单、表单字段全集与取值、列表列序 |
| [references/pitfalls.md](references/pitfalls.md) | 实测坑全集（含复现与修法） |
| [references/playbooks.md](references/playbooks.md) | 剧本：上线、迁移、审计、排障、备份 |
| [references/curl.md](references/curl.md) | 纯 curl/jq 片段（不依赖本 CLI） |