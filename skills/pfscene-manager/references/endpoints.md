# 端点与字段地图（pfSense 2.7.2-RELEASE 实测）

> 全部为 WebGUI 页面（无 REST API）。会话：`PHPSESSID` + 每页现取的 `__csrf_magic`。

## 0. 会话与 CSRF

```
GET  /                          → 登录页，内联 var csrfMagicToken = "sid:…,<ts>;ip:…,<ts>"
POST /                          → usernamefld / passwordfld / login=Login / __csrf_magic
                                   成功：302 → / ，随后 / 标题变「… - 状态: 仪表大厅」
                                   成功标志：页面里存在 /index.php?logout
```

- 每个表单页都有 `<input type='hidden' name='__csrf_magic' value="sid:…,<ts>">`
- **POST 用当前表单页的 token**，不要跨页复用（实测跨页会 CSRF 校验失败）
- 会话失效时任何页面都会 302 到登录页 → CLI 直接报「会话失效」而不是解析空表格

## 1. 端口转发

### 列表 `/firewall_nat.php`

| 项 | 值 |
|---|---|
| 规则表 | `table#ruletable > tbody.user-entries` |
| 规则行 | `tr#fr<id>`；停用的行多一个 `class="disabled"` |
| 分隔符行 | `tr.separator`，单元格文本形如 `=====ssh=====` |
| 列序 | 勾选 / 启停图标 / 关联图标 / 接口 / 协议 / 源地址 / 源端口 / 目标地址 / 目标端口 / NAT IP / NAT端口 / 描述 / 动作 |
| 行内动作 | `firewall_nat_edit.php?id=N`（改）、`?dup=N`（复制）、`firewall_nat.php?act=del&id=N`（删，usepost） |
| 启停 | `firewall_nat.php?act=toggle&id=N`（usepost） |
| 关联标记 | 第三列有 `<i class="fa fa-random">` = 这条 NAT 管理着一条过滤规则 |

已知端口的显示会被加名字：`22 (SSH)`；读程序里要取首个 token。

### 新建/编辑 `/firewall_nat_edit.php[?id=N|?dup=N]`

请求：`POST /firewall_nat_edit.php`，**必须含 `save=Save`**（值随意，字段名必须有）。

| 字段 | 取值 | 备注 |
|---|---|---|
| `disabled` | `yes` / 缺省 | 勾选=停用 |
| `nordr` | `yes` / 缺省 | 禁用 NAT reflection 的旁路开关 |
| `interface` | `wan` / `lan` / `openvpn` | 默认 `wan` |
| `ipprotocol` | `inet` / `inet6` | 默认 `inet` |
| `proto` | `any` `tcp` `udp` `tcp/udp` `icmp` `esp` `ah` `gre` `ipv6` `igmp` `pim` `ospf` `sctp` | 端口转发用前四个 |
| `srcnot` | `yes` / 缺省 | 源取反 |
| `srctype` | `any` `single` `network` `pptp` `pppoe` `l2tp` `wanip` `lanip` `wan` `lan` | `single` 时 `src` 才有意义 |
| `src` | 地址/别名 | |
| `srcmask` | `1`..`128` | 仅 `network` 用 |
| `srcbeginport` + `srcbeginport_cust` | select + 文本 | 「其他」= value 空串 |
| `srcendport` + `srcendport_cust` | 同上 | |
| `dstnot` | `yes` / 缺省 | |
| `dsttype` | `any` `single` `network` `(self)` `pptp` `wanip` `lanip` `wan` `lan` | **新建表单默认 `network`**；要「WAN address」必须显式传 `wanip` |
| `dst` | 地址/别名 | `dsttype=wanip` 时留空 |
| `dstmask` | `1`..`31` | |
| `dstbeginport` + `dstbeginport_cust` | select + 文本 | 「其他」= value 空串 |
| `dstendport` + `dstendport_cust` | 同上 | 单端口可留空 |
| `localtype` | `single`（默认）/ `wanip` / `lanip` | |
| `localip` | 内网目标 IP / 别名 | |
| `localbeginport` + `localbeginport_cust` | 同上 | |
| `descr` | 描述 | 声明式同步的匹配键 |
| `nosync` | `yes` / 缺省 | |
| `natreflection` | `default` / `enable` / `purenat` / `disable` | |
| `filter-rule-association` | `` (None) / `add-associated` / `add-unassociated` / `pass` | **仅新建表单**；GUI 默认 `add-associated` |
| `associated-rule-id` | `` (None) / `pass` / `nat_<id>` / `new` | **仅编辑表单**；带关联时必填回原值 |
| `id` | 规则 id | 编辑时 hidden |
| `after` | 排序锚点 | 缺省追加到末尾；`after=-1` 加到顶部 |
| `save` | `Save` | **必须有** |

### 应用变更

列表页出现横幅时才有得点：

```html
<div class="alert alert-warning clearfix">
  <div class="pull-left">NAT配置已更改。<br>必须应用更改才能使其生效。</div>
  <form method="post" class="pull-right">
    <input type='hidden' name='__csrf_magic' value="…">
    <button type="submit" name="apply" value="应用更改">应用更改</button>
  </form>
</div>
```

表单无 `action` → POST 回 `/firewall_nat.php`，字段 `apply`。判据：页面文本含 `NAT配置已更改`（英文包 `The NAT configuration has been changed`）。

### 删除 / 启停（usepost）

```
POST /firewall_nat.php?act=del&id=<id>     body: __csrf_magic=…&act=del&id=<id>
POST /firewall_nat.php?act=toggle&id=<id>  body: __csrf_magic=…&act=toggle&id=<id>
```

两者改完同样进入「待应用」状态。删除带关联规则的 NAT → 关联过滤规则一并消失（实测）。

## 2. 辅助只读页

| 页面 | 结构 | 用途 |
|---|---|---|
| `/index.php` | 页脚含 `2.7.2-RELEASE`；含 `/index.php?logout` | 版本、登录态判据 |
| `/status_interfaces.php` | `div.panel` → `h2`「WAN接口(wan, em0)」→ `dl` 的 `dt`/`dd` | WAN IPv4/网关/MAC/状态。**不是表格** |
| `/diag_arp.php` | 表格：接口 / IP地址 / MAC地址 / 主机名 / 状态 / 链接类型 / 动作 | 在线主机 |
| `/status_dhcp_leases.php[?all=1]` | 表格：IP地址 / MAC地址 / 主机名 / 描述 / 开始 / 结束 | 租约（`?all=1` 连静态） |
| `/services_dhcp.php?if=lan` | 「DHCP Static Mappings」表：静态ARP / MAC地址 / IP地址 / 主机名 / 描述 | 静态绑定 |
| `/services_unbound.php` | 「主机覆盖」表：主机名 / 主机的父域 / 主机返回的IP / 描述 | DNS 主机名 → IP |
| `/firewall_aliases.php?tab=all` | 表：名称 / 类型 / 值 / 描述 | 别名（默认页只有 IP 类） |
| `/firewall_rules.php` | 过滤规则表 | 查关联规则是否存在 |
| `/diag_backup.php?download=xml` | `config.xml` 全文 | 全量备份（含密钥，注意存放） |

## 3. 未覆盖但存在的入口（本工具不封装）

| 页面 | 说明 |
|---|---|
| `/firewall_nat_1to1.php` | 1:1 NAT |
| `/firewall_nat_out.php` | 出站 NAT |
| `/firewall_nat_npt.php` | NPt（IPv6） |
| `/firewall_rules.php` | 过滤规则（关联规则由 NAT 页自动维护） |
| `/diag_reboot.php`、`/diag_halt.php` | 重启/关机 —— **禁止由 Agent 触发** |

## 4. 版本兼容

- 基线：**2.7.2-RELEASE**（中文包）。字段名与路径在 2.4.x–2.7.x 之间基本一致，2.8+ 未验证。
- 若哪天现场装了 `pfSense-pkg-RESTAPI`，同语义端点会是 `POST /api/v2/firewall/nat/port_forwards`（JSON，Bearer 鉴权），比表单省事；本 skill 不实现它，避免未实测代码进仓库。