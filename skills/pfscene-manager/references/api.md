# RESTAPI 后端（可选）：安装 / 版本对应 / 端点映射 / 坑

pfSense 官方**没有** API。能拿到干净 JSON 的唯一办法是装第三方包 **pfSense-pkg-RESTAPI**
（仓库 `pfrest/pfSense-pkg-RESTAPI`，早期叫 `jaredhendrickson13/pfsense-api`）。

本 CLI 默认 `--backend auto`：探到 `/api/v2/system/version` 能 200 就走 API，否则回落 WebGUI 表单。
装了包但不想用，加 `--backend gui` 即可。

## 1. 版本必须和 pfSense 对齐（最关键）

发布资产按 pfSense 版本命名：`pfSense-<pfSense 版本>-pkg-RESTAPI.pkg`。**包里没有 pfSense 版本兼容逻辑，
装错版本等于把错的 PHP 代码塞进 `/usr/local/pkg/RESTAPI`。**

| pfSense | 用哪个包 |
|---|---|
| CE 2.7.2 | `v2.4.3` 的 `pfSense-2.7.2-pkg-RESTAPI.pkg`（v2.5.0 起不再出 2.7.x 包） |
| CE 2.8.1 / 2.9.x | `v2.11.x` 对应资产 |
| Plus 25.11+ / 26.x | `v2.11.x` 对应资产 |

查最新可用资产：

```bash
curl -sL https://api.github.com/repositories/235437794/releases/latest \
  | jq -r '.tag_name, (.assets[].name)'
```

决定用哪个 tag 之前，先确认它带你要的 pfSense 版本资产：

```bash
curl -sL 'https://api.github.com/repositories/235437794/releases?per_page=100' \
  | jq -r '.[] | .tag_name as $t | [.assets[].name]
           | map(select(test("2\\.7\\.2-pkg"))) | if length>0 then $t else empty end'
```

## 2. 安装（实测流程，2026-12-10）

pfSense 上 `pkg` 的仓库里没有这个包，只能 `pkg-static add <本地文件>`。

```sh
# ① 在能上网的机器上下载对应版本（示例：2.7.2 → v2.4.3）
curl -L -o pfSense-2.7.2-pkg-RESTAPI.pkg \
  https://github.com/pfrest/pfSense-pkg-RESTAPI/releases/download/v2.4.3/pfSense-2.7.2-pkg-RESTAPI.pkg
sha256sum pfSense-2.7.2-pkg-RESTAPI.pkg   # 记下，落机后比对

# ② 传上去。三条路，按现场选：
#    a) 现场有可访问的 HTTP：在下载机起 http.server，pfSense 侧 fetch
#       （本机 192.168.0.183:8899 → pfSense `fetch -o /tmp/restapi.pkg http://192.168.0.183:8899/...`）
#    b) WebGUI → Diagnostics → Command Prompt（UPLOAD 上传到 /tmp）
#    c) 开了 SSH 就直接 scp

# ③ 装（pfSense 的 pkg 不接受 -y）
pkg-static add /tmp/restapi.pkg
```

安装脚本会：登记包 → 建 `/usr/local/bin/pfsense-restapi` → 生成 endpoints/forms/schemas →
恢复既有配置 → **重启 webGUI**。重启期间 WebGUI/API 会断 ~10 秒，脚本里的 `fetch` 请求会
报 `RemoteDisconnected`，属正常。

验证：

```sh
pkg-static info pfSense-pkg-RESTAPI
ls /usr/local/www/api/v2
curl -k -u admin:口令 https://<pfSense>:8442/api/v2/system/version | jq .data
# 期望 {"version":"2.7.2-RELEASE", ...}
```

## 3. 鉴权

默认 `auth_methods=["BasicAuth"]`，直接复用 WebGUI 的本地用户口令，**不需要另建 token**：

```bash
curl -k -u admin:'口令' https://host:8442/api/v2/firewall/nat/port_forwards | jq '.data|length'
```

- `POST /api/v2/auth/jwt` 在默认配置下会 401（JWT 未启用）；要启用得改 `auth_methods`
- 权限按 pfSense 的 privilege 体系走（`page-all` = 全权）。给只读账号时注意 API 也有写权限划分

## 4. 端口转发端点（本 CLI 用的就这几条）

| 用途 | 方法 + 路径 |
|---|---|
| 列表 | `GET /api/v2/firewall/nat/port_forwards` |
| 单条 | `GET /api/v2/firewall/nat/port_forward?id=N` |
| 新增 | `POST /api/v2/firewall/nat/port_forward` |
| 修改 | `PATCH /api/v2/firewall/nat/port_forward`（body 带 `id`） |
| 删除 | `DELETE /api/v2/firewall/nat/port_forward?id=N` |
| 应用 | `POST /api/v2/firewall/apply` |
| 待应用状态 | `GET /api/v2/firewall/apply` |

### 字段映射（GUI ↔ API）

| 语义 | GUI 表单 | API |
|---|---|---|
| 接口 | `interface=wan` | `interface: "wan"` |
| 协议 | `proto=tcp/udp` | `protocol: "tcp/udp"` |
| 目标地址 = WAN | `dsttype=wanip`, `dst=""` | `destination: "wan:ip"` |
| 目标 = any | `dsttype=any` | `destination: "any"` |
| 端口 | `dstbeginport_cust` | `destination_port: "8442"` |
| 端口范围 | `dstbeginport`+`dstendport` | `destination_port: "8000:8010"` |
| 内网目标 | `localip` | `target` |
| 内网端口 | `localbeginport_cust` | `local_port` |
| 描述 | `descr` | `descr` |
| 停用 | `disabled=yes` | `disabled: true` |
| NAT 反射 | `natreflection=default/enable/purenat/disable` | `natreflection: null/"enable"/"purenat"/"disable"` |
| 关联规则 | `filter-rule-association` / `associated-rule-id` | `associated_rule_id: ""/"new"/"pass"/"nat_…"` |
| id | 配置数组下标 | 配置数组下标（**同一套，删除后会重排**） |

API 还会回 `created_time` / `created_by` / `updated_time` / `updated_by` —— GUI 页面不显示，巡检时很有用。

## 5. 坑（实测）

1. **`POST /firewall/apply` 的返回不是结果**：响应里的 `applied/pending_subsystems` 是**调用前**的快照，
   紧接着 `GET /firewall/apply` 还是 `applied:false`，实测 1~3 秒脏标志才消失。CLI 因此轮询最多 20 秒。
2. **`id` 是配置数组下标**：删掉中间一条，后面所有 id 前移。脚本里别缓存 id，每次按 `descr`/端口重新查。
3. **`/api/v2/interface`（单数）在 2.4.3 上是空数组**，取接口信息要用 `/api/v2/interfaces`。
4. **`destination_port` 用冒号表示范围**（`8000:8010`），不是 GUI 里的两个字段。
5. **装包/升级后必须对齐版本**：pfSense 升级后旧包可能直接失效（`/api/v2/*` 变 404 或 PHP 致命错误），
   要换对应 pfSense 版本的新包重装。
6. **卸载会留配置**：`pkg-static remove pfSense-pkg-RESTAPI` 会跑 deinstall 脚本删 `/usr/local/www/api/v2`；
   配置段（`installedpackages/RESTAPI`）是否保留取决于版本，重装前留好备份。
7. **安全面**：API 与 WebGUI 同端口同 nginx，能访问 8442 的人本来就能打登录页；但 API 适合脚本，
   建议在 API 设置里开 **Login Protection / Access List**（限定源 IP），并给自动化单独建账号，
   不要到处散 admin 口令。

## 6. 关联的只读端点（本 CLI 已用/可拓展）

| 用途 | 路径 |
|---|---|
| ARP 表 | `/api/v2/diagnostics/arp_table` |
| 接口 | `/api/v2/interfaces` |
| 别名 | `/api/v2/firewall/aliases` |
| 过滤规则 | `/api/v2/firewall/rules`（可用 `associated_rule_id` 关联） |
| DHCP 租约 | `/api/v2/status/dhcp_server/leases` |
| DHCP 静态映射 | `/api/v2/services/dhcp_server/static_mappings` |
| DNS 主机覆盖 | `/api/v2/services/dns_resolver/host_overrides` |
| 设置 | `/api/v2/system/restapi/settings` |
| OpenAPI 全量 | `/api/v2/schema/openapi`（3.4 MB，可 `jq` 查任意端点） |

本 CLI 用 `pfscene api GET /firewall/rules` 这种形式临时调用任意端点，不用等封装。