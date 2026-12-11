# 纯 curl / jq 片段（不依赖本 CLI）

`H` = pfSense 地址（含端口），自签证书一律 `-k`。

```bash
H=https://192.168.0.234:8442
JAR=/tmp/pf.jar
```

## 登录（拿会话 + 首页 token）

```bash
rm -f $JAR
TOK=$(curl -sk -c $JAR $H/ | grep -o 'csrfMagicToken = "[^"]*"' | sed 's/csrfMagicToken = "//;s/"$//')

curl -sk -b $JAR -c $JAR -o /dev/null -w '%{http_code} -> %{redirect_url}\n' \
  --data-urlencode "usernamefld=$PFSENSE_USER" \
  --data-urlencode "passwordfld=$PFSENSE_PASS" \
  --data-urlencode "login=Login" \
  --data-urlencode "__csrf_magic=$TOK" \
  $H/

# 校验：能拿到「注销」入口就是登录成功
curl -sk -b $JAR $H/ | grep -c 'index.php?logout'
```

## 页面 token（每个写操作前现取）

```bash
tok() {  # tok <path>
  curl -sk -b $JAR "$H$1" \
    | grep -o "name='__csrf_magic' value=\"[^\"]*\"" \
    | sed 's/.*value="//;s/"$//'
}
```

## 端口转发列表

```bash
# 行数（= 规则数；frc 是勾选框，别重复算）
curl -sk -b $JAR $H/firewall_nat.php | grep -c 'id="fr[0-9]'

# 抽取「描述 → 端口 → 目标」三元组（粗粒度 grep，正式场合用 CLI 的结构化输出）
curl -sk -b $JAR $H/firewall_nat.php \
  | grep -oE 'firewall_nat_edit\.php\?id=[0-9]+' | wc -l
```

## 新建一条（注意 `save=Save`）

```bash
T=$(tok /firewall_nat_edit.php)
curl -sk -b $JAR -o /tmp/created.html -w '%{http_code} %{url_effective}\n' \
  -d "save=Save" \
  -d "__csrf_magic=$T" \
  -d "interface=wan" \
  -d "ipprotocol=inet" \
  -d "proto=tcp" \
  -d "srctype=any" \
  -d "dsttype=wanip" \
  -d "dstbeginport=" -d "dstbeginport_cust=25565" \
  -d "dstendport=" -d "dstendport_cust=" \
  -d "localtype=single" \
  -d "localip=192.168.1.52" \
  -d "localbeginport=" -d "localbeginport_cust=25565" \
  -d "descr=游戏服" \
  -d "natreflection=default" \
  -d "filter-rule-association=add-associated" \
  $H/firewall_nat_edit.php

# 成功判据：url_effective 是 …/firewall_nat.php；若还是 firewall_nat_edit.php 就是被退回（常见原因：漏 save）
```

## 删除 / 启停（必须 POST）

```bash
T=$(tok /firewall_nat.php)
curl -sk -b $JAR -o /dev/null -d "__csrf_magic=$T" -d "act=del" -d "id=55" \
  "$H/firewall_nat.php?act=del&id=55"

curl -sk -b $JAR -o /dev/null -d "__csrf_magic=$T" -d "act=toggle" -d "id=55" \
  "$H/firewall_nat.php?act=toggle&id=55"
```

## 应用变更

```bash
# 先确认有待应用横幅
curl -sk -b $JAR $H/firewall_nat.php | grep -c 'NAT配置已更改'

T=$(tok /firewall_nat.php)
curl -sk -b $JAR -o /dev/null -d "__csrf_magic=$T" -d "apply=1" $H/firewall_nat.php
```

## 只读查询片段

```bash
# 版本
curl -sk -b $JAR $H/index.php | grep -oE '[0-9]+\.[0-9]+\.[0-9]+-[A-Za-z0-9]+' | head -1

# WAN 地址（dl/dt/dd 结构）
curl -sk -b $JAR $H/status_interfaces.php \
  | grep -o 'IPv4地址</dt><dd>[0-9.]*' | head -1 | sed 's/.*<dd>//'

# ARP 表 → IP/MAC
curl -sk -b $JAR $H/diag_arp.php \
  | grep -oE '<td>192\.168\.[0-9.]+</td>\s*<td>[0-9a-f:]{11,17}</td>' | head

# 别名（全集）
curl -sk -b $JAR "$H/firewall_aliases.php?tab=all" | grep -A3 '<th>名称</th>' | head

# 备份 config.xml（含密钥，注意存放）
curl -sk -b $JAR -o pf-backup.xml "$H/diag_backup.php?download=xml"
```

## 用 jq 处理 CLI 的结构化输出

```bash
# 按目标聚合端口数（谁对外暴露最多）
pfscene --json pf list | jq -r 'group_by(.target) | map({t:.[0].target,n:length}) | sort_by(-.n) | .[] | "\(.n)\t\(.t)"'

# 停用规则清单
pfscene --json pf list --state disabled | jq -r '.[] | "\(.id)\t\(.port)\t\(.name)"'

# 没有描述的规则（建议补 desc 后纳入清单）
pfscene --json pf list | jq -r '.[] | select(.name=="") | "\(.id)\t\(.port)\t\(.target)"'

# diff 的结构化差异
pfscene --json pf diff --file forwards.json | jq '.update[] | {id,name,changes}'
```