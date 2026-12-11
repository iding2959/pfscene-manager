# 剧本（playbooks）

真实场景的完整走法。命令都基于 `scripts/pfscene.py`（零依赖）。

## 0. 开工前自检

```bash
pfscene health
```

要能同时看到：`版本 2.7.2-RELEASE`、规则条数、`待应用 无`、`WAN IPv4`。

- 版本不符（2.8+/2.6-）先只做只读命令，写操作小步试一条并立刻删
- `待应用 有` → 现场有别人没提交的变更，先问清楚再动，别替别人一并应用

## 1. 新增一条端口转发并上线

```bash
# ① 目标是谁？名字能查到就用名字
pfscene hosts --search 192.168.1.52

# ② 看一眼最终表单字段（不落库）
pfscene pf add --port 25565 --target 192.168.1.52 --target-port 25565 \
               --proto tcp --desc "游戏服(minecraft)" --dry-run

# ③ 先建成停用，便于验证
pfscene pf add --port 25565 --target 192.168.1.52 --target-port 25565 \
               --proto tcp --desc "游戏服(minecraft)" --disabled

# ④ 确认规则内容无误
pfscene pf list --search 游戏服
pfscene pf get <新id>

# ⑤ 启用 + 应用
pfscene pf enable <新id> --apply

# ⑥ 验证：从外网访问，或看 filter 状态
pfscene raw --get /status_filter_reload.php
```

要点：

- `--desc` 一定要给：它是声明式同步的匹配键，也是人肉排障时唯一的语义线索
- 默认协议是 `tcp`；UDP 游戏/语音要显式 `--proto udp` 或 `--proto tcp/udp`
- 没给 `--no-assoc` 时会自动生成关联放行规则（GUI 默认行为），列表「过滤规则」列显示「关联」

## 2. 改一条已有规则

```bash
pfscene pf get <id>                          # 先看现值
pfscene pf set <id> --target-port 8081       # 只改内网端口
pfscene pf set <id> --target 192.168.1.60    # 只改目标（主机名会自动解析）
pfscene pf set <id> --port 8443 --apply      # 改外网端口并生效
```

`pf set` 是增量改：没给的字段用编辑表单里的现值回填，不会把 `srcnot`、`nordr`、`associated-rule-id` 这些你没关心的字段抹掉。

## 3. 批量把「旧 nat 规则」迁到新机器

```bash
pfscene pf export --file old.json     # ① 现存规则 → 清单
jq '.forwards |= map(select(.target=="192.168.1.52") | .target="192.168.1.62")' \
   old.json > new.json               # ② 改目标（jq 就地改清单）

pfscene pf diff --file new.json      # ③ 看差多少（只读）
pfscene pf sync --file new.json      # ④ 收敛（新增/更新，未生效）
pfscene pf list --search 192.168.1.62
pfscene pf apply                     # ⑤ 统一生效
```

注意：`sync` 只做「清单里有的」，删旧机器规则要另外明确：

```bash
# 清单里给 prune_descr_prefix，再显式 --prune --yes
jq '.prune_descr_prefix="psm:old-" | .forwards |= map(.name="psm:new-"+.name)' new.json > cut.json
pfscene pf sync --file cut.json --prune --yes --apply
```

## 4. 只读审计（接手别人的防火墙）

```bash
pfscene pf list                                  # 全量
pfscene pf list --state disabled                 # 停用的僵尸规则
pfscene pf export --file audit.json              # 落地成 JSON 交给 jq 分析
jq -r '.forwards[] | [.name,.port,.target,.target_port,.proto] | @tsv' audit.json | column -t
jq -r '[.forwards[].target] | group_by(.) | map({target:.[0], n:length}) | sort_by(-.n)[] | "\(.n)\t\(.target)"' audit.json
```

常用判据：

- 同一目标聚合端口数 → 哪台机器对外暴露最多
- `name` 为空的规则 → 历史遗留，建议补描述后纳入同步清单
- 端口重复（同端口多条不同目标）→ 只有一条会命中，属于配置错误

## 5. 排障：规则建了但访问不通

按顺序排查，**每一步都在缩小范围**：

```bash
# ① 变更到底生效了吗
pfscene health | grep 待应用

# ② 规则状态对不对（停用？关联规则在不在？）
pfscene pf list --search <关键字>

# ③ 字段细节对不对（协议 tcp vs tcp/udp、目标端口、dst 是 WAN address 还是 any）
pfscene pf get <id>

# ④ 关联的放行规则真的存在吗
pfscene raw --get /firewall_rules.php | grep -c "<描述关键字>"

# ⑤ 内网目标自己在监听吗（用 pfSense 的测试口探测）
pfscene raw --post /diag_testport.php --data "host=192.168.1.52" --data "port=25565" \
            --data "ipprotocol=inet" --data "srcport=any" --data "submit=Test"
```

经验顺序：**待应用 > 规则停用 > 协议不符 > 目标端口写错 > 关联放行规则缺失 > 内网服务没监听**。

## 6. 动大手术前先备份

```bash
pfscene raw --get "/diag_backup.php?download=xml" --out pf-backup-$(date +%Y%m%d-%H%M).xml
```

`config.xml` 含全部口令/密钥/证书，**别提交到任何仓库**、别贴到聊天里。要恢复只能走 WebGUI 的 Backup & Restore（不在本工具范围）。

## 7. 停用而不是删除（发布期间临时关）

```bash
pfscene pf disable <id> --apply     # 关：规则保留、filter 重载
# …发布…
pfscene pf enable  <id> --apply     # 开回来
```

比删除安全：删了会连带删关联过滤规则，重建时 `associated-rule-id` 要重来一遍。

## 8. 用 GUI 页面做逃生口

CLI 没封装的页面用 `raw`：

```bash
pfscene raw --get /status_gateways.php --out gw.html
pfscene raw --post /diag_ping.php --data "host=8.8.8.8" --data "source=wan" --data "submit=Ping"
pfscene raw --get /firewall_nat_1to1.php --out 1to1.html     # 只读查看，别去改
```

**只读优先**。`raw --post` 能打到任何页面，包括重启/关机——不要用它做这类事。