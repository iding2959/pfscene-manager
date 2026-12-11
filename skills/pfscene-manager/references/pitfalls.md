# 实测坑全集（pfSense 2.7.2-RELEASE）

每条都标注了「症状 → 根因 → 修法」，都是本次在 `192.168.0.234:8442` 真机上撞出来的。

## 1. `POST firewall_nat_edit.php` 不带 `save=Save` → 静默不保存

**症状**：POST 返回 200，页面还是编辑页（没有 302 到列表），**页面里没有任何错误提示**，也没有 `input_errors` 区块；再查列表，规则根本没建。刚才填的值也全部丢失（表单回显是空的）。

**根因**：`firewall_nat_edit.php` 只在 `$_POST['save']` 存在时才进入保存分支；缺了它，整个请求等于「重新渲染一张空表单」。

**修法**：提交时带上 `save=Save`（值不校验，字段名必须有）。

> 这一条最坑：所有「按字段表构造 POST」的实现都会中招，而且报错信息为零。判断是否成功要看**最终 URL 是否变成 `firewall_nat.php`**，不要看 HTTP 状态码。

## 2. `?act=del` / `?act=toggle` 用 GET → 什么都不发生

**症状**：GET `/firewall_nat.php?act=del&id=55` 返回 200，页面看起来正常，规则还在。

**根因**：这两个链接在 HTML 里带 `usepost` 属性，前端 JS 把它改写成带 CSRF 的 POST。服务端只认 POST。

**修法**：`POST` 同一 URL，body 带 `__csrf_magic`（+ `act`/`id` 更保险）。

## 3. CSRF token 跨页复用 → 校验失败

**症状**：一批操作里第一条成功，后面全部失败；或直接跳回登录页。

**根因**：csrf-magic 的 token 形如 `sid:<hex>,<ts>;ip:<hex>,<ts>`，带时间戳且与页面绑定。

**修法**：**每个写操作前重新 GET 一次目标页取 token**。CLI 里 `post_form()` 就是这么做的（代价是一次额外 GET，换来稳）。

## 4. 端口是「select + _cust」两件套

**症状**：自建 POST 后端口为空，或落成 `any`。

**根因**：`dstbeginport` 是 select，选项里「其他」的 `value` 是**空串**（不是 `other`），真正端口在 `dstbeginport_cust` 文本框里；`srcbeginport` / `localbeginport` 同理。只填 select 时服务端拿到空 → 该字段视为未设。

**修法**：`dstbeginport=""` + `dstbeginport_cust="25565"` 两个一起给（本 CLI 的 `build_form` 已封装）。

## 5. 单端口规则的 `dstendport` 会被回填

**症状**：读回规则时 `port_end` 与 `port` 相等，diff 时误判「范围变了」。

**根因**：pfSense 内部把单端口存成 begin==end，编辑页把 `dstendport_cust` 也渲染成同一个值。

**修法**：读回时若 `end == begin` 就归一成空串（`_port_end()`）。

## 6. 关联过滤规则的两个字段名

**症状**：改了一条规则后，关联的放行规则丢了，或者多出一条重复的。

**根因**：新建表单里字段叫 `filter-rule-association`（`` / `add-associated` / `add-unassociated` / `pass`）；**编辑表单里改叫 `associated-rule-id`**（`` / `pass` / `nat_<id>` / `new`）。名字写错 → 服务端看不到该字段 → 关联被清。

**修法**：编辑时先读表单、把 `associated-rule-id` 原值回填；要新建关联才传 `new`。

## 7. `/api/v2/*` 全 404 ≠ 地址写错

**症状**：`curl https://host:8442/api/v2/system/version` → nginx 404 页。

**根因**：`pfSense-pkg-RESTAPI` 没装。这是第三方包，不是 pfSense 自带。

**修法**：走 GUI（本 skill 的做法）。若确实要 API，得先在 Package Manager 装包——那是改防火墙的行为，必须先问用户。

## 8. WAN 地址不在表格里

**症状**：按「表格 + IP地址 列」解析 `status_interfaces.php`，拿到空结果。

**根因**：这页用 `div.panel` → `h2`「WAN接口(wan, em0)」→ `<dl><dt>IPv4地址</dt><dd>192.168.0.234</dd></dl>`。

**修法**：找 `h2` 以 `WAN` 开头的 panel，按 `dt`/`dd` 顺序配对取值。

## 9. 别名页默认只列 IP 类

**症状**：`/firewall_aliases.php` 返回「没有别名」，但引用别名做 dst 的规则确实能用。

**根因**：页面按 tab 分 `ip` / `port` / `url`，默认 `ip`，端口别名在 `?tab=port`。

**修法**：用 `?tab=all` 取全集。

## 10. 列表页里的「关联」标记藏在子元素

**症状**：自建解析判断「有没有关联过滤规则」时全部为否。

**根因**：标记是第三列 `<td>` 里的 `<i class="fa fa-random" title="防火墙规则IDnat_xxx由该规则管理">`，`td` 本身没有 class。

**修法**：在单元格子树里找带 `fa-random` 的元素，而不是看 `td` 的 class。

## 11. 列表页 200KB+，别用 grep 判断规则是否存在

**症状**：`grep 38080 page.html` 命中，但那条规则其实是另一个目标的。

**根因**：同端口可以存在多条（不同协议/不同目标/停用与启用并存），且页面里还有分隔符、隐藏表单、JS 模板。

**修法**：按 `tr#fr<id>` 解析成结构化数据再匹配；判断存在性用 id 集合差。

## 12. 停用/启用只是写配置，生效靠「应用更改」

**症状**：`act=toggle` 成功、列表状态变了，但流量行为没变。

**根因**：NAT 变更两段式：写 config.xml → 应用（重载 filter）。

**修法**：`pfscene pf apply`。注意**应用是全局的**：会把别人也在等的变更一起生效。

## 13. 删 NAT 会连带删关联过滤规则

**症状**：删掉一条 NAT 后，原本的放行规则也没了（`firewall_rules.php` 里搜不到原描述）。

**根因**：关联规则的生命周期挂在 NAT 规则上。

**修法**：这是预期行为，但要在批量删除前排一遍：`pf list` 看「过滤规则」列是否显示「关联」。

## 14. 登录失败会触发 webConfigurator 锁定

**症状**：口令错几次后，即使输对也登不进去。

**根因**：pfSense 对 WebGUI 登录有 brute-force 保护。

**修法**：不要在脚本里循环重试登录；失败一次就停下来核对凭据（含不可见字符）。

## 15. `head`/`jq` 提前断开 → BrokenPipe 噪音

**症状**：`pfscene raw --get … | head -c 200` 后 stderr 出现 `Exception ignored while flushing sys.stdout: BrokenPipeError`。

**根因**：解释器退出阶段刷缓冲又抛一次，没人接。

**修法**：`main()` 的 `finally` 里主动 flush 并捕获（已实现）。

## 16. 主机名解析经常拿不到

**症状**：`pf add --target argocd` 报「找不到主机」。

**根因**：现场以**静态 IP 为主**（无 DHCP 租约），ARP 表里主机名列本来就是空的，DNS 覆盖也是空的。

**修法**：直接用 IP。`pfscene hosts` 能确认哪些条目真有名字。工具不会瞎猜。

## 17. 分隔符/排序不在本工具范围

**症状**：想给新规则塞到某个分隔符下面。

**根因**：分隔符是前端可视化功能（`addsep` 按钮 + 拖拽 + `order-store` 提交顺序），写入路径没有稳定契约。

**修法**：`sep` 只读列出；要调整顺序到 WebGUI 拖。`firewall_nat_edit.php?after=-1` 可以「加到顶部」。
## 18. 空表格会把表头当数据行

**症状**：`hosts` 里出现一台名叫「主机名」的主机；或者某页明明没数据却解析出一条记录。

**根因**：pfSense 的空数据表只有 `<thead>` + 空 `<tbody>`；如果解析器在 tbody 为空时「退化成取所有 tr」，就会把表头行当数据。

**修法**：只取 `tbody` 下的 `tr`，显式跳过 `thead`（本仓库 `dom.table_rows` 已如此）。

## 19. 空表格的「占位行」也是行

**症状**：DHCP 租约页在无租约时渲染一行 `<td colspan=10>没有要显示的租约</td>`，被当成一台 IP 叫「没有要显示的租约」的主机。

**修法**：合并主机索引时用 `is_ipv4()` 过滤，非合法 IPv4 的条目直接丢弃。

## 20. REST API：`apply` 的返回不是结果

**症状**：`POST /api/v2/firewall/apply` 返回 `{"applied":false,"pending_subsystems":["natconf"]}`，
紧接着 `GET /api/v2/firewall/apply` 还是 `applied:false`，看起来「应用失败」，但 GUI 页面已经干净了。

**根因**：返回体是**调用前**的快照；脏标志要等 filter 重载完成才清，实测 1~3 秒。

**修法**：POST 后轮询 `GET /firewall/apply` 直到 `applied:true`（本 CLI 轮询上限 20s）。

## 21. REST API：`id` 是配置数组下标

**症状**：批量操作时删掉中间一条，后面「同一条规则」的 id 变了，脚本按旧 id 操作打到别的规则上。

**根因**：API（和 GUI 一样）的 id 就是 `$config['nat']['rule']` 的下标。

**修法**：不要长期缓存 id；每次按 `descr` / 端口重新查。本 CLI 的 `pf list` 每次实时取。

## 22. REST API：`/interface` 是空的

**症状**：`GET /api/v2/interface` 返回 `data: []`。

**根因**：v2.4.3 上单数端点在某些 build 上是空实现。

**修法**：取接口信息用 `/api/v2/interfaces`（复数），字段 `id/ipaddr/subnet/gateway`。

## 23. 装包版本必须和 pfSense 对齐

**症状**：装完包 `/api/v2/*` 404，或 PHP 致命错误、WebGUI 白屏。

**根因**：RESTAPI 的发布资产是按 pfSense 版本分别构建的（`pfSense-<版本>-pkg-RESTAPI.pkg`），
包里没有兼容逻辑；pfSense 升级后旧包也会失效。

**修法**：按 `references/api.md` 的版本表选资产；升级 pfSense 后重装对应版本的包。
