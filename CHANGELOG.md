# 变更记录（2027-01-02）：精简 OpenClash UCI 自动更新项与延迟启动

- `Files/etc/uci-defaults/93-buffy-openclash.sh`：`geoip_auto_update='0'`、`geoasn_auto_update='0'`（规则全走 `.mrs`，`GeoIP.dat`/`ASN.mmdb` 未引用），新增 `delay_start='10'`（避免冷启动网口未就绪）。
- `Files/etc/crontabs/root`：移除对应的 `openclash_geo.sh geoip` 与 `geoasn` 周更任务。

# 变更记录（2027-01-02）：OpenClash 全面优化（测速收敛、规则去重、接入 Facebook、正则与消噪）

## 改动

- `Files/etc/openclash/overwrite/OC_SelfHeal_AntiLeak`：
  - `proxy-providers*`：订阅刷新 `interval` `3600 → 21600`（6h），健康检查 `interval` `180 → 600`、`lazy: true`。
  - `<proxy-groups>*`：`interval` `180 → 300`、`lazy: true`（核心组 `自动选择` / `备用自动` 在覆写钩子内保持 `lazy: false` + `180`）。
- `Files/etc/openclash/custom/openclash_custom_overwrite.sh`：
  - `自动选择` 在存在「优质服务商」时改用 `use: ["优质服务商"]`（隔离「备用服务商」独享节点）。
  - 规则去重：有 `oc-cn-domain` 时跳过重复的 `RULE-SET,China,real-ip`，并将 `nameserver-policy` 的 `geosite:cn,private,apple-cn` 拆分为 `rule-set:oc-cn-domain` + `geosite:private,apple-cn`。
  - 补接已定义但未引用的 `RULE-SET,Facebook,社交平台` 与 `RULE-SET,FacebookIP,社交平台,no-resolve`。
  - 修正节点过滤正则：占位符 `5x` 改为倍率正则 `(?:[2-9]|[1-9]\d)(?:\.\d+)?[x×倍]`，`马其它 → 马耳他`，`FilterOT` 中 `|台|新|日| → |台|新加坡|日|`（防误排新西兰）。
  - 关闭 Mihomo 内置 `ntp`（由 OpenWrt `sysntpd` 统一校时）。
  - `github.com` 规则源 `rule-providers` 补上 `proxy: 默认代理`（`oc-cn-domain` 维持 jsDelivr 直连）。
  - `sniffer.skip-domain` 补齐 `+.tailscale.com` / `.io` / `.net`。
- `Files/etc/uci-defaults/93-buffy-openclash.sh`：旁路由默认置 `intranet_allowed='0'`，消除无 WAN 区域时的启动告警。
- `Tests/test_openclash_overwrite_module.py`：同步更新 `OC_SelfHeal_AntiLeak` 新阈值断言。

## 实测（2027-01-02，旁路由 192.168.1.2）

- Mihomo 启动解析耗时：`5999ms → 1922ms`（快约 3.1×）；`VmRSS`：`144.6 MB → 117.2 MB`。
- `rule-providers`：39/40 `github.com` 规则源已配置 `proxy: 默认代理`；`Facebook` / `FacebookIP` 规则已生效；启动日志不再出现 `Only Intranet Allowed` 告警。
- 实测分流与防泄漏：`whoami.akamai.net` → `172.253.0.26`（fake-ip `198.18.1.226`）、`browserleaks.com` 无真实 IP 泄漏、`google 204` `0.54s`、`myip.ipip.net` 广西移动直连 `0.13s`。

# 变更记录（2027-01-02）：修复 DNS 泄漏、规则集误判与代理节点 DoH 解析

**背景**：对主路由（`192.168.1.1`，Cudy WR3600H）与旁路由（`192.168.1.2`，OpenClash）进行分流与 DNS 泄漏全面排查，定位到规则集污染、海外 Apple 域名国内解析、`docker.io` 绕过代理及节点解析走明文 UDP 等问题（对应提交 `a27b920`）。

## 改动

- `Files/etc/openclash/custom/openclash_custom_domain_dns_policy.list`：
  - 新增 `+.whoami.akamai.net,+.browserleaks.com,+.docker.io,cbsnewshd-lh.akamaihd.net,f24hls-i.akamaihd.net,blzddist1-a.akamaihd.net` 强制走经代理的境外 DoH（`dns.cloudflare.com` / `dns.google`），覆盖 `666OS/China.mrs`、`oc-cn-domain.mrs`、`geosite:cn` 的误收条目。
  - 将 `"geosite:cn,private,apple"` 改为 `"geosite:cn,private,apple-cn"`，仅 Apple 中国域名走国内 DoH，海外 Apple 域名（`apple.com`/`icloud.com` 等）跟随「苹果服务」代理策略走境外 DoH。
- `Files/etc/openclash/custom/openclash_custom_overwrite.sh`：
  - 将上述误收域名及 `docker.io` 置顶写入 `dns.fake-ip-filter`（`fake-ip`）与 `rules`（`默认代理`），并在遍历旧条目时过滤 `+.docker.io` / `DOMAIN-SUFFIX,docker.io,real-ip`（确保「主路由默认网关 + `198.18.0.0/16` 静态路由」架构下全内网设备访问 `docker.io` 均走代理）。
  - 将 `dns.proxy-server-nameserver` 由明文 UDP `119.29.29.29`/`223.5.5.5` 升级为加密国内 DoH（`https://223.5.5.5/dns-query`、`https://1.12.12.12/dns-query`）。

## 实机协同改动（主路由 192.168.1.1，不在本仓库）

- DHCP 清空备选 DNS `dns2`（此前为 `192.168.1.1`，客户端并发/超时时会直接请求广西移动 DNS 造成泄漏），仅下发 `dns1 = 192.168.1.2`。
- 关闭 LAN IPv6 中继（`cbid.network.lan.ipv6 = 0`），消除 IPv6 RDNSS/DHCPv6 DNS 泄漏及绕过旁路由风险。

## 实测（2027-01-02，旁路由 192.168.1.2 & 客户端 HP-G42）

- `whoami.akamai.net`：改前返回移动 DNS `111.12.63.3`；改后 Mihomo 解析返回 `172.253.2.28`，客户端返回 `198.18.1.226`（fake-ip）。
- `browserleaks.com/ip`：改前直连暴露真实宽带 IP `117.181.17.80`；改后返回 `198.18.1.225` → 代理出口 `172.197.162.76`。
- `index.docker.io`：改前为真实 AWS IP（默认网关为主路由的设备会绕过代理）；改后返回 `198.18.1.227`（fake-ip）。
- `apple.com` / `icloud.com` 走 fake-ip + 境外 DoH；`www.apple.com.cn` 保持国内 CDN 直连（`120.240.79.66`）。
- 国内直连：`myip.ipip.net` 返回广西移动 `117.181.17.97`（0.12s），`baidu.com` 200（0.096s）；国外代理：`api.ipify.org` `172.197.162.76`，`google.com/generate_204` 204（0.78s）。
- `health_check.sh`：16/16 全部 `[OK]`；`auto_upgrade.keep_config` 已改回 `'0'`（随新 CI 固件恢复默认 `sysupgrade -n`）。

# 变更记录（2026-12-31）：移除「美国优先」组，策略组首选对齐实机当前选择

**变更**：删除覆写钩子注入的 fallback 组「美国优先」（此前为 `默认代理` 首项）及其所有引用；各 select 策略组的默认首选项改为与 192.168.1.2 实机当前选择一致。实机上「美国优先」已不是选中项（`默认代理` 手动选的是 `自动选择`），该组只多出一次 fallback 测速/切换。

## 改动

- `Files/etc/openclash/custom/openclash_custom_overwrite.sh`：整段删除「美国优先」注入（fallback 组创建、`默认代理` 首项指向它、备用策略把它追加为最后兜底成员）；`默认代理.proxies` 固定为 `[自动选择] + 原成员 + [直接连接]`（不再重复追加 `自动选择`）。备用策略段原先只固定「微软服务」，改为首选表 `%w[微软服务 人工智能 谷歌服务 苹果服务 社交平台]` → 首项固定 `备用策略`（组内没有该选项时跳过，换机场/无备用服务商不报错）。仍然不写 `default-selected`（26.11.19 国内流量被劫持事故的回归防线有效）。
- `Scripts/verify_flash.py`：`proxy-groups.default-auto` 改为要求首项 `自动选择` 且不存在「美国优先」组。
- `Tests/test_openclash_overwrite.py`：断言改为 `默认代理.proxies == [自动选择, 香港策略, 美国策略, 直接连接]`、无「美国优先」；备用服务商用例新增 人工智能/谷歌服务/苹果服务/社交平台/油管视频 组，断言前五组首项为 `备用策略`、不在表里的 `油管视频` 保持 `默认代理`。

实机当前选择对齐（`/proxies` → `now`）：默认代理→自动选择；微软服务/人工智能/谷歌服务/苹果服务/社交平台→备用策略；国内流量/抖快书定位→直接连接；新闻媒体→美国策略；货币平台→狮城策略；地区策略→各「xx自动」；其余→默认代理（与订阅原顺序一致，无需干预）。

## 实测（2026-12-31，旁路由 192.168.1.2）

- 真实订阅副本 `/etc/openclash/config/MihomoPro.yaml` 试跑新钩子（`sh hook /tmp/t.yaml`，rc=0）：54 组，`HAS_US_FIRST=false`；默认代理→自动选择；微软服务/人工智能/谷歌服务/苹果服务/社交平台→备用策略；国内流量→直接连接；新闻媒体→美国策略；油管视频→默认代理。
- 安装新钩子（md5 `22538da3…` 与仓库一致，旧版备份 `openclash_custom_overwrite.sh.bak.20261231`）并 `/etc/init.d/openclash restart`：`grep -c 美国优先 /etc/openclash/MihomoPro.yaml` = 0；clash 进程在、running。
- 重启后 `/proxies` 与改前逐组比对：所有 select 组 `now` 完全不变（仅 url-test/load-balance 测速结果变化，属正常）；「美国优先」组已消失。
- 连通性：baidu 200 / 0.16s；google 204 / 1.12s；出口 16.162.220.236（香港，`自动选择` 当前选中 `[优] Hong Kong 06`）。

# 变更记录（2026-12-23）：Nikki 分流审查与 OpenClash 例外补齐

**审查结果**：分流主体正确——30+ 国内站点（baidu/taobao/qq/bilibili/jd/12306/meituan/alicdn/byteimg/qpic/hdslb 等）全部 real-ip 直连；境外（google/youtube/github/x/telegram/openai/claude/netflix/wikipedia/docker 等）全部 fake-ip → PROXY；局域网/私有保留；UDP（QUIC）经 HY2 正常（手机 Play 下载已见 `xn--ngstr-lra8j.com` UDP 下行 283KB）。

**补齐两处 OpenClash 时代的例外**（防回归）：
- Tailscale 控制面/中继：fake-ip-filter `tailscale.com/io/net` → `real-ip`，规则置顶 `DOMAIN-SUFFIX,tailscale.*,DIRECT`（直连实测可达：controlplane 302、tailscale.com/log 200；router 上 tailscaled 被 cgroup 排除本就直连）。
- `catalog.openclaw.ai` → `real-ip`（OpenClaw gateway 的 SSRF 防护拒绝 198.18.x，否则远程模型目录刷新失败；直连实测 404/0.6s）。

## 仍需注意
- 主路由当前在发 IPv6 RA（客户端有 `2409:8a5c:1403:4df9::/64`）；境外域名 AAAA 已被 mihomo 返回空，但硬编码 IPv6 / 客户端自带 DoH 仍可能绕过旁路由。建议主路由关 IPv6（与「IPv6 故意禁用防代理绕过」的既有约定一致）。
- `us_failover.sh` / `proxy_watch.sh` / `health_check.sh` 仍按 OpenClash 逻辑判断（进程名 clash、`openclash.config.enable`），对 Nikki 不生效/静默跳过，需要再适配。
- nikki `dns_nameserver='0'` 沿用 mihomo 默认 DoH（doh.pub / tls://223.5.5.5）；国内解析正常，境外域名走代理侧解析，无 DNS 泄漏。

# 变更记录（2026-12-23）：Nikki 下 Google Play 下载失败修复（fake-ip rule 模式 + 下载域名置顶 PROXY）

**现象**：旁路由切到 Nikki 后 Google Play 应用下载卡住/失败（Play 页面、登录正常）。

**根因**：`fake-ip-filter` 黑名单模式里列了 `geosite:cn`，Google Play 下载 CDN 域名 `gvt2-cn.com` 属于 geosite:cn → 被解析成国内 IP（实测 `120.233.71.235`）并按 `GEOSITE,cn,DIRECT` 直连；在「主路由当网关 + `198.18.0.0/16` 静态路由指向旁路由」架构下这类真实 IP 直连流量根本不进旁路由代理，下载卡死。OpenClash 时代同一问题已有修法（`openclash_custom_domain_dns_policy.list` + `fake-ip-filter-mode: rule`）。

## 改动

- `Files/etc/config/nikki`：`fake_ip_filter_mode='rule'`，`fake_ip_filters` 改为逐条规则：`gvt1/gvt2/gvt3`、`-cn` 变体、`googleapis.cn`、`xn--ngstr-lra8j.com`、`dl.google.com` 置顶 `fake-ip`；`lan/local`、`GEOSITE,private`、`GEOSITE,cn` 保持 `real-ip`。
- `Files/etc/nikki/mixin.yaml`：`nikki-rules` 顶部（`GEOSITE,cn,DIRECT` 之前）加同组域名走 `PROXY`。
- `Tests/test_nikki_defaults.py`：新增 fake-ip 规则顺序、mixin 规则顺序两条断言，原 `geosite:cn` 断言改为 `GEOSITE,cn,real-ip`；已用旧版文件反向验证（12 处子断言失败）。

## 实测（2026-12-23，旁路由 192.168.1.2，固件 26.12.23-17.19.17）

- 改前：`gvt2-cn.com` → `120.233.71.235`（真实国内 IP，直连）。
- 改后：`gvt2-cn.com` → `198.18.1.9`、`gvt1-cn.com` → `198.18.1.4`、`xn--ngstr-lra8j.com` → `198.18.1.3`、`dl.google.com` → `198.18.0.246`；`baidu.com`/`taobao.com` 仍返回真实国内 IP。
- mihomo `/connections`：`beacons.gvt2.com` 命中 `DomainSuffix gvt2.com → PROXY`；`dl.google.com` 透明路径下载 200 / 3.4s。
- 实机 `/etc/nikki/mixin.yaml` 与仓库文件 md5 一致（`18661ac0…`）。

# 变更记录（2026-12-23）：修 Nikki 预置资产触发占位符残留检查导致云编译失败

**现象**：2026-12-22 两仓库 QCA-ALL 云编译都在 Settings.sh 尾部失败：`ERROR: 仍有未替换的占位符残留于: ./files/etc/nikki/run/GeoIP.dat ...`，固件未产出（设备停在 12-21 的 release）。

**根因**：`fea2604`/`f8fa7e4` 在 Handles.sh 新增预置 Nikki 运行资产到 `wrt/files/etc/nikki/run/`（Geo 数据库 + Zashboard UI），Settings.sh 的残留检查 `grep -rl "@@" ./files/` 把 Geo 数据库二进制里的随机 `@@` 字节、Zashboard `index-*.js` 里的 `@@iterator` 误判为未替换占位符。

## 改动

- `Scripts/Settings.sh`：残留检查改为 `find ./files -type f -not -path './files/etc/nikki/run/*' | xargs grep -Il "@@"`——排除构建期下载的第三方运行资产目录，`-I` 跳过其余二进制；其它文本文件里的裸 `@@` 或未替换 `@@NAME@@` 仍会让构建失败。
- `Tests/test_placeholder_residual_check.py`：回归测试，覆盖「nikki 预置资产不误报」「其它二进制忽略」「文本未替换占位符仍失败」「注释裸 @@ 仍失败」；已用旧版 Settings.sh 反向验证（在两条 nikki/二进制断言上精确失败）。

## 实测（2026-12-23，本地）

- 全量单测：主路由 80 项、旁路由 131 项全过（skipped=3 为缺 ruby 的环境用例）。
- 预置文件名与 mihomo `constant/path.go` 常量一致（GeoSite.dat / GeoIP.dat / Country.mmdb / geoip.metadb / ASN.mmdb），`ui_path=ui` → `/etc/nikki/run/ui`；下载源 5 个 Geo URL 与 Zashboard zip 均返回 200。

# 变更记录（2026-12-15）：补入小米路由/米家 fake-ip 白名单

- `Files/etc/openclash/custom/openclash_custom_fake_filter.list`：新增 `+.miwifi.com`、`+.market.xiaomi.com`（国内域名，rule 模式下转 real-ip 直连）。
- `Scripts/verify_flash.py`：`required_fake` 增加上述两项。
- 说明：`catalog.openclaw.ai` 已在列表中；`push.apple.com`、`docker.io` 属境外域名，按「主路由当网关 + 198.18.0.0/16 静态路由」架构不再放入 fake-ip-filter（放了会拿真实 IP 绕过旁路由），故本仓库未添加。

# 变更记录（2026-12-10）：Telegram 域名纳入 fake-ip 白名单（修 DNS 污染导致的自签证书）

**背景**：2026-12-10 22:01 网关报 `[telegram] channel exited: ... DEPTH_ZERO_SELF_SIGNED_CERT`。排查确认：本机 OpenClash fake-ip 把 `api.telegram.org` 解析成 `198.18.0.4`，TLS 拿到自签证书，Telegram 通道只能靠「备用 API IP」兜底恢复；19:49–20:00 还有一段 `UND_ERR_CONNECT_TIMEOUT` 退避。

## 改动

- `Files/etc/openclash/custom/openclash_custom_fake_filter.list`：新增 `+.telegram.org`、`+.t.me`、`+.telegram.me`、`+.telegram-cdn.org`、`+.cdn-telegram.org`。
- `Files/etc/openclash/custom/openclash_custom_overwrite.sh`：新增 ruby 注入，把上述域名补进 `dns.fake-ip-filter`（与 Tailscale 段同款双保险）。
- `Scripts/verify_flash.py`：`required_fake` 增加 `+.telegram.org`。

## 只修解析，不改路由

Telegram 目标 IP 在境外，仍按规则集走代理；未加 `DIRECT` 规则。

## 实机验证（旁路由 192.168.1.2）

- 修复后 `api.telegram.org` → `149.154.166.110`、`telegram.org`/`t.me` → `149.154.167.99`
- HTTPS 全部 `ssl_verify_result=0`；Clash `PUT /configs?force=true` 热加载，未重启
- 网关侧 22:02 之后 0 次 `channel exited`

# 变更记录（2026-11-22）：Tailscale 切换到官方包 + LuCI 面板（有 Web 管理页）

**背景**：先前用「官方静态二进制放 /overlay + 自建 init/bootstrap + cron」方案，能用但没有 Web 面板，管理要去云端 admin。仓库其实一直在 `Packages.sh` 拉 `asvow/luci-app-tailscale`（社区面板），只是 `GENERAL.txt` 没选中。用户要面板，故切换。

**关键**：社区面板（asvow/luci-app-tailscale）原生支持 `authkey` / `advertise_routes` / `accept_dns`，刷机自动登录的子网路由自动化**可以完整保留**，不是二选一。

## 改动

- `Config/GENERAL.txt`：新增 `CONFIG_PACKAGE_tailscale=y`、`CONFIG_PACKAGE_luci-app-tailscale-community=y`、`CONFIG_PACKAGE_luci-i18n-tailscale-community-zh-cn=y`。管理页在 LuCI「系统 → Tailscale」。
- 新增 `Files/etc/config/tailscale`（面板 UCI）：`enabled=1`、`accept_dns=0`（保护 dnsmasq→OpenClash fake-ip 分流）、`list advertise_routes=192.168.1.0/24`、`option authkey=@@TAILSCALE_AUTHKEY@@`（CI 从 Secret 注入，保留刷机自动登录）。
- **删除**自建方案：`Files/etc/init.d/tailscaled`、`Files/usr/share/buffy/tailscale_bootstrap.sh`、`Files/etc/crontabs/root` 的 `*/10` bootstrap 行。
- `Files/etc/uci-defaults/92-buffy-firewall.sh`：**移除**自建的 tailscale zone + 双向 forwarding（面板/tailscaled 通过 `fw_mode=nftables` 自管防火墙，两套并存会冲突）。
- `Tests/test_side_router_firewall.sh`：用例 1~4 恢复「仅 lan」，用例 8 改为断言「不再自建 tailscale zone」。
- `README.md`：外部访问段改为面板方案，注明两套方案互斥。

## 验证

- 防火墙 37 passed / 0 failed；Python 16 项（含 secret 四层接线、nikki 出厂、overwrite）通过。
- 面板 UCI 字段对照 asvow/luci-app-tailscale 源码确认：`accept_dns=0` → `--accept-dns=false`、`advertise_routes` → `--advertise-routes=...`、`authkey` → `--authkey=...`，与自建方案参数等价。

## 注意

- 这套方案需重新构建固件才生效（当前实机仍是旧的静态二进制方案）。
- 刷机后外网访问的流程不变：authkey 自动登录 + 宣告路由，若节点无 tag 仍需管理页批准一次子网路由（tag + autoApprovers 可免，见 README）。

# 变更记录（2026-11-20）：刷机后代理栈被 nikki 抢占的修复 + nikki 国内直连补齐

**现象**：10:07 自动升级到 `26.11.20-08.17.31` 后，国内站点 TTFB 回到 1s+（淘宝 1.27s、QQ 1.13s），而前一日修好后是 0.07~0.25s。排查发现 **OpenClash 根本没在跑**：`/etc/init.d/openclash status` = inactive，日志 `Core Initial Configuration Timeout` 后自停；实际监听 9090/7890/7891/7892 的是 **nikki 的 mihomo**。

**根因**：`cf0455d` 把实机 nikki 配置作为出厂文件，`enabled='1'` 且 mixin 端口与 OpenClash 完全重叠。开机 nikki 先起占住端口，OpenClash 核心初始化超时自停。而 nikki 的订阅配置只有一条 `MATCH,PROXY`、`fake_ip_filter='0'`，于是**国内流量也全部走美国节点**。

## 改动

- `Files/etc/config/nikki`：`enabled` 1 → **0**（主代理栈是 OpenClash，两者端口重叠不能同开，注释写明切换方法）；`mixin_file_content` 0 → 1；`fake_ip_filter` 0 → 1，`fake_ip_filters` 增加 `geosite:private`、`geosite:cn`（国内域名拿真实 IP）。
- 新增 `Files/etc/nikki/mixin.yaml`：`nikki-rules` 前置本地/局域网直连 + `GEOSITE,cn,DIRECT` + `GEOIP,CN,DIRECT,no-resolve`，排在订阅的 `MATCH,PROXY` 之前。nikki 的合并逻辑是 `.rules = .nikki-rules + .rules`，已用 yq 离线合并验证规则顺序正确。
- `Files/usr/share/buffy/tailscale_bootstrap.sh`：登录态判断 `grep '"BackendState":"Running"'` → `grep -E '"BackendState":[[:space:]]*"Running"'`。实际 JSON 冒号后有空格，原模式永不匹配，导致每 10 分钟误判未登录、反复 `tailscale up`（实机日志 12:10/12:20/12:30 各一次）。

## 实测（2026-11-20，192.168.1.2）

- 停 nikki + 起 OpenClash 后：淘宝 0.09s、QQ 0.15s、B 站 0.25s、京东 0.08s；Google 0.71s、YouTube 1.24s；DNS baidu/taobao 返回真实 IP、google 返回 fake-ip；`/proxies` 国内流量 `now=直接连接`。
- nikki mixin 合并验证（不落盘）：10 条直连规则正确前置到 `MATCH,PROXY` 之前；`yq` 语法校验通过。
- Tailscale：authkey 注入成功、刷机后自动登录（新节点 `owrt-1` / 100.113.198.59），`AdvertiseRoutes=["192.168.1.0/24"]` 已宣告，LAN→tailnet ping 1.5ms；修复登录态判断后再跑 bootstrap 不再重复登录。

## 注意

- **子网路由按节点批准**：每次 `sysupgrade -n` 清空 /overlay 后重新登录会生成新节点，需在管理页重新批准一次。要免这一步，用带 tag 的 auth key + ACL `autoApprovers`（见 README「Tailscale 免批准」）。
- 切换代理栈时务必先停另一个：`/etc/init.d/nikki stop && /etc/init.d/nikki disable` 再起 OpenClash，反之亦然。

# 变更记录（2026-11-19）：补传 TAILSCALE_AUTHKEY 到可复用 workflow + 占位符接线回归测试

**现象**：`TAILSCALE_AUTHKEY` 已在 21:53 配置到仓库 Secrets（早于 22:18 的手动构建），但构建日志仍打印 `WARN: 未配置可选 Secret TAILSCALE_AUTHKEY，占位符置空` + `blanked TAILSCALE_AUTHKEY`——固件里的引导脚本拿到空密钥，刷机后 Tailscale 不会自动登录。构建本身 success，无任何报错。

**根因**：可复用 workflow 只接收**调用方显式传递**的 secret。上一次改动加了 `WRT-CORE.yml` 的 `workflow_call.secrets` 声明与 Custom Settings 步骤 env，却漏了 `QCA-ALL.yml` 调用处的 `secrets:` 映射，secret 在调用边界就丢了。

## 改动

- `.github/workflows/QCA-ALL.yml`：调用 WRT-CORE 的 `secrets:` 映射补 `TAILSCALE_AUTHKEY: ${{secrets.TAILSCALE_AUTHKEY}}`。
- 新增 `Tests/test_secret_wiring.py`：扫描 `Files/` 里所有 `@@XXX@@` 占位符，断言四层接线齐全——① 调用方 secrets 映射 ② WRT-CORE `workflow_call.secrets` 声明 ③ Custom Settings 步骤 env ④ `Settings.sh` 的 `inject_secret`。纯文本解析，无 YAML 依赖。
- 反向验证：把 caller 换回修复前版本跑该测试，精确失败在 `test_caller_passes_secret (secret='TAILSCALE_AUTHKEY')`，确认能抓到本类漏传。

## 注意

- 以后新增任何 Secret，四层都要改；只改 WRT-CORE 不改调用方＝静默失效，且构建照样成功。
- 该测试只校验接线，不校验 Secret 是否真的在仓库里配置（值读不到）；可选 Secret 未配置时置空是预期行为。

# 变更记录（2026-11-19）：CI 定时提前到 00:17，让 release 赶在 10:07 自动升级之前

**现象**：旁路由 auto_upgrade 每日 10:07 执行，但最近三天的 release 分别在 11:31 / 11:15 / 12:02（北京时间）才发布，全部晚于升级窗口——设备永远刷到前一天的固件（实机 `/etc/buffy-version` 停在 `26.11.18-10.23.39`，而当天已有 `26.11.19-11.26.04`）。这也是实机仍带着已被 revert 的 US_FIRST 逻辑、国内流量误走美国节点的原因。

**原因**：cron `0 20 * * *`（04:00 北京）只是计划时间。GitHub Actions schedule 为 best-effort，实测延迟 2h20m~5h49m（11-19 实际 09:49 才启动）；流水线自身（环境初始化 + 编译 + 发布）约 2h13m。两者叠加，从计划时刻到 release 发布的总耗时为 4h52m~8h02m：

| 日期 | 核心初始化（北京） | release 发布（北京） | 距计划 04:00 |
|---|---|---|---|
| 11-16 | 07:58 | 08:52 | 4h52m |
| 11-17 | 10:56 | 11:31 | 7h31m |
| 11-18 | 10:23 | 11:15 | 7h15m |
| 11-19 | 11:26 | 12:02 | 8h02m |

## 改动

- `.github/workflows/QCA-ALL.yml`：cron `0 20 * * *` → `17 16 * * *`（00:17 北京）。提前 4 小时，按最差 8h 总耗时约 08:00 出 release，10:07 当天即可刷入；分钟错开 :00，避开 GitHub 整点排队高峰。
- `README.md`：构建时间描述同步。
- auto_upgrade 的 10:07 保持不变（按用户决定，不加下午兜底检查）。

## 注意

- GitHub 延迟没有上限保证，极端情况仍可能错过当天窗口，此时设备顺延一天刷入。
- 历史 CHANGELOG 中「凌晨 4 点构建窗口」等描述是当时的记录，不回改。

# 变更记录（2026-11-19）：Tailscale 子网路由固化 + 国内流量误路由回归防护

**背景**：实机（192.168.1.2，当时跑的是 11-18 revert 之前构建的固件）访问国内站点普遍 TTFB 1.6~2.7s（淘宝整页 11s、QQ 4.1s、B 站 6.6s），DNS 解析 300~450ms。`/proxies` 显示「国内流量」组 `now=美国策略`——国内域名全被送到美国节点再回源（反向代理）。规则集与带宽均正常（China 110193 条、ChinaIP 9642 条已加载，国内镜像实测 8MB/s）。

根因是 `US_FIRST` 注入条件过宽：所有含「美国策略」选项的 select 组都被写 `default-selected: 美国策略`，连「国内流量」也被改写；`respect-rules: true` 下 DoH 上游同样按规则走，DNS 一起变慢。**该逻辑已由 11-18 的 `0ad3269` 整段 revert，本仓库无需再修**；实机侧已就地止血（切回「直接连接」+ 排除名单）并重启核心验证。本次只补一条回归防护，避免该注入逻辑将来被重新引入。

## 改动

- `Tests/test_openclash_overwrite.py`：新增回归断言——overwrite 脚本不得再出现 `default-selected` 注入（11-19 实机事故防护）。
- 新增 `Files/etc/init.d/tailscaled`：procd 服务（TUN 模式，`--state` 在 /overlay，崩溃自愈，启动时开 br-lan 的 UDP GRO 转发）。
- 新增 `Files/usr/share/buffy/tailscale_bootstrap.sh`：幂等补齐静态二进制（固定版本，放 /overlay，不占 squashfs）、拉起服务、按需用 `TAILSCALE_AUTHKEY` 登录并宣告 `192.168.1.0/24`；`--accept-dns=false` 不接管 DNS。
- `Files/etc/uci-defaults/92-buffy-firewall.sh`：新增 `tailscale` 区域 + `tailscale↔lan` 双向 forwarding。**区域用 `device=tailscale0` 直绑，不建 network interface**——netifd 接管会 flush 掉 tailscaled 的 100.x/32 地址，local 表缺该地址后回程包被送到主路由丢失（实机踩过，只有重启 tailscaled 才恢复）。
- `Files/etc/crontabs/root`：`*/10` 幂等执行 bootstrap（`sysupgrade -n` 会清空 /overlay）。
- `Scripts/Settings.sh` + `.github/workflows/WRT-CORE.yml`：新增可选 Secret `TAILSCALE_AUTHKEY`。
- `Tests/test_side_router_firewall.sh`：新增用例 8（tailscale 区域设备直绑、双向转发、幂等）；mock uci 补 `add` 语义。

## 实测（2026-11-19，192.168.1.2）

- 修复前→后：淘宝 11.6s→0.10s、QQ 4.13s→0.22s、B 站 6.63s→0.30s、京东 2.54s→0.09s、知乎 2.32s→0.16s；DNS 300~450ms→3~5ms。国外不受影响（Google/YouTube 200）。
- 重启 OpenClash 后复查：`/proxies` 国内流量 `now=直接连接`，tproxy（7892/7895）与 DNS 劫持规则齐全。
- 仓库版 `tailscaled` init 脚本实机重启：地址 100.78.175.43 恢复，LAN 内 ping 100.x 1.1ms；`tailscale_bootstrap.sh` 幂等（未配密钥时只提示不登录）。

## 注意

- 以后若要恢复「美国优先」类注入，必须排除国内流量 / 直接连接 / 定位类组，否则国内流量全走远端节点。
- 未配置 `TAILSCALE_AUTHKEY` 时只装不登录，需手动 `tailscale up` 网页授权一次；建议配置 Reusable + Ephemeral 密钥，刷机后免重授权。

# 变更记录（2026-11-18）：撤销 Google Play CDN 分流与默认代理美国优先

- 撤销 `80c73df`：移除 Google Play 国内下载 CDN（`gvt1-cn.com` / `gvt2-cn.com` / punycode 等价域）的 fake-ip 白名单与直连规则、`enable_custom_clash_rules` 固化/自愈、`verify_flash.py` 断言与 `test_openclash_play_cdn.py`。保留后续 11-14/11-15 的代理自愈模块、IPv4-only DNS 与美国线路兜底。
- 撤销 `d78d903` 中的「默认代理首项改美国策略」：`openclash_custom_overwrite.sh` 恢复首项为跨地区 `自动选择`，移除 `US_FIRST` 开关与 `default-selected: 美国策略` 注入。保留同提交的自愈模块、IPv4-only DNS 与 `us_failover.sh`。
- 实测取舍：用户决定回退这两项，README 同步去掉对应描述；CHANGELOG 下方的 11-12/11-14 历史条目保留原样，仅作当时改动的记录。

---

# 变更记录（2026-11-15）：美国线路失效兜底（url-test 卡死节点 / 策略组钉死节点）

**现象**：优质服务商 4 个美国节点全部 `alive=false`，但「美国自动」（url-test）的 `now` 仍停在 `[优] 🇺🇸United States 02`；`/group/美国自动/delay` 已只返回 5 个存活的 `[备]` 节点，组选中项却不更新，代理断流。另外「美国策略」是 Selector，一旦手动钉在某个单节点（实测钉在已死的 `[备] TUIC`），该节点掉线后同样不会切走。

## 改动

- 新增 `Files/usr/share/buffy/us_failover.sh`：每分钟检查一次
  - 「美国自动」：`now` 不在组延迟测试结果里 → 切到存活的 `[备]` 节点（无 `[备]` 则切组内任一存活节点）；
  - 「美国策略」：`now` 是具体节点且已不在组延迟结果里 → 切回「美国自动」；
  - `mkdir` 锁防重入，日志 `/tmp/us_failover.log`。
- `Files/etc/crontabs/root` 增加 `* * * * * /usr/share/buffy/us_failover.sh`。

## 实测（2026-11-15，192.168.1.2）

- 重启核心后「美国自动」自动落到 `[备] US-Oracle-Phoenix-VMess`，2 分钟内保持稳定。
- 把「美国策略」手动钉到已死的 `[备] TUIC`，执行脚本后日志：
  `美国策略: switch [备] US-Oracle-Phoenix-TUIC -> 美国自动`，`now` 立即变回 `美国自动`。
- 本地 stub API 单测：死节点 → 存活 `[备]`，钉死节点 → `美国自动`，两条 PUT 均 204。

## 注意

- 脚本只改这两个组的选中项，不改订阅/规则；核心未运行或取不到 `dashboard_password` 时直接退出。
- 若以后新增美国相关组，需要在脚本里补 `check_group` 调用。

# 变更记录（2026-11-14）：代理自愈 + 美国优先 + 旁路由只走 IPv4

**背景**：旁路由（192.168.1.2，ImmortalWrt + OpenClash/Mihomo Meta）实测发现三处可固化的问题——节点失效后组内切换慢且全挂时直接断流；默认出口停在香港；IPv6 关闭后仍有 AAAA 绕过分流。

## 改动

| 文件 | 内容 |
|---|---|
| `Files/etc/openclash/overwrite/OC_SelfHeal_AntiLeak`（新增） | 内置覆写模块：`url-test`/`fallback`/`load-balance` 统一 `lazy: false`、`interval: 60`、`timeout: 5000`、`expected-status: 204`、`empty-fallback: DIRECT`；`proxy-providers` 刷新 `interval: 3600` + `health-check` 60s（`cp.cloudflare.com/generate_204`，`lazy: false`，`expected-status: 204`）；`dns.ipv6: false` |
| `Files/etc/uci-defaults/93-buffy-openclash.sh` | `ipv6_enable=0`、`ipv6_dns=0`、`append_wan_dns=0`、`append_default_dns=0`、`enable_redirect_dns=1`、`store_fakeip=1`；幂等登记上述模块（`enable=1`，`order=现有最大+1`，`config=all`） |
| `Files/etc/config/dhcp` | `filter_aaaa '1'`（与 `ipv6_dns=0` 一致，AAAA 直接丢弃） |
| `Files/etc/openclash/custom/openclash_custom_overwrite.sh` | `默认代理` 首项改为 `美国策略`，并对所有含 `美国策略` 的 `select` 组写 `default-selected: 美国策略`；`US_FIRST=0` 可回退为 `自动选择` 优先 |
| `Tests/test_openclash_overwrite_module.py`（新增） | 校验模块三段格式、YAML 段字段、uci-defaults 登记与 shell 语法 |

## 实测验证（2026-11-14，192.168.1.2）

- 模块启用后：`/proxies/香港自动` → `emptyFallback: DIRECT`、`expectedStatus: 204`；provider `interval: 3600`、`health-check.interval: 60`；重启后留存（`profile.store-selected: true`）。
- 节点故障切换：`美国自动`（url-test）候选含 4 个 `[优]` + 6 个 `[备]` 美国节点，`[备]` 节点有 `cp.cloudflare.com` 与 `google.com` 两条测速历史，优节点全挂时会在备节点中选延迟最低者。
- DNS：客户端 A 记录返回 `198.18.x.x`（fake-ip），AAAA 为空，硬编码 `@8.8.8.8` 也被劫持到 fake-ip；出口 `54.176.193.226`（US/California）。
- hook 仿真：`默认代理.proxies = [美国策略, 自动选择, 香港策略, 直接连接]`，`default-selected: 美国策略`；`新闻媒体` 同步设为美国，`国内流量` 不受影响。

## 注意

- `empty-fallback: DIRECT` 是 fail-open：全部节点失效时直连（不断网，但暴露真实出口）。要零泄漏改成 `REJECT`（断网也不直连）。
- 旁路由只走 IPv4 是有意设计；以后若启用 IPv6，需同时改 `ipv6_enable`/`ipv6_dns` 与 dnsmasq `filter_aaaa`（OpenClash 指南 §9.5）。
- 模块文件在 `sysupgrade -n` 后仍随镜像存在，UCI 登记由 `93-buffy-openclash.sh` 每次首启重建，因此不依赖 `keep_config=1`。


# 变更记录（2026-11-08）：固化 OpenClash 旁路网关兼容，保留 LAN 桥接

**背景**：OpenClash 插件设置勾选「旁路网关（旁路由）兼容」，并提示「设备没有 WLAN 时建议关闭 LAN 接口的桥接选项」。本仓库的 jdcloud_re-cs-07 无 WLAN，但按四口交换需求保留 `br-lan`，因此**只固化兼容开关，不禁用 LAN 桥接**。

## 方案

- `Files/etc/uci-defaults/93-buffy-openclash.sh`：首启写入 `bypass_gateway_compatible=1`。旁路由兼容会在 fw4 srcnat 建 `openclash_post`，对来自非本机源地址、目的非本地网络且非代理标记的转发流量做 masquerade，避免主路由/回程链路因源地址问题丢包。
- `Files/etc/config/network` **保持不变**：`br-lan` 继续桥接 `lan1/lan2/lan3/wan` 四个物理口，`lan` 仍绑定 `br-lan`，不改成 `lan1`。插件的「无 WLAN 禁用桥接」只是排障建议，不是旁路网关模式的前提条件。
- `Scripts/verify_flash.py`：运行时 UCI 断言新增 `bypass_gateway_compatible=1`，`OpenClash 关键项`抽查也显示该值；不改 `network.lan.device` 的出厂文件比对（仍是 `br-lan`）。
- `Tests/test_openclash_dns_servers.sh` 55 项、`test_openclash_auth_migration.sh` 26 项新增/覆盖该开关；全量 Python 89 项通过。

## 验证（192.168.1.2，固件 26.11.08-07.37.37）

- 设备临时开启 `bypass_gateway_compatible=1` 并重启 OpenClash：nft srcnat 出现 `jump openclash_post comment "OpenClash Bypass Gateway Compatible"`，`fib saddr type != local` 的 masquerade 规则有计数。
- 恢复 `network.lan.device=br-lan` 后，`/etc/config/network` 与 `/rom/etc/config/network` 逐字节一致；`lan1` 有 carrier，`br-lan` 持有 `192.168.1.2/24`。
- br-lan + 兼容开关组合下连续 5 次 Google 204，YouTube/GitHub/百度均 200，fake-ip 解析 `www.google.com → 198.18.0.6`，出口 `161.153.90.78`；清理了实验用 blackhole 与 `/tmp` 备份。
- 临时验证过「lan 直接绑定 lan1」也能通，但按用户要求已回滚，不作为仓库改动。

**关于自动刷机**：默认不是保留配置，而是 `keep_config=0` → `sysupgrade -n`。镜像 `Files/` 与 uci-defaults 已承载全部出厂配置，没必要保留：只有 `SAVE_CONFIG=1` 时 sysupgrade 才按 `/etc/sysupgrade.conf`、`/lib/upgrade/keep.d/*` 打包旧文件，其中 `/etc/rc.local`、`/etc/openclash/` 等被保留会覆盖新镜像逻辑。`-n` 让每次升级都从新镜像重建 `/etc`，uci-defaults 再写入 `bypass_gateway_compatible=1`；只有确需保留运行期手工改动时才设 `keep_config=1`。README 的「为什么默认不保留配置」已按此口径修正。

**生效时点**：下次 CI 构建起生效。当前设备已临时设为兼容开关开启；构建设置默认仍是 `sysupgrade -n` 不保留配置，刷机后由镜像内的 uci-defaults 写入该 UCI 选项。

---

# 变更记录（2026-11-08）：默认代理增加跨地区自动故障转移

**现象**：刷机后 `默认代理` 默认停在 `香港策略`；香港节点全挂时它不会改选其他地区，`MATCH → 兜底流量 → 默认代理` 整条链路失效，代理完全不通，必须手动切到狮城/日本/美国等策略才恢复。

## 根因

- `默认代理` 是 `type: select`，`proxies` 首项固定为 `香港策略`；select 组不会自动换成员。
- `香港策略` 也是 select，内部虽有 `香港自动`（url-test），但只在香港节点之间选；香港全挂时组内没有可用节点。
- `profile.store-selected: true` 会把手动选择写进 `cache.db`，刷机 `-n` 清空后才回到首项，所以每次不保留配置升级都会重新踩到香港。

## 方案（`Files/etc/openclash/custom/openclash_custom_overwrite.sh`）

运行配置生成后注入跨地区 `自动选择` 组，并把它设为 `默认代理` 的首项：

```yaml
- name: 自动选择
  type: url-test
  url: https://www.google.com/generate_204
  interval: 200
  tolerance: 50
  include-all: true
  filter: ^(?!.*(DIRECT|REJECT|直接连接|...))
```

- `include-all` 覆盖全部订阅节点（优质 + 备用），`url-test` 按延迟选当前最优存活节点；香港不可用时自动落到日本/新加坡/美国等，不需要手动切。
- `默认代理` 仍是 select：默认首项 `自动选择`，用户手动选具体地区时 `store-selected` 照常记住，不牺牲手动能力。
- 不用 `fallback` + 地区策略组：mihomo 的 fallback 只判断成员的 `Alive()`，而 select 组恒为 alive，实测会永远停在香港策略（本机 26.11.08 复现）。
- `verify_flash.py` 新增两项运行配置断言：`默认代理` 首项为 `自动选择`、`自动选择` 为 `url-test + include-all + filter` 且排除 `DIRECT/REJECT`；`Tests/test_verify_flash.py` 同步更新期望输出（11 行）。

## 验证（192.168.1.2，固件 26.11.08-07.37.37）

- 重启 OpenClash 后运行配置含 `自动选择`（url-test，34 个节点），`默认代理` 首项为它。
- 用 `ip route add blackhole` 阻断香港 4 个节点 IP（`hk3~hk6.oh-node.com`）模拟香港全挂：`自动选择` 从 `香港策略` 自动切到 `[优] 🇯🇵Japan 02`，Google 204 恢复，出口 `13.158.4.115`；清除 blackhole 后代理持续可用。
- `verify_flash.py` 运行时检查 11 项全部 PASS；`/rom` 比对仅 `openclash_custom_overwrite.sh` 一项差异，原因是设备仍运行旧固件、脚本为本次临时部署，刷入新固件后一致。

**生效时点**：下次 CI 构建起生效。已刷机设备可把新脚本放到 `/etc/openclash/custom/openclash_custom_overwrite.sh` 并重启 OpenClash，或在面板里把 `默认代理` 手动切到任意可用地区应急。

---

# 变更记录（2026-11-07）：修复刷机后代理不可用（订阅域名解析死锁）

**现象**：路由器自动升级到 `26.11.07-08.05.59`（`sysupgrade -n` 清空配置与 `proxy_provider` 缓存）后，OpenClash 所有 provider 拉取 `EOF`、节点为空，国内直连正常：

```
[Provider] 优质服务商 pull error: Get "https://m1.tohno-0.top/...": EOF
[Provider] 备用服务商 pull error: Get "https://sub.reason195.de5.net/...": EOF
[Provider] Google pull error: Get "https://github.com/666OS/rules/raw/...": EOF
```

## 根因

1. 机场订阅域名（`m1.tohno-0.top` / `sub.reason195.de5.net`）不在 `fake-ip-filter` → 解析成 `198.18.x.x`；
2. `proxy-providers` 用 `proxy: DIRECT` 拉取 → 直连 fake-ip 必然 EOF；
3. `-n` 清空 `proxy_provider` 缓存，首启必须重新拉取 → 节点为空；
4. 即便域名在 `fake-ip-filter`（github/jsdelivr），解析仍走 `nameserver`（境外 DoH，`respect-rules` 下经代理出口）→ 代理没起来时同样解析不了。

形成闭环死锁：**拉不到订阅 → 代理起不来 → 无法用代理解析 → 更拉不到订阅**。

## 一、静态列表（`Files/etc/openclash/custom/`）

- `openclash_custom_fake_filter.list`：补 `+.tohno-0.top`、`+.de5.net`（返回真实 IP），保留 `+.aisaka-taiga.com` 与 GitHub/jsdelivr 条目。
- `openclash_custom_domain_dns_policy.list`：新增订阅源/规则源条目，把 `tohno-0.top`、`de5.net`、`aisaka-taiga.com`、`github.com`、`githubusercontent.com`、`githubassets.com`、`jsdelivr.net` 指向国内 DoH（`doh.pub` / `alidns`）**直连**，与 fake-ip-filter 配套，代理未启动也能解析。

## 二、构建期自动推导（新增 `Scripts/openclash_sub_domains.py`）

- `Scripts/Handles.sh` 在注入订阅地址后，从 `MihomoPro.yaml` 的 `proxy-providers` 段提取 URL 主机名（不解析 `rules` / `rule-providers`；跳过 IP 与 `file` provider），幂等追加到上面两个列表。换机场不再需要手改两处；失败只告警、不阻断构建（静态列表兜底）。
- `Files/etc/uci-defaults/93-buffy-openclash.sh` 补充注释，说明两个列表必须成对配置。
- `Scripts/verify_flash.py`：两个列表加入 `MERGE_FILES`——构建期会在尾部追加动态域名，按「本地行按序就位」比对，避免误报固件不一致；运行配置校验新增两项，从 Clash 进程 `-f` 指向的实际 YAML 检查订阅域名在 `fake-ip-filter` 与 `nameserver-policy`（国内 DoH）中就位。`Tests/test_verify_flash.py` 同步补齐期望输出。
- `nameserver-policy` 的逗号分隔 key 已核对 mihomo `parseNameServerPolicy` 源码：无 `geosite:`/`rule-set:` 标记时按逗号拆成多条域名策略；OpenClash `yml_change.sh` 用 `merge!` 合并本列表。

## 三、验证

- 新增 `Tests/test_openclash_sub_domains.py` 6 项：静态兜底含本次机场、只提取 `proxy-providers` 主机、换机场追加、父域覆盖（`+.de5.net` 覆盖 `sub.de5.net`）、二次运行为幂等、无订阅段/缺文件不致命。
- 相关 Python 44 项（含 verify_flash / overwrite）与 shell 79 项（dns_servers 54 + auth 25）全部通过；`bash -n` / `sh -n` / `py_compile` 通过。
- 既有 `Tests/test_buffy_credentials_init.sh` 在本机 7 项失败（沙箱 mock 脚本无可执行的 `rc.common`，rc=126），与本次改动无关；`test_upgrade_firmware.py` 因本机缺 `paramiko` 无法加载。
- **未做实机验证**：本次改动只在仓库内做静态与单元测试，尚未构建固件刷机复测。刷机后应确认 `proxy_provider` 缓存重新生成、`[Provider]` 无 `EOF`、出口正常。

**生效时点**：下次 CI 构建起生效。已刷机的设备需等新 release，或临时手工把上述域名加入路由器 `/etc/openclash/custom/` 的两个列表并重启 OpenClash。

> 换机场时若既未重新构建、又需临时救急：把新订阅域名按 `+.域名` 追加到两个列表，重启 OpenClash 即可。

# 变更记录（2026-11-07）：基础软件包同步到 ImmortalWrt 官方最新快照

**背景**：新刷固件执行 `apk upgrade` 一次出现 29 项升级。根因是 CI 使用的 VIKINGYFY/immortalwrt `main`（f9b0ce7，2026-10-15）包定义落后于官方滚动软件源（downloads.immortalwrt.org/snapshots），不是缓存复用旧包。

## 一、同步方式（`Scripts/Sync-Packages.sh` + `Scripts/patches/immortalwrt-base-packages.patch`）

- 固定官方快照 `4765b657625ec5bbda74b44400465fe043802b30`（2026-11-05），对 13 类基础包生成可审查补丁：openssl、libjson-c、ucode、procd、libnetfilter-conntrack、jansson、libnftnl、nftables、dnsmasq、wifi-scripts、libbpf、uhttpd、uboot-tools；额外补入从 feeds 移到 core 的 libffi（新 ucode ffi 模块依赖，未强制启用）。
- `Scripts/Packages.sh` 在第三方包更新前调用同步脚本，`|| exit 1` 显式传播失败；补丁先 `git apply --check` 再应用，已完整应用时反向检查后跳过（幂等），冲突时不落盘。
- 保留 fork 定制：nftables fullcone JSON/evaluate/优化器扩展（libnftnl 同步 1.3.2 配套）、Wi-Fi 出厂默认（CN/OWRT/psk2+ccmp/12345678）与 FT/FILS 无换行哈希、dnsmasq 首启只启动 DEFAULT_INSTANCE、U-Boot 全部板型环境映射。新版 procd 已修复 early SIGHUP/ujail 问题，dnsmasq 改用官方 reload 流程，移除旧 workaround。
- 不改内核/NSS/fw4/设备 DTS，不动主路由与运行时配置；ucode ABI 变化（20230711→20261009）由整树重编消化，不混用旧目标二进制。

## 二、验证

- 同步行为与范围测试 10 项（含可执行位、来源 SHA、14 目录白名单）；全套 Python 83 项、六套 shell 189 项断言通过。
- 真实 fork 源码（Linux）应用补丁两次：168 个包文件与审查树逐字节一致、幂等、无类型告警；8 个既有可执行文件权限不变，39 个新文件可执行位与官方归档一致，审查范围外文件全部未动。
- 底层源码零模糊（--fuzz=0）补丁验证：nftables 1.1.7（含 fullcone 追加 hunk，offset 允许）、dnsmasq 2.93 全部 14 个补丁、json-c 0.19、jansson 2.15.1 通过；归档 SHA256 与配方一致。
- 局限：本机 WSL 缺 ncurses 开发库，`make defconfig` 未通过，完整固件未编译、未部署；不能声称已产出新固件。

**生效时点**：下次 CI 构建起生效；未来 fork 包目录变化导致补丁冲突时构建会明确停止，需刷新补丁。本次未改上游更新检查逻辑，官方包变化不会自动触发构建。


# 变更记录（2026-11-06）：DNS 防泄漏 + 抗 TLS 指纹 + DNS 缓存

**背景**：实机 ipleak 检测发现 DNS 泄漏——出口在境外（AWS 美西），但域名解析由国内 ISP（中国移动 `111.12.63.x`）完成，权威侧因此能看到真实的国内解析位置；流量走了代理、DNS 却没进隧道。根因是订阅自带的 DNS 段为国内 DoH（alidns/doh.pub），且 `enable_custom_dns=0` 时插件不覆写。

## 一、DNS 防泄漏（`Files/etc/uci-defaults/93-buffy-openclash.sh`）

- 新增 `enable_custom_dns=1`：由 `@dns_servers` 生成 `nameserver`，国外域名走经代理的境外 DoH（`dns.cloudflare.com` / `dns.google`）。`enable_respect_rules=1` 下这些 DoH 连接本身也经代理出口，权威侧看到的是境外解析器。
- 新增 `custom_name_policy=1` + `Files/etc/openclash/custom/openclash_custom_domain_dns_policy.list`：`geosite:cn,private,apple` 仍走国内 DoH（`doh.pub` / `alidns`）直连，保留国内 CDN 就近解析。
- 重建 `@dns_servers`：`default` 组保留国内 IP（仅用于 bootstrap 解析 DoH 主机名），`nameserver` 组为境外 DoH。

## 二、覆盖钩子（新增 `Files/etc/openclash/custom/openclash_custom_overwrite.sh`）

- OpenClash 无对应 UCI 项的两项，用官方覆盖钩子（`/etc/init.d/openclash` 每次生成配置后调用，订阅刷新后依然生效）写入：
  - `global-client-fingerprint: chrome` —— 抗 TLS 指纹识别（降低流媒体/风控触发验证码）
  - `dns.cache-size: 4096` —— DNS 缓存（`cachesize_dns` 只是布尔开关，非缓存条数）
- 通过 `ruby.sh` 的 `ruby_edit` 记录编辑，由 `YAML.overwrite_run_custom` 做锚点安全修改，不会破坏 `proxies: *N` 引用。

## 三、验证与断言

- `Scripts/verify_flash.py`：`93-buffy-openclash.sh` 的期望值加入 `enable_custom_dns=1`、`custom_name_policy=1`。
- 实机验证（2026-11-06）：ipleak DNS 解析器全部为 Amazon（US），`China Mobile` 消失；`whoami` TXT 由 `111.12.63.x`（移动）变为 Cloudflare；国内域名仍解析为真实 IP；fake-ip 正常；出口仍为 AWS 美西。删除 `cache-size`/`global-client-fingerprint` 两行后重启，钩子自动补回（幂等）。


## 四、dnsmasq 缓存（已回退）

- 曾把 `Files/etc/config/dhcp` 的 `cachesize` 改为 1000，但刷机后实测发现 **OpenClash 的 `disable_masq_cache=1` 会在看门狗（`openclash_watchdog.sh`）里把 `cachesize` 强制清零**——它要让所有 DNS 都经 clash，避免 fake-ip 映射陈旧。该改动无效，已回退为 0 并在配置里加注释说明，避免后人再改。

## 五、DNS listen 收口 + 停用空转服务

- `Files/etc/openclash/custom/openclash_custom_overwrite.sh`：新增 `dns.listen = 127.0.0.1:7874`。dnsmasq 是 `server=127.0.0.1#7874`，LAN 侧没有任何东西需要直连 7874；原来绑 `0.0.0.0` 让同网段设备能绕过 dnsmasq 直查 clash DNS。**坑**：`ruby_edit` 的值是按 Ruby 代码原样拼接（`Value[path] = 值`），含冒号的值必须自带引号（`"\"127.0.0.1:7874\""`），否则整条编辑失败且静默。
- 新增 `Files/etc/uci-defaults/95-buffy-idle-services.sh`：停用 `wpad`（本机无 WiFi 硬件）、`relayd`、`radius`、`odhcpd`（IPv6 全关）四个空转服务。
- 实机验证（2026-11-06）：`netstat` 显示 `127.0.0.1:7874`；LAN 侧连 7874 被拒（ConnectionRefused），53 正常；`nslookup` 正常；`/etc/rc.d` 无残留、进程已退出。


# 变更记录（2026-11-05）：主路由形态改旁路由（不拨号、不发 DHCP，只做代理网关）

**诉求**：新分支 `feat/side-router-optimization` 把固件从主路由改成旁路由，仍由 OpenClash 接管代理。本机 `192.168.1.2`、主路由 `192.168.1.1`；`.2` 原先静态绑给 `WR3600H-4597`，该设备已停用，绑定随之删除。客户端接管方式选定为「本机停用 DHCP，需要走代理的设备手动把网关+DNS 指到 192.168.1.2」。

## 一、网络与 DHCP

- `Files/etc/config/network`：`lan` 由 `192.168.1.1` 改 `192.168.1.2/24` 并补 `gateway 192.168.1.1`。旁路由没有 PPPoE、不会下发动态默认路由，**gateway 漏写＝刷机后本机无出口，LuCI 连不上也刷不回去**。删除 `wan`(pppoe)/`wan6`(dhcpv6)/`modem` 三个接口；`lan` 另配 `dns 192.168.1.1 + 223.5.5.5`，让本机自身解析不经过 dnsmasq→clash 那条链（首启拉订阅、acme 签发都发生在 OpenClash 就绪之前）。原 `wan` 物理口并入 `br-lan`，4 个口全是交换口，上行线插哪个口都行。去掉 `ip6assign`：无 PD 可派，IPv6 的 RA 与默认路由由主路由下发。
- `Files/etc/config/dhcp`：`dhcp lan` 从「DHCP server + ra hybrid」改为 `dhcpv4/ra/dhcpv6/ndp` 全部 `disabled`。**不能写成 `ignore '1'`** —— 那会把 dnsmasq 整个从 br-lan 摘掉，客户端就无法把 DNS 指向 `192.168.1.2` 走 fake-ip，接管链路当场断。`authoritative` 1→0：本机不再是子网 DHCP 权威，留着会让 dnsmasq 对经主路由取址的设备名直接回 NXDOMAIN。删掉 `dhcp wan`/`dhcp wan6` 两段与 `WR3600H-4597` 的 host 绑定；其余 host 保留，只当 `.lan` 名字解析记录用。

## 二、防火墙与内核参数

- `Files/etc/uci-defaults/92-buffy-firewall.sh`：清除 `wan` 区域与 `src='wan'` / `dest='wan'` 的 `Allow-WAN-*-v6`、端口转发类规则。network 里已无 `wan/wan6`，而防火墙包默认生成的 wan 区域仍写着 `network 'wan wan6'`，这种悬空引用会让 fw4 拒绝加载整张表——**连 `lan` 转发一起失效，表现为客户端全断且日志无显式报错**。保留硬件流卸载：旁路由是同口进出转发，没有 flowtable 时每一包都要过完整 ruleset，吞吐直接掉一个数量级。删除匿名段会使其余段前移，故按「删一段就从头重扫」实现，上限 32 轮防 uci 异常时空转（不是配置规模上限——10 条 `src='wan'` 规则的用例已验证能扫干净）。
- `Files/etc/sysctl.d/zz-network-optimizations.conf`：补 `ip_forward=1`、`ipv6.conf.all.forwarding=1`、`rp_filter=0`（`all` 与 `default` 都写，`default` 会拷给之后新出现的接口）。`rp_filter` 是旁路由最常见的「看着一切正常实际不通」根因：客户端流量从 br-lan 进、又从同一个 br-lan 出，严格反向路径过滤会按非对称路径丢包。

## 三、随之失效的下游项

- DDNS 整体**删除**（先按「停用」实现，复查时确认旁路由永远取不到公网地址、留着只会每天失败重试刷日志，故直接移除）：删 `Files/etc/config/ddns`，`Config/GENERAL.txt` 摘掉 `ddns-scripts` / `ddns-scripts-duckdns` / `luci-app-ddns` / `luci-i18n-ddns-zh-cn` 四个包。
  - **acme 与 `DDNS_TOKEN` 曾计划保留**：理由是 DNS-01 只写 `_acme-challenge` 的 TXT 记录、不依赖域名的 A/AAAA，证书签发续期看似能独立成立。后续按「旁路由不需要对外域名服务」推翻，连同证书链一起移除——见第八节。
  - `openclash_custom_fake_filter.list` 里的 `+.duckdns.org` 当时正是为 acme 直连 DuckDNS API 而保留，第八节随证书一并删除；`rc.local` 与 `93-buffy-openclash.sh` 的注释也先改成了「acme(DuckDNS API)」，第八节再收回。
  - 连带清理：`health_check.sh` 去掉「DDNS 域名可解析」检测（第 2 节只剩 LE 证书）、`verify_flash.py` 去掉 `uci show ddns` 抽查、`crontabs/root` 体检注释、`lib-buffy.sh` 的 `DOMAIN` 语义改为「证书域名」、`91-buffy-uhttpd.sh` 注释。`README.md` 补外部访问的前置条件：本固件不再维护解析，要么主路由/别处把记录指到入口地址再配 IPv4 转发或 IPv6 入站放行。
- UPnP 整体**删除**：先按「停用」实现（`enabled='0'`），确认它是负资产后连包一起摘——本机不是 NAT 边缘设备，映射对入向流量无效，却仍会在 LAN 上应答 SSDP 跟主路由抢当 IGD（客户端一旦选中本机，PT/下载软件的端口映射静默失效）；且没有 wan 接口时 `ext_ifname` 推导不出出口设备，miniupnpd 本身也可能起不来。删 `Files/etc/config/upnpd`，`Config/GENERAL.txt` 去掉 `luci-app-upnp`。UPnP 请回主路由开。
- FullCone **删除**：`Config/GENERAL.txt` 摘掉 `luci-app-fullconenat-sonic` / `luci-i18n-fullconenat-sonic-zh-cn` / `kmod-nft-fullcone`，`92-buffy-firewall.sh` 的 `fullcone6` 由「置 1」改为**只删不写**。旁路由不做 NAT，fullcone 没有作用对象；那行 `uci delete` 保留不是多余——`--keep-config` 升级会把旧镜像写下的 `fullcone6='1'` 带过来，而模块已不在，fw4 会去引用不存在的 nft fullcone 表达式。`verify_flash.py` 的 92 检查相应改成断言「`fullcone6` 必须为空」，`Tests/test_side_router_firewall.sh` 新增用例 7 专门锁这条清理逻辑。
- 保留未动的重复栈：`luci-app-homeproxy` / `luci-app-nikki` / `sing-box`（含 `HP_ADDRESS`/`HP_UUID`/`SINGBOX_SS_PASSWORD`）与 filebrowser、diskmanager、partexp、ksmbd、ttyd、vnstat2 等个人功能包按决定不删。多套代理同开会互相抢转发和 DNS，只用 OpenClash 时别启用另外两套。
- `Files/etc/uci-defaults/90-buffy-dropbear.sh`、`91-buffy-uhttpd.sh`：只改注释（不再声称「经 WAN(IPv6) SSH」「http://192.168.1.1 访问」），行为不变。

## 四、工具、体检与 CI 默认值

- `Scripts/upgrade_firmware.py`、`Scripts/verify_flash.py`：`--host` / `ROUTER_HOST` 默认 `192.168.1.1` → `192.168.1.2`，否则一键刷机/校验会连到主路由。
- `.github/workflows/QCA-ALL.yml`：`WRT_IP` 192.168.1.1 → 192.168.1.2（该值进 `config_generate` 的默认地址与 release 正文「登录地址」）。
- `Scripts/Settings.sh`：`PPPOE_USERNAME`/`PPPOE_PASSWORD` 由必需 secret 降为可选（`inject_secret ... 0`）。network 里已无 `@@PPPOE_*@@` 占位符，仍按必需校验会在旧 secret 未清理时凭空卡住构建。
- `Files/usr/share/buffy/health_check.sh`：第 1 节改为出口连通性，删掉 `pppoe-wan/wan6` 的 IPv6 源地址探测，改成观测 v6 默认路由、缺失只 `warn`；第 4 节断言整体替换为旁路由转发链路：fw4 表已加载、无 `wan` 区域残留、`lan` forward=ACCEPT、`ip_forward=1`、`rp_filter=0`。（第 2 节的 DDNS 域名检测随包移除一并删掉，见第三节。）
- `Scripts/verify_flash.py`：92-buffy-firewall 检查项同步（`wan forward=DROP` + 两条 v6 放行 → `lan forward=ACCEPT` + wan 区域/规则残留为 0）；`RUNTIME_CHECKS` 新增「旁路由转发就位」，`dnsmasq 关键项` 补 `authoritative`。
- `README.md`：新增「旁路由形态说明」表（含 IPv6 不走本机这条已知限制：本机不发 RA，且内核在 `forwarding=1` 时不采纳 RA，所以客户端 IPv6 由主路由直接下发、不经本机也不走代理）。

## 五、release 分支隔离（旁路由不再被主路由镜像自动覆盖）

**问题**：`auto_upgrade.sh` 里 `TAG_PREFIX` 写死 `IPQ60XX-WIFI-NO-VIKINGYFY-main-`，而 tag 中的 `main` 是**上游 immortalwrt 的源码分支**（`QCA-ALL.yml` 的 `WRT_BRANCH`，被 `WRT-CORE.yml:133` 用来 clone 源码），与本仓库分支毫无关系。仓库出现旁路由分支后，两种角色互斥的镜像落在同一个 tag 命名空间里——cron 会把旁路由自动刷回 main 产出的主路由版本（`192.168.1.2`、DHCP 关闭、wan 并网桥被整体还原），而且无人值守、日志里看不出异常。

- `.github/workflows/QCA-ALL.yml`：「Get Last Built Commit」的 `LAST_TAG` grep 也加上 `$WRT_REF`（净化方式与 WRT-CORE 逐字一致）。这一步原先只按 `^IPQ60XX-WIFI-NO-VIKINGYFY-main-` 全局取最新 release，读的是**别的分支**的构建哈希——旁路由分支会判成「上游无更新」而直接跳过编译，于是永远产不出本分支的 release，设备端就长期停在「没有属于本分支的 release」。分支无 release 时该步取空值、按「有更新」处理，首次构建不会死锁。
- `.github/workflows/WRT-CORE.yml`：Initialization Values 新增 `WRT_REF=${GITHUB_REF_NAME//\//-}`（`/`→`-`，保证 tag 与 release 下载 URL 的段内不含斜杠）；`tag_name` 变为 `$WRT_CONFIG-$WRT_INFO-$WRT_BRANCH-$WRT_REF-$WRT_DATE`；`PREV_TAG` 的 grep 前缀同步加上 `$WRT_REF`（否则变更日志会跨分支算提交范围）；release 正文加「CI 分支」一行。
- `Scripts/Settings.sh`：`/etc/buffy-version` 的拼装同步加 `$WRT_REF`。它与 `tag_name` 必须逐字一致——不一致时设备剥日期得到的前缀匹配不到任何 release，自动升级会静默停在"没有属于本分支的版本"。
- `Files/usr/share/buffy/auto_upgrade.sh`：删掉写死的 `TAG_PREFIX`，改为运行时从 `/etc/buffy-version` 剥尾部日期推导。CI 分支名自身含 `-`，所以只能按日期格式剥尾、不能按段数截取；且**必须保留日期前那个横杠**，否则 `SUFFIX=${TAG#"$TAG_PREFIX"}` 会多带一个 `-`，资产名拼成 `…sysupgrade--26.11.05-….bin`。
  - 标识缺失/格式不符 → 跳过刷机 + 每 boot 告警一次（`/tmp/.auto_upgrade_noprefix` 节流）。删掉了原来「无标识就把最新版本记为基线、不刷机」的兜底：那条路径等于承认"任何分支都能刷"，与本次改动的目的相反，也让 `--keep-config` 场景下的基线可能被写成别的分支的 tag。
  - 「atom 里没有本分支的 release」由 `fail()` 改成 `log + exit 0`：新分支第一天必然没有 release，走 `fail()` 会每天推一条告警，把真正的下载/校验失败淹没掉。
- `Scripts/upgrade_firmware.py`：新增 `running_prefix()`；连上路由器并校验 `board_name` 后按本机前缀选版，候选不属于本分支时自动改选同分支 release（并重新取 digest）。读不到有效标识且未显式 `--tag` → 拒绝自动选版、退出码 2。显式 `--tag` 跨分支**放行但打印警告**——主路由转旁路由的那一次刷机正需要它，一刀切会让改造本身刷不进去。

## 六、测试

- `Tests/test_auto_upgrade.sh`：**25 → 41 passed**。新增用例 8–11：旁路由机器忽略排在最前的 main release（朴素取首条就会刷错分支）、主路由机器忽略旁路由 release、本分支无 release 时 `exit 0` 不告警、标识结尾非日期则跳过；用例 3 的语义由「旧固件兜底记基线」改为「无标识跳过刷机 + 按 boot 节流告警」。
  - fixture 踩到一个坑：`set_atom` 起初把 `<id>` 与 `<title>` 挤在同一行，而被测脚本用 `sed 's#.*<id>…</id>#\1#p'` **只替换匹配段并保留行尾**，于是提取出的 tag 带上 `<title>…</title></entry>` 尾巴，前缀比较与资产名全部错位。真实 atom 的 `<id>` 独占一行，测试必须照此生成。另：断言里不能写 `/etc/buffy-version` 这类字面路径——`rewrite()` 会把脚本内所有绝对路径重写到沙箱，日志里读到的是沙箱路径。
- `Tests/test_upgrade_firmware.py`：**28 → 35 passed**。加 `RunningPrefixTest`（旧格式、含 `-` 的新分支名、无日期、空/None、尾部换行）与 `BranchIsolationTest`（自动改选同分支资产、无标识拒绝自动选版 rc=2、`--tag` 跨分支放行且有警告）。既有 `test_aborts_on_router_side_sha256_mismatch` 的 `ssh_run` mock 序列必须插一位——main() 多了一次 `/etc/buffy-version` 读取，否则后续 df/sha256 全部错位。
- `Tests/test_side_router_firewall.sh`：**32 passed / 0 failed**。
- 汇总：5 个 shell 套件 **134 passed / 0 failed**（41 + 18 + 18 + 25 + 32），Python **35 passed**。
- `sh -n` 通过 `92-buffy-firewall.sh`、`health_check.sh`；`python -m py_compile` 通过 `verify_flash.py`；改动的 UCI 配置（`network`/`dhcp`）行格式校验通过，`Files/` 里 `@@DDNS_TOKEN@@` 仅剩 `etc/config/acme` 一处引用（证书仍需要），`@@PPPOE_*@@` 随接口一起消失。
- **未做实机验证**：`gateway` 写死、`wan` 口并入网桥、fw4 悬空引用清除这三项只有真机刷入才能确认。首次刷机请保证有串口或 U-Boot 恢复路径，并先把主路由侧 `WR3600H-4597` 的残留租约释放掉，避免 `.2` 短时冲突。
- **未过构建验证**：包裁剪只做了静态核对——`Scripts/Packages.sh` 仅替换 feed 源，装什么完全由 `Config/*.txt` 决定；`Handles.sh` 的 homeproxy 资源预置块自带 `[ -n "$HP_DIR" ]` 判断，不动它也不会因缺包报错。摘掉的三个包都是应用/kmod、没有被别的东西 `depends`，但 kconfig 是否干净仍要等 CI 实跑一次。
- **同仓库双分支遗留的两个坑**（最终靠拆独立仓库解决，见第七节）：GitHub 的 schedule 只在默认分支运行，`feat/*` 分支不会每日自动构建；`Auto-Clean.yml` 的 `releases_keep_latest: 5` 是全局保留数、不区分分支，两个分支都发布时 5 条很快被其中一个占满，另一个分支的 release 会连 tag 一起删掉，设备端从此找不到同分支版本。


## 七、拆分为独立仓库（旁路由专用）

**决定**：不再让主路由与旁路由共用一个仓库、一套 release 命名空间。旁路由内容作为 `main` 推入新仓库 `reason195/VIKINGYFY-OpenWRT-CI-SideRouter`（public）。

- 为什么必须 public：`auto_upgrade.sh` 拉 `releases.atom` 是**免认证**的（脚本注释里写明是为避开匿名 API 60 次/小时的限流）。私有仓库该 URL 需要登录，设备端会直接找不到 release，自动升级整条链路失效。
- 代码侧只有两处硬编码要改：`Files/usr/share/buffy/auto_upgrade.sh` 的 `REPO`、`Scripts/upgrade_firmware.py` 的 `DEFAULT_REPO`。其余引用都走 `GITHUB_REPOSITORY`/相对路径自动适配；`Config/` 文件名与 tag 前缀不变，所以 `/etc/buffy-version`、资产名推导整条链路无需调整。
- 第五节的 `$WRT_REF` 分支隔离**保留**：新仓库默认分支是 `main`，tag 变成 `…-VIKINGYFY-main-main-<日期>`，设备端前缀推导照常成立；日后在本仓库内再开角色分支时它仍然有效。
- 分库同时消除上面两个坑：schedule 跑在本仓库默认分支，清理配额也只统计本仓库的 release。
- 必须手动做的一件事：GitHub API 读不到已有 secret 的**值**，跨仓库无法搬运。新仓库要重配 `ROUTER_ROOT_PASSWORD` / `DDNS_TOKEN` / `HP_ADDRESS` / `HP_UUID` / `MAIN_AIRPORT_SUB` / `BACKUP_AIRPORT_SUB`（缺任一即终止构建）；`TELEGRAM_*`、`SINGBOX_SS_PASSWORD`、`PPPOE_*` 可选。（写这条时 DDNS 还在；第八节把 `DDNS_TOKEN` 也删了，**配新仓库请以下面的最终清单为准**。）
- 长期代价：`Files/` 的公共 bugfix（OpenClash 认证迁移、凭据快照、fw4 悬空引用这类）现在得在两个仓库各自同步——这是用隔离换来的，没有额外成本可省。


## 八、证书链一并移除（DDNS 走后的第二步）

**诉求**：DDNS 包既然已经没了，域名不再指向本机，Let's Encrypt 证书也就失去服务对象，一起删。

- 删文件：`Files/etc/config/acme`、`Files/usr/lib/acme/client/dnsapi/dns_duckdns.sh`（vendored 的 acme.sh DuckDNS 插件，`Files/usr/lib/` 随之清空）、`Files/usr/share/buffy/cert_check.sh`、`Files/etc/openclash/custom/openclash_custom_domain_dns.list`（那两个条目 `reason195.duckdns.org` / `reason195.de5.net` 都是 DDNS 域名，功能整体失效）。
- `Config/GENERAL.txt`：摘掉 `acme` / `luci-app-acme` / `luci-i18n-acme-zh-cn`。原「中文语言包需显式声明」的注释是给嵌套 feed 里的 ddns/acme 写的，两者都走后改成通用表述。
- `Files/etc/crontabs/root`：删三行——`acme renew`(00:00)、`uhttpd restart`(00:05)、`cert_check.sh`(00:20)。那条 `uhttpd restart` 只是为续期后换证书而存在，没有证书就不留。
- `Files/etc/rc.local`：删首启后台的 `cert_check.sh` 调用。
- `Files/usr/share/buffy/lib-buffy.sh`：`DOMAIN`、`LEAF`、`cert_expires_within()` 一并删除——cert_check.sh 与体检第 2 节移除后它们再无任何使用者（已 grep 确认）。
- `Files/usr/share/buffy/health_check.sh`：删「Let's Encrypt 证书」整节并重编号（原 3/4/5 → 2/3/4），文件头的检查清单同步。
- `Files/etc/uci-defaults/91-buffy-uhttpd.sh`：只保留「删 `redirect_https`」，去掉为 LE 证书显式 `add_list listen_https` 的两行，443 回归软件包默认。**跳转仍必须关**：本机没有可信证书，跳过去就是 `ERR_CERT_AUTHORITY_INVALID` 且没有免告警路径。
- `Files/etc/uci-defaults/93-buffy-openclash.sh`：删 `enable_custom_domain_dns_server` / `custom_domain_dns_server`；`openclash_custom_fake_filter.list` 删 `+.duckdns.org`。
- `Scripts/Settings.sh`：删 `inject_secret "DDNS_TOKEN"`，以及执行位兜底里已不存在的 `./files/usr/lib/acme/client/dnsapi/*.sh` 路径。
- `.github/workflows/QCA-ALL.yml` / `WRT-CORE.yml`：删 `DDNS_TOKEN` 的 secrets 声明与 env 传递。
- `Scripts/verify_flash.py`：`expected` 字典去掉两个 domain_dns 键；91-buffy-uhttpd 的断言由「`redirect_https` 缺失 **且** 443 必须在 `listen_https` 里」改成只断言前者——443 现在取决于软件包默认，本仓库不该替它担保；`RUNTIME_CHECKS` 的 OpenClash grep 同步去掉两个键。

**正向副作用**：新仓库的必需 Secrets 从 6 个降到 **5 个**（`ROUTER_ROOT_PASSWORD`、`HP_ADDRESS`、`HP_UUID`、`MAIN_AIRPORT_SUB`、`BACKUP_AIRPORT_SUB`），`DDNS_TOKEN` 彻底不用配了。

**测试**：本轮触及文件的 4 个 shell 套件 **93 passed / 0 failed**（credentials 18 + export 18 + openclash 迁移 25 + side-router 防火墙 32）；`test_auto_upgrade.sh`（41）与 `test_upgrade_firmware.py`（35）对应的文件本轮未改，维持上次结果。`sh -n`/`bash -n`/`py_compile` 全通过。

**全套复跑**：169 项断言全绿（18 + 18 + 25 + 32 + 41 + 35）。


## 九、新仓库首次构建实测：FullCone 其实没被删掉

**动作**：5 个必需 Secrets 配好 → `54f76ad` 推上 `main` → 手动触发 QCA-ALL（run 42054580521），`completed success`，发布 `IPQ60XX-WIFI-NO-VIKINGYFY-main-main-26.11.05-23.27.38`。

- **release 命名链路验证通过**：拿真实 tag 复现 `auto_upgrade.sh` 第 92–123 行，前缀推导得 `IPQ60XX-WIFI-NO-VIKINGYFY-main-main-`、`SUFFIX` 剩 `26.11.05-23.27.38`、拼出的资产名与 release 里真实存在的 `qualcommax-ipq60xx-jdcloud_re-cs-07-squashfs-sysupgrade-26.11.05-23.27.38.bin` 逐字一致，`grep "^$TAG_PREFIX"` 也命中；`-main-main-` 这种重复段不影响剥日期。Python 侧 `running_prefix()` 同结果。
- **踩到一条真问题**：发布出来的 `Config-*.txt` 里 `CONFIG_PACKAGE_luci-app-fullconenat-sonic=y`、`luci-i18n-fullconenat-sonic-zh-cn=y`、`fullconenat-sonic=y` 三个全在——上一节「FullCone 已移除」只做了一半。原因不在本仓库：`GENERAL.txt` 与设备配置里确实一行都没写了，是上游 `package/emortal/luci-app-fullconenat-sonic/Makefile` 写了 `LUCI_DEFAULT:=y if PACKAGE_luci-app-firewall && (PACKAGE_firewall4 || PACKAGE_firewall)`，固件必然带 luci，`make defconfig` 就必然把它选回来。
- **修法**：`Config/GENERAL.txt` 的「删除插件」段显式置 `=n` 三行。这个路子在本仓库有现成先例——`luci-app-attendedsysupgrade`、`luci-app-wol` 同样是 default-y，用 `=n` 后 release 的 Config 里确实是 `is not set`。
- 顺带核对：ddns / acme / upnp 三条在发布 Config 里均已 `is not set`，那几个包不是 default-y，删掉 `=y` 就够了，无需补 `=n`；`kmod-nft-fullcone` 这一符号在本次发布配置里根本没出现（`fullconenat-sonic` 自带 nft 扩展），`92-buffy-firewall.sh` 只删 `fullcone6` 的兜底逻辑不受影响。
- **重建实测（run 42079298920，`completed success`，发布 `…-main-main-26.11.06-01.58.53`）**：新 Config 资产里变成 `# CONFIG_PACKAGE_luci-app-fullconenat-sonic is not set` 与 `# CONFIG_PACKAGE_fullconenat-sonic is not set`，`.manifest` 里 fullcone 关键字 0 命中，release 正文的插件列表也不再有 `luci-app-fullconenat-sonic`——`=n` 这种输入写法确实被 `make defconfig` 接受（它自己会改写成标准的 `is not set` 形式落盘），不需要换成 `# … is not set` 手写。`luci-i18n-fullconenat-sonic-zh-cn` 因父包未选中而整个符号不再出现。镜像体积仍是 98.5MB（该包只有几 KB 的 lua/js，看不出来）。
- 这一轮重建只花了约 39 分钟（首次 1h40m）：上游源码哈希未变，`Check Caches` 的 key `IPQ60XX-WIFI-NO-VIKINGYFY-<hash>` 直接命中上一轮写入的 `staging_dir` + ccache，工具链整段跳过。


## 十、实机验证（192.168.1.2 已刷入 26.11.06 构建）与三处修正

**做法**：`python Scripts/verify_flash.py --host 192.168.1.2` 跑完整一致性校验（退出码 0），再用只读 SSH 会话逐项体检旁路由设置与代理链路。设备当时 uptime 5 分钟，`/etc/buffy-version` = `IPQ60XX-WIFI-NO-VIKINGYFY-main-main-26.11.06-01.58.53`，即刚发布的那版。

**通过项**（节选，全部为实机读数）：

- `Files/` 覆盖层 26 个文件与 `/rom` 逐字节一致（`etc/shadow` 走「本地 12 行全在、镜像多 5 行包用户」的合并比对）；5 个 uci-defaults 已消费，改由运行时状态断言，全绿。
- 网络形态：`lan` static `192.168.1.2/24` + `gateway 192.168.1.1`，`network.wan`/`wan6` 不存在，`ifstatus lan` 为 up。
- DHCP/RA 四键全 `disabled`、`authoritative=0`，dnsmasq 仍在 `192.168.1.2:53` 服务——「关 DHCP 不关 DNS」这条最难平衡的路径成立。
- `ip_forward=1`、`rp_filter=0`（all 与 default 都是）、`ipv6.conf.all.forwarding=1`。
- fw4 表加载成功，`nft list table inet fw4` 里 `fullcone` 0 处、`iifname … wan` 0 处；只剩 lan 区域且 `forward=ACCEPT`；`flow_offloading`/`flow_offloading_hw` 均为 1。
- 包侧：`opkg list-installed` 已无 acme/ddns/upnp/fullcone 任何一条，`/etc/config` 与 `/rom/etc/config` 里也没有 `acme`/`ddns`/`upnpd`；crontab 无证书三行。
- OpenClash：核心在跑（7874/7890/7891/7893/9090 全监听），`rule_provider` 40 个、`proxy_provider` 2 个，GEO 四件 + `china_ip_route.ipset` 首启即就位；`enable_custom_domain_dns_server` 回落到包默认 0；控制器 `9090` 返回 `Unauthorized`（认证生效，符合预期）。
- 链路实测：`www.youtube.com` → `198.18.0.31`（fake-ip 生效）；`-x 127.0.0.1:7890` 取 gstatic 204 = `204`；本机走透明代理 = `204`；`baidu` = `200`（直连分流正常）。`boot_selfcheck: PASS`。

**修正一：`firewall.@defaults[0].fullcone` 仍在。** 上一轮只清了 `fullcone6`。实机 `uci show firewall.@defaults[0]` 显示 `fullcone='1'`，来源是 ImmortalWrt 出厂 `/etc/config/firewall`（`/rom/etc/config/firewall` 第 10 行 @defaults、第 27 行 wan 区域各一处；后者随 wan 区域一起被删）。目前无害——`fullconenat-sonic` 扩展已移出镜像，fw4 表里 fullcone 引用为 0——但它是一个指向不存在表达式的开关，`92-buffy-firewall.sh` 现在两个键一起删。测试用例 7 加断言（32 → 33 项）。

**修正二：`/etc/crontabs/root` 的体检注释仍写着「LE证书」。** 证书节第八节就删了，注释漏改；`verify_flash.py` 恰好把 crontab 的运行时原文打出来才暴露。已去掉这一项。

**修正三：README 关于 443 的说法不成立。** 原写「443 是 uhttpd 软件包默认的自签证书」，实机 `uhttpd.main` 只有 `listen_http='0.0.0.0:80' '[::]:80'`，`netstat` 里 443 根本没监听（`cert='/etc/uhttpd.crt'` 存在但未被使用）。改成：外网访问只能转 80，要 443 得自己 `add_list uhttpd.main.listen_https` 并承担自签告警。

**未决**：这台设备是在 02:50 引导进新固件的，比 release 发布（02:33:58）晚 17 分钟；`auto_upgrade.sh` 的 cron 是 `7 10 * * *`，对不上，`logread` 只有本次开机的记录（首次出现的 dropbear 登录就是本次验证的连接），所以判定是人工刷入。若并非人工操作，需要回头查自动升级链路。





## 十一、主路由侧实测（2026-11-06 晚）：接管模式与 IPv6 分流

**背景**：旁路由改造只描述了自己这一侧，主路由（Cudy WR3600H，`192.168.1.1`）怎么下发一直没进过文档。这次登录后只读侦察，发现两件事与 README 的表述不符。

- **实际是「全局接管」而不是「手动 opt-in」**：主路由 `services/dhcp` 把 `default_gateway=192.168.1.2`、`dns1=192.168.1.2`、`dns2=223.5.5.5` 下发给所有客户端。于是本机成了全网 IPv4 的单点——每天 10:07 自动刷机重启那一两分钟全家断网，且 `dns2` 兜底生效时 fake-ip 静默失效（解析走公网，代理规则只剩按 IP 匹配）。
- **IPv6 完全不经本机**：客户端的 v6 默认路由与 RDNSS 都是主路由自身（`fe80::82af:caff:fe88:4597`，ARP 确认 `192.168.1.1` 的 MAC 就是 `80:AF:CA:88:45:97`——这台 Cudy 就是原先占 `.2` 的 4597，不是鬼设备）。有 AAAA 的站点因此优先 v6 直连，出境 v6 到 Google/GitHub 受阻时表现为 TLS 握手被断；这也解释了当晚 GitHub 短暂全断时「HTTP 通、境内 TLS 通、境外 TLS EOF」的怪形状。
- **旁路侧做不成 v6 代理不是"没开开关"**：本机 `ra/dhcpv6/ndp` 是故意关掉的、lan 又是 static 拿不到 PD，客户端的 v6 报文在二层就直奔主路由，clash 看不见。要真代理 v6 需要「主路由 PD → 旁路重开 RA/DHCPv6/NDP → OpenClash `ipv6_enable=1` + fake-ip 支持 AAAA」整套联动，等于把本次改造反掉一半，风险明显大于收益。

**决定（他选的，记录以免反复讨论）**：接管模式**维持现状**；IPv6 **保持直连**；主路由的 `定时重启（每天 06:00）` 与 `自动升级（03:00–05:00 窗口）`**都保留**；UPnP 保留开启。唯一落地的写操作是 DHCP 租期 `6h → 12h`（`cbid.dhcp.lan._leasetime.tvalue/lvalue`，页面隐藏字段 `token` 原样回传 + `cbi.apply=1`，回读确认 `start/limit/default_gateway/dns1/dns2` 未被改动）。

**文档更正**：README 的「接管方式」行原写"客户端手动填网关+DNS"，与实际部署不符，已改为记录真实形态（全局接管）及其单点代价，并写明想退回 opt-in 只需改主路由 `services/dhcp` 两个字段、本固件无需改动；「IPv6」行补上 RA/RDNSS 与「境外 TLS 被断不等于代理故障」的判读。主路由配置不入库，这部分事实另存项目记忆。

**另外**：本次合并进来的 11-06 DNS 记录把本文件改坏了——5 处正文被跨段落拼接、若干旧内容碎到文件末尾，且 `2026-11-05` 那条的标题行被覆盖掉。现以 `be47f2b` 的完整正文为底重建：新记录（一~五）归位到顶部、旧历史逐行复原。损坏只波及 `CHANGELOG.md`（全仓 56 个跟踪文件扫描，其余均为合法 UTF-8）。


## 十二、`Files/etc/config/dhcp` 里的 6 条 host 绑定删除（实测它们是死配置）

**起因**：问「旁路由再存一份固定 IP 有没有意义，主路由已经绑过同样的」。查下来结论比"重复"更糟——**这些记录一条都不生效**。

- 记录本身是进了配置的：`/var/etc/dnsmasq.conf.cfg01411c` 里有 `dhcp-host=80:AF:CA:88:4A:DF,192.168.1.3,WR3600H-4ADF,infinite` 等 4+ 行。
- 但 `dhcp lan` 四键 `disabled` 后 dnsmasq 没有任何 DHCP 角色（无 `dhcp-range`），`dhcp-host=` 就不产生 DNS 记录：实机 `nslookup Z4S-2XYT.lan / OnePlus-12.lan / HP-G42.lan / WR3600H-4ADF.lan` 全 **NXDOMAIN**，连本机 hostname `OWRT` 也是；`/tmp/hosts/dhcp.cfg01411c` 只剩一行注释头（没租约可写）。
- 主路由那侧同样不解析 `.lan` 名字（`nslookup Z4S-2XYT.lan 192.168.1.1` → NXDOMAIN），所以删除没有任何"回退到主路由解析"的损失；当前全网其实没有本地主机名解析这回事。
- 原文件那句注释「只保留为 dnsmasq 的 .lan 名字解析记录」是我在第一轮改造时**没实测就写的结论**，本轮连记录带注释一起纠正。
- 真要本地域名解析，正确来源是 `/etc/ethers`（`readethers=1` 与 `expand-hosts` 都已就位，且 `/etc/ethers` 的记录与 DHCP 角色无关）；设备上的 `/etc/ethers` 目前还是软件包自带的纯注释模板。这次按"删除"处理，未引入 ethers 文件。
- 全仓检索确认没有别处依赖这批主机名（脚本/测试/`fstab` 等都无 `.lan` 名字引用），删除影响面仅此文件。

**注意**：`verify_flash.py` 是拿 `Files/` 与设备 `/rom` 逐字节比对的，所以在新固件刷上之前，它会报 `etc/config/dhcp` 不一致——这是预期中的"仓库领先于设备"，不是回归。


## 十三、刷机复验与 DNS 修复（2026-11-07）

实机版本为 `IPQ60XX-WIFI-NO-VIKINGYFY-main-main-26.11.06-20.48.49`。旁路由转发、fw4、硬件卸载、DNS 回环监听、fake-ip、凭据初始化和四项空转服务停用通过；但不能判定全部通过。

- `93-buffy-openclash.sh` 的 `uci set key value` 是无效语法，返回 255，留下四个空 `dns_servers` 段。改为单参数 `uci set "key=value"`，验证段数及每段 enabled/type/ip/group。真实 UCI 的隔离配置目录测试连续运行两次均得到正确四段；字面引号会留在值中，先前“UCI 自动剥引号”的说法混淆了 shell 去引号与 UCI 接收参数。
- Clash 实际加载的是进程 `-f /etc/openclash/MihomoPro.yaml`，不是 UCI `config_path` 指向的订阅原稿 `/etc/openclash/config/MihomoPro.yaml`。运行配置的 `dns.listen` 已是 `127.0.0.1:7874`，此前据原稿缺键推断监听覆写失败不成立。
- `ruby_edit` 能创建缺失键；失败原因是 `chrome` 未作为 Ruby 字符串传入，以及设备 Ruby `4.0.7` 的数字字面量 AST 节点 `INTEGER` 不在 OpenClash 的白名单内。改为 `'"chrome"'` 和 `'"4096".to_i'`，保留官方记录/应用流程，不修改插件白名单，也不再用 awk 插入 YAML。
- 覆写钩子使用设备自带 `ruby.sh` 和 `YAML.rb` 在隔离临时目录测试：缺键、已有键、行内 YAML 三种输入各执行两次，六次全部通过，别名引用及无关配置保持语义一致。未替换线上配置、未重启服务。
- `verify_flash.py` 新增进程实际配置检查和 `95-buffy-idle-services.sh` 运行时断言；错误或不完整的 Ruby 输出不能误判通过。当前实机退出码 1、四项差异：镜像仍保留 host 绑定、覆写脚本与本地修复不同、DNS 四空段、运行配置仍使用国内 nameserver 且缺指纹/缓存键。
- 本地回归六套 shell 共 189 项断言、三套 Python 共 73 项测试全部通过，合计 262 项；真实设备隔离验证另计。临时旧版副本负控也符合预期：两参数 UCI 写法触发 22 项失败，旧覆写钩子触发 3 项失败，均返回退出码 1；未为负控修改生产源码。语法检查与 `git diff --check` 通过。

本轮只完成本地修复及隔离验证，尚未提交、构建或部署；不能将其写成线上 DNS 泄漏已消除。设备自主升级链路也仍待另行验证。


# 变更记录（2026-11-05）：刷机默认不保留配置（sysupgrade -n）

**诉求**：下次刷机不保留配置。此前两条刷机路径（PC 端 `upgrade_firmware.py`、路由器端 cron `auto_upgrade.sh`）默认都是「保留配置」，而保留路径有个已知死结：`/etc/rc.local` 在 `/lib/upgrade/keep.d/base-files-essential` 的永久保留清单里，保留升级会让它停在旧固件版本、新版的开机钩子永远进不了运行层（2026-09-29 实证）。改成默认不保留，镜像里的 `/etc` 才真正生效。

## 一、`Scripts/upgrade_firmware.py`：`--reset` 删除，重置成默认，新增 `--keep-config`

- 同一根轴上只留一个开关：不带参数即 `sysupgrade -n`，`--keep-config` 才走保留路径。旧的 `--reset` 直接删除，误传会被 argparse 拒掉（`unrecognized arguments: --reset`）并在刷机前退出，不会静默按旧语义执行。
- 刷机确认语与 dry-run 输出都会打印实际模式；重置提示里附备份命令 `sysupgrade -b /tmp/backup.tar.gz`（脚本本身不自动备份）。

## 二、路由器端 `auto_upgrade`：出厂默认 `keep_config '0'`

- `Files/etc/config/auto_upgrade`：`keep_config` 由 `1` 改 `0`，注释写明理由与手工改回的命令。
- `Files/usr/share/buffy/auto_upgrade.sh`：判定从「`=0` 才加 `-n`」翻转为「只有 `=1` 才保留」——选项缺失、为空或任意非 1 值一律按 `-n` 处理。配置段缺失的自愈重建同步改为 `keep_config=0`，否则一次 `-n` 刷机清空 `/etc/config` 后，脚本会把旧默认 `1` 补回去，改动当场失效。
- 模式判定上移到流程早期（下载之前）并 `log "刷机模式：…"`，删除 sha256 通过后那段重复推导；原先只有真刷机才看得到模式，现在日志里每次运行都有。

## 三、测试

- `Tests/test_auto_upgrade.sh`：新增用例 7（`keep_config` 为 0／空／非 1 值 → 重置模式），用例 1 补保留模式断言，用例 6 补「重建的默认值不保留配置」断言。**25 passed / 0 failed**（原 20）。
- `Tests/test_upgrade_firmware.py`：新增 `FlashModeDefaultTest`（dry-run 默认输出 `sysupgrade -n`、`--keep-config` 去掉 `-n`、`--reset` 被拒）。**28 passed / 0 failed**（原 25）。

## 四、生效时点（重要）

- PC 端脚本改完即刻生效；路由器端 cron 用的是**设备上正在运行**的那份脚本，因此要等刷入含本改动的镜像后，cron 才按新默认走。当前实机跑 26.11.05 镜像（内置旧默认 `keep_config=1`），明天的自动升级仍是保留配置。
- 想让下一次自动升级就不保留配置，需在路由器上把运行值改掉（不涉及刷机）：`uci set auto_upgrade.@auto_upgrade[0].keep_config='0' && uci commit auto_upgrade`。
- 附注：本次会话中一次 `sysupgrade -n` 重刷已下发并重启完成（同一版本 26.11.05-08.44.17），刷机前配置备份在 `~/backups/buffy-config-26.11.05.tar.gz`（sha256 `a4f972010b67a02e5c3e5c40c7b7c74b1b579f5ba45cdd6f42bc86957ae7c32d`）。



# 变更记录（2026-10-27）：SOCKS5/HTTP(S) 认证恢复由 OpenClash 自己生成

**现象**：路由器上 OpenClash 的代理认证（`openclash.@authentication`）仍为旧版仓库脚本自造的值——`username=clash`（小写）+ 24 位十六进制口令；而 Dashboard 密钥已在 2026-10-07 迁移到上游默认的 8 位随机值。两者不一致，认证信息没有回到 OpenClash 自己生成。

**根因**：上游 `luci-app-openclash` 的 `/etc/uci-defaults/luci-openclash` 只在 **`openclash.@authentication[0]` 完全不存在** 时才生成（`username="Clash"` + 8 位随机字母数字）。升级保留的旧 UCI 段非空，判断直接跳过 → 旧口令永久生效。Dashboard 密钥可用「值为空」判断，认证段只能用「段是否存在」判断，所以 10-07 的迁移对认证段无效。

## 一、`Files/etc/uci-defaults/93-buffy-openclash.sh`：新增认证段迁移

- 循环遍历 `@authentication[N]`，仅在 **两个特征同时命中** 时删除该段：用户名恰为 `clash`（上游默认是 `Clash`）且口令为 24 位十六进制（旧版 `rand_hex()` 产物）。用户改过名或口令的一律视为自定义值保留。
- 删除后由排在它之后的 `luci-openclash` 按上游默认逻辑重建（小写 `clash` 段删除、后续段下标前移的处理已在循环内考虑）。
- 本文件以数字开头、先于 `luci-openclash` 执行，这正是「先清旧值、让上游补生成」能成立的前提。

## 二、`Scripts/verify_flash.py`：旧值残留检测

第 2 节原有的「认证已生成且非空」校验挡不住旧值，新增一条：`username=clash` 且口令为 24 位 hex 时明确报「仍为旧版自造值，迁移未生效」，避免静默通过。

## 三、`Tests/test_openclash_auth_migration.sh`（新增）

沙箱测试：mock uci 支持 `get/set/delete/commit` 与 `@section[N]` 删除后的下标前移，直接运行真实的 93 脚本。7 个用例 25 项断言——旧值清除且无关配置保留、上游默认值不动、用户自定义口令保留、旧段与用户段共存时只删旧段且用户段完整前移、无段不凭空生成、二次执行幂等、Dashboard 密钥迁移回归。**25 passed / 0 failed**。

**影响面**：已刷旧固件的路由器在首次升级到含本改动的固件后，认证口令会由旧 24 位 hex 变为上游新生成的 8 位随机值，使用 `clash:旧口令` 配置的 SOCKS5/HTTP(S) 客户端需重新填写；新值见 `/etc/openclash-credentials.txt` 的 `api_username` / `api_password`。全新刷机路径不变（本来就由上游生成）。

# 变更记录（2026-10-25）：手动触发也执行上游更新检查（结论仅记录，仍强制编译）

**现象**：手动触发（`workflow_dispatch`）此前完全跳过上游检查直接编译，运行日志里看不到「本次构建相对上次发布的上游状态」，与定时任务的检查链路不一致。

**处理**：`QCA-ALL.yml` 的 check 任务中，`Get Upstream Commit` / `Get Last Built Commit` 两步去掉「仅定时/仅检查才执行」的 `if` 条件，所有触发方式都会获取并对比哈希；`Compare` 步骤重构为两段——先统一对比并输出「检查结果：…」（无更新 / +N 提交 / 哈希获取或解析失败按有更新），再按触发方式决定 skip：手动触发（非 `CHECK_ONLY`）保留强制编译语义，检查结论仅写入日志（`skip=false`）；定时与 `CHECK_ONLY` 行为不变（无更新则 `skip=true` 跳过编译）。已通过 `bash -n` 语法校验。

# 变更记录（2026-10-25）：release 正文改为具体设备名的单设备描述

**现象**：`WRT-CORE.yml` 的 release 正文固定写「这是个平台固件包，内含多个设备！」「请注意选择你需要的设备固件！」，但本项目仅构建一个设备（`IPQ60XX-WIFI-NO` → `jdcloud_re-cs-07`），每次发布的产物只有一套固件，描述会误导用户以为需要在多设备固件中挑选。

**处理**：`Initialization Values` 步骤新增 `WRT_DEVICE`——从 `Config/$WRT_CONFIG.txt` 的 `CONFIG_TARGET_DEVICE_*_DEVICE_*` 行提取具体设备名（与 `WRT_TARGET`/`WRT_WIFI` 同为动态推导，核心保持可复用、不硬编码设备）。正文开头改为「这是（设备名）单设备固件包！」「刷机前请确认设备型号与下方配置相符！」，信息区在 配置/平台 之后新增「设备：」一行；「全系带开源硬件加速」因「全系」隐含多设备，改为「开源硬件加速已内置」。正文其余动态字段不变。

# 变更记录（2026-10-07）：旧版 OpenClash Dashboard 密钥迁移到上游默认 8 位生成

**现象**：路由器上的 Dashboard 登录密钥仍为旧版项目脚本生成的 24 位十六进制值。虽然新脚本已交由 OpenClash 默认生成，但升级保留的旧 UCI 值非空，上游只在值为空时生成，因此不会自动切换。

**处理**：`Files/etc/uci-defaults/93-buffy-openclash.sh` 仅识别并删除旧版格式的 24 位十六进制 Dashboard 密钥；随后由排在它之后运行的 `luci-openclash` 生成默认 8 位随机字母数字密钥。其他格式的用户自定义密钥和 API 认证配置保持不变。

# 变更记录（2026-09-29 晚）：修复凭据快照开机钩子被 keep.d 静默吞掉 —— 改由 init 脚本投递

**现象**：2026-09-27 的 `3b9a389` 在 `Files/etc/rc.local` 里新增了「每次开机刷新 OpenClash 凭据快照」的调用，固件 `26.09.28-06.47.35` 也已刷入实机，但 `Scripts/verify_flash.py` 第 2 节持续报 `❌ /etc/openclash-credentials.txt: 不存在`。

**定位（2026-09-29 实证）**：改动确实进了镜像，但**投递路径被 sysupgrade 吃掉**。

- 镜像侧没问题：`verify_flash.py` 第 1 节显示 `Files/` 全部逐字节一致（含新增的 `usr/share/buffy/export_credentials.sh` 与新版 `etc/rc.local`）；release 正文的「提交变更」也列出了 `3b9a389`、`49714de`；实机 `/etc/buffy-version` = 该 tag。
- **根因**：`/etc/rc.local` 位于 `/lib/upgrade/keep.d/base-files-essential`（文件头注释 `# Essential files that will be always kept`），sysupgrade **永久保留**它。实机证据：

  | 层 | 路径 | mtime | 大小 | 含 `export_credentials` 调用 |
  |---|---|---|---|---|
  | 出厂 | `/rom/etc/rc.local` | Sep 27 13:12 | 4052 B | 有（第 64 行） |
  | 运行 | `/etc/rc.local` | **Sep 7 13:10** | 3633 B | **无** |

  `auto_upgrade` 的 `keep_config='1'` 走的正是保留路径 → 新版 rc.local 永远进不了运行层，新增的开机钩子从未执行。
- 脚本本身无缺陷：手动执行 `/usr/share/buffy/export_credentials.sh` rc=0，产出与 uci 逐项一致；重复执行 mtime 不变（幂等成立）。

**系统性结论**：`/etc/config/*` 同样在 keep.d 内，但它有补偿机制 —— uci-defaults 每次升级都重新投放并再执行一次（实证：运行时 `/etc/uci-defaults/` 已空、`/rom` 侧有全套 47 个脚本，故 `93-buffy-openclash.sh` 的选项在实机上全部生效）。**`/etc/rc.local` 没有对应补偿，是唯一会被 keep.d 静默吃掉的投递方式。**

## 一、`Files/etc/init.d/buffy-credentials`（新增）：凭据快照的正式落点

`/etc/init.d/` 不在 keep.d 内，新文件必然随固件投放。`START=99`，`start()` 调用 `/usr/share/buffy/export_credentials.sh`；`stop()` / `restart()` 沿用 `/etc/rc.common` 默认实现（已核实 `/etc/rc.common:15` 提供 `stop() { return 0; }`）。

## 二、`Files/etc/uci-defaults/94-buffy-credentials.sh`（新增）：负责 enable

`/etc/rc.d/` 同样不在 keep.d 内，sysupgrade 后 overlay 重建会丢掉 enable 软链，必须由 uci-defaults 重建（它每次升级都会重新投放并执行一次）。

- 执行 `/etc/init.d/buffy-credentials enable` —— 唯一必须成功的动作。
- **顺带立即执行一次快照**：升级路径下 `/etc/config/openclash` 被保留、密钥早已存在 → 升级后首次开机即产出快照，不必等下一次重启（这是本方案优于「挂到 `boot_selfcheck.sh`」之处：后者带 `sleep 120` 前置延迟）。
- **恒 `exit 0`**：本脚本以数字开头，按 uci-defaults 的 `ls` 字典序排在 `luci-openclash` 之前（`'9' < 'l'`），全新刷机时上游尚未生成密钥、`export_credentials.sh` 返回 1，属预期；若此时非 0 退出，会被 `/etc/init.d/boot` 的 `( . "./$file" ) && applied=...` 判为「未应用」而每次开机重试、反复刷日志。

## 三、`Files/etc/rc.local`：保留调用，但降级为全新刷机路径的兜底

- 注释重写，明确写出「本文件被 keep.d 永久保留，新增开机逻辑请放 `Files/etc/init.d/` 或用 uci-defaults」。
- 调用行**保留**：全新刷机时 uci-defaults 早于 `luci-openclash` 生成密钥，而 rc.local 由 `/etc/init.d/done`（START=95）执行、晚于全部 uci-defaults，此处必定读到已生成的值。脚本幂等，与 init 脚本重复调用无害。

## 四、`Scripts/verify_flash.py`：新增第 2 节校验项

- `SKIP_ON_ROUTER` 加入 `etc/uci-defaults/94-buffy-credentials.sh`。
- 新增 `94-buffy-credentials.sh` 检查项：`/etc/init.d/buffy-credentials` 可执行 + `/etc/rc.d/S99buffy-credentials` 软链存在（后者是「`/etc/rc.d/` 不在 keep.d」的直接体现）。
- 93 检查项中凭据文件缺失的提示文案改为指向新机制。

## 五、`Tests/test_buffy_credentials_init.sh`（新增）

沙箱回归测试：用「最小 rc.common 模拟」驱动真实 init 脚本，用记录型 mock 承接 94 的调用。3 组 18 项断言 —— init 脚本 shebang/`START`/调用链、94 的 enable + 立即执行 + 失败时仍 rc=0 + 重复执行幂等、rc.local 兜底调用不丢失、三个文件均为 LF。**18 passed / 0 failed**。

## 六、真机端到端验证（11/11 通过）

按 uci-defaults 语义在实机执行 `sh /etc/uci-defaults/94-buffy-credentials.sh`（先删除既有快照与软链）：

- 94 脚本 rc=0；`/etc/rc.d/S99buffy-credentials` 建立并指向 `../init.d/buffy-credentials`
- `/etc/openclash-credentials.txt` 重建（0600），`dashboard_password` / `api_password` 与 uci 逐项一致
- 删除快照后执行 `/etc/init.d/buffy-credentials start`（由**真实 `/etc/rc.common`** 驱动）→ rc=0、快照重建，证明「每次开机」语义成立
- 重复执行 mtime 不变（`1790688536 → 1790688536`），幂等成立

**遗留**：`verify_flash.py` 第 1 节对 `etc/rc.local` 报 `FAIL(内容差异)`、对 `etc/init.d/buffy-credentials` 报 `SKIP(路由器无此文件)` —— 这是「仓库领先固件」的预期状态，待下一次构建刷入后自然消解。

**影响面**：不改动 OpenClash 配置项与密钥生成逻辑，仅调整「凭据快照由谁在何时生成」。已刷机的路由器在收到含本改动的固件前，快照仍不会自动刷新（可手动执行 `/usr/share/buffy/export_credentials.sh`）。

# 变更记录（2026-09-27 夜）：OpenClash 登录密钥改由包自身生成 + 凭据快照脚本

**需求**：OpenClash 控制台（Dashboard）登录密钥不再由本仓库脚本自造，改由 `luci-app-openclash` 自己生成。

**背景（上游本来就有生成逻辑，我们此前是重复实现）**：包自带 `/etc/uci-defaults/luci-openclash`，其中已有：

```sh
#Set Dashboard Secret
if [ -z "$(uci_get_config "dashboard_password")" ]; then
	uci -q set openclash.config.dashboard_password="$(tr -cd 'a-zA-Z0-9' </dev/urandom 2>/dev/null| head -c8 || date +%N| md5sum |head -c8)"
fi

#Set Authentication
if [ -z "$(uci -q get openclash.@authentication[0])" ]; then
	uci_name_tmp=$(uci -q add openclash authentication)
	${uci_set}enabled="1" ; ${uci_set}username="Clash" ; ${uci_set}password="<同样随机 8 位>"
fi
```

包默认配置 `/etc/config/openclash` 里**不含** `dashboard_password`，也**不含** `authentication` 段 —— 即全新刷机首启必触发上述生成。上游生成同样发生在路由器上（不经过构建期注入），因此“密钥不进 `/rom`”这一目标依旧成立，只是生成方换成了上游。

## 一、`Files/etc/uci-defaults/93-buffy-openclash.sh`：删除自造凭据逻辑

- 删除 `rand_hex()` 函数、`DASH_PW` / `API_PW` 生成、`@authentication` 段创建、`/etc/openclash-credentials.txt` 写入。
- **同时删除 `uci -q delete openclash.config.dashboard_password`**：本文件以数字开头，在 uci-defaults 里排在 `luci-openclash` **之前**执行；若在这里 delete 或 set 该键，会打断上游“为空才生成”的判断，导致密钥缺失。
- 改为注释说明“凭据由上游生成”，并保留原有 `uci commit openclash`。

## 二、`Files/usr/share/buffy/export_credentials.sh`（新增）：凭据快照

上游生成后密钥只存在于 uci，没有人类可读的落盘形式（原 `/etc/openclash-credentials.txt` 是随生成逻辑一起没的）。新脚本把**当前生效值**同步到 `/etc/openclash-credentials.txt`（0600），内容含 `dashboard_password` / `api_username` / `api_password` 三项。

- **幂等**：与目标文件内容一致时不写，保持 mtime 稳定，避免无谓的 flash 写入。
- 两个密钥都读不到（OpenClash 未安装或 uci-defaults 未跑）时返回 `1`，且不产出半截快照文件，避免排障时被误导。

## 三、`Files/etc/rc.local`：每次开机刷新快照

uci-defaults 早于 rc.local 执行，故此处必能读到已生成的密钥；用户在 LuCI 里改过密钥后重启即同步。放在每次启动执行区（不放进 `FLAG` 首次块）。

## 四、`Scripts/verify_flash.py`：校验口径调整

- `@authentication` 的 `username` 不再硬绑 `clash`（那是我们自造时的值），上游默认是 `Clash`；改为「已生成且非空」判断，用户改过也不误报。
- `dashboard_password` 为空的提示文案改为指向 `luci-app-openclash` 首启生成。
- `/etc/openclash-credentials.txt` 与 uci 的一致性比对保留（现由 rc.local 侧脚本产出）。

## 五、`Tests/test_export_credentials.sh`（新增）

沙箱回归测试：重写脚本绝对路径到沙箱、`PATH` 前置 mock `uci`（从状态文件读 `key=value`）。5 个用例 18 项断言——首次生成、幂等（内容未变时 mtime 不被刷新）、值变更后同步、凭据缺失时不破坏已有快照、半截凭据。**18 passed / 0 failed**。

**影响面**：密钥强度由自造的 24 位 hex（96 bit）变为上游的 8 位字母数字（≈48 bit）。控制端口 9090 未在 `92-buffy-firewall.sh` 中放行到 WAN，仅内网可达，该强度足够；如需要更长的密钥，可在 LuCI → OpenClash → 覆写设置里手动改。

# 变更记录（2026-09-17 晚）：修复自动升级静默失效——开关被「不保留配置」刷机清空 + 基线自愈

**现象**：今早 06:35 构建的 `26.09.17-06.35.27` 已于 07:14 发布，但路由器 10:07 的 cron 未触发升级；且 `/tmp/auto_upgrade.log` 连续三天（09-15/16/17）只有同一行 `未启用（enabled≠1），退出`，无任何告警。

**定位**：故障点在**升级触发条件**，不在编译产物、检测逻辑或执行环节。

- 产物正常：release 含 sysupgrade bin（88,187,152 B）、factory、manifest、Config、`SHA256SUMS.txt`；资产名与脚本推导完全一致。
- 检测正常：`releases.atom` 取到 `26.09.17-06.35.27`，前缀匹配；`/tmp` 可用 974MB ≥ 150MB。
- 执行正常：`logread` 证明 crond 按时触发（`Thu Sep 17 10:07:00 2026 cron.err crond[...]: USER root pid 9915 cmd /usr/share/buffy/auto_upgrade.sh`）。
- **触发条件故障**：`uci show auto_upgrade` → `enabled='0'`、**无 `last_tag`**。`last_tag` 缺失说明脚本首次运行时开关已是 0——即**刷机时就被关掉**，不是事后被改。

**根因（两处结构性缺陷）**：

1. **开关存放在会被清空的目录**。`enabled` 位于 `/etc/config/auto_upgrade`，出厂默认值为 `enabled '0'`；而 `sysupgrade -n`（不保留配置）会清空整个 `/etc/config`。一次重置刷机后开关回到默认 0，此后永久静默失效。
2. **基线缺失时语义反向**。`last_tag` 为空时原逻辑是「把当前最新版本记为基线、不刷机」——配置被重置后它会把**最新版本**当基线，导致永远落后一版且此后再不升级。

## 一、`auto_upgrade.sh` 修复

- **配置段缺失自动重建**：`uci -q get` 探测不到配置段时，按默认值（`enabled=1`、`keep_config=1`）重建后再继续。此前 `/etc/config` 被清空后 `uci set` 会静默失败，脚本永远停在基线写入分支。
- **基线自愈**：`last_tag` 为空时优先读固件内 `/etc/buffy-version`（构建期写入的本固件 tag）作为「运行版本」基线，据此正确判断是否需要升级；无该文件（旧固件）时退回旧行为。
- **未启用不再完全静默**：退出行为不变，但每周一首次运行时推一次告警（`/tmp` 标记节流）并给出启用命令——针对三天无声失效。
- 文件头注释补齐上述成因与语义。

## 二、`Files/etc/config/auto_upgrade`：出厂默认 `enabled '0'` → `'1'`

重置刷机后即自动恢复自动升级；加注释说明该目录会被 `sysupgrade -n` 清空。

## 三、`Scripts/Settings.sh`：构建期写入 `/etc/buffy-version`

内容为本次构建的 release tag（`$WRT_CONFIG-$WRT_INFO-$WRT_BRANCH-$WRT_DATE`，与 `WRT-CORE.yml` 的 `tag_name` 一致），供路由器端自愈基线。`WRT_DATE` 为空时跳过并告警。

## 四、`Tests/test_auto_upgrade.sh`（新增）

无需路由器/网络的沙箱回归测试：重写脚本绝对路径到沙箱、`PATH` 前置 mock（`uci`/`curl`/`df`/`flock`/`date`/`sysupgrade`）、用 fixture atom 驱动决策逻辑。6 个用例 20 项断言：正常升级路径、基线自愈、旧固件兜底、已是最新、未启用周一告警节流、配置段重建。**20 passed / 0 failed**。

## 五、实机验证（2026-09-17 晚）

- **实跑升级**：先修复路由器端开关与基线（`enabled=1`、`last_tag=26.09.08-06.29.39`），`AUTO_UPGRADE_DRYRUN=1` 空跑通过（84.10M 下载、sha256 一致），随后实跑刷入 `26.09.17-06.35.27`：21:39:07 下发、设备离线、98 秒后回归，`last_tag` 自动推进到新 tag（无重复刷机循环）。
- **修复版脚本上机验证**：本次固件基于 5c4d1c8、早于本轮修复，故把仓库 HEAD 版传到 `/tmp` 在真机跑两条关键路径——基线落后（45s，下载+校验+dryrun 通过）；基线缺失 + `/etc/buffy-version` 存在（48s，日志 `基线缺失，已按固件内构建版本初始化：26.09.08-06.29.39`，**未**把最新版当基线）。
- **PC 侧复验**：`verify_flash.py` 仅报 2 项不一致，恰为「仓库领先固件」的 `etc/config/auto_upgrade` 与 `usr/share/buffy/auto_upgrade.sh`，其余全部 OK。
- **待生效**：本轮修复需随下一次 CI 构建（次日 04:00）才进入固件，届时 `/etc/buffy-version` 才会出现在设备上。

**排障副产物**：该路由器 BusyBox **无 `nohup`**（`command -v nohup` 空输出），分离运行必须用 `setsid`（`/usr/bin/setsid` 存在）——`setsid nohup ...` 会因 exec 失败而静默不执行。

# 变更记录（2026-08-23 下午）：路由器侧每日自动升级 + 取消 LuCI 强制 HTTPS

两项需求：①一键升级脚本原本只能在 PC 上运行，现新增路由器侧 auto_upgrade.sh，每日自动检查并升级固件；②LuCI 强制 HTTPS 导致 IP 直访必然报 ERR_CERT_AUTHORITY_INVALID 证书告警，取消强制跳转。

## 一、auto_upgrade.sh：路由器每日自更新（cron 10:07）

- **版本发现走 releases.atom**（免认证、无限流）：api.github.com 匿名配额按出口 IP 每小时 60 次，实测代理出口上已被耗尽（403 remaining=0），不可依赖；atom 中取首个匹配 `IPQ60XX-WIFI-NO-` 前缀的 tag。资产文件名由 tag 确定性推导（`qualcommax-ipq60xx-jdcloud_re-cs-07-squashfs-sysupgrade-<tag后缀>.bin`）。
- **sha256 校验免 API**：`WRT-CORE.yml` 新增 Generate SHA256SUMS 步骤，release 附带全部资产的 `SHA256SUMS.txt`；路由器下载清单后按文件名精确匹配校验。旧 release 无此文件时**不刷机**、告警等下一版。
- **安全栏**：直连+镜像三源回退；board 校验；/tmp 预检 ≥110MB；flock 防重入；基线 `/etc/auto_upgrade.state` 比对，首次运行仅记录不刷机；sysupgrade 失败回写旧基线；失败/开始均推 ntfy/Telegram；成功后 boot_selfcheck 兜底验证。
- **开关与调试**：`/etc/config/auto_upgrade` enabled 默认 0（实机已置 1）、keep_config=1 保留配置；`AUTO_UPGRADE_DRYRUN=1` 走全流程不刷写。cron 加入 `Files/etc/crontabs/root`（每日 10:07，避开凌晨 4 点构建窗口）。
- **实机验证**：首次运行记基线 rc=0；陈旧基线 dry-run 正确发现新版本、因无校验清单干净拒绝（符合预期）；flock fd 语法 busybox 实测可用。
- **排障（次日 10:07 首次实战失败）**：SHA256SUMS.txt 条目带 `./` 前缀（CI 用 `sha256sum ./*` 生成），脚本按裸文件名匹配不到。修复：脚本 awk 归一化兼容 `裸名 / *name / ./name` 三种形态，CI 改为 `ls -A | xargs sha256sum` 输出裸名。dry-run 全链路复测通过（84MB 经代理直连 10 秒下完）后正式升级 `26.08.24-04.18.02` 成功：BUILD_ID `r0-b193c19`、开机自检 PASS、LuCI HTTP 正常。
- **基线存储改 uci**：首版把基线写普通文件 `/etc/auto_upgrade.state`，sysupgrade 不在保留清单、升级后被清，会导致次日重复刷同版本；改为存 `/etc/config/auto_upgrade` 的 `last_tag` 选项（`/etc/config/` 为 sysupgrade 默认保留目录）。PC 端同步写入处一并修改。
- PC 端 `upgrade_firmware.py` 复验通过后同步写入基线，两种升级途径版本认知一致。

## 二、取消 LuCI 强制 HTTPS

- **现象**：http://192.168.1.1 被 301 到 https，而 IP 直访证书必然无效（ERR_CERT_AUTHORITY_INVALID），每次登录后台都要点警告页。
- **修复**：`91-buffy-uhttpd.sh` 不再设置 `redirect_https=1`（改为显式删除该选项）；80(HTTP) 走包默认值局域网直连，443(HTTPS) 与 Let's Encrypt 证书保留——经 DDNS 域名访问仍可免告警。`verify_flash.py` 第 91 项预期同步改为"无强制跳转"。
- **实机验证**：uci 删除 + uhttpd restart 后 http://192.168.1.1 返回 200 OK（不再跳转），https 同样 200。

# 变更记录（2026-08-23）：定时改每日凌晨4点 + 一键升级/复验工具三处修复实机验证通过

针对"运行一次不能自动刷固件"的实测排障：定位并修复升级链路三处故障（本机依赖损坏、GitHub CDN 直连被重置、路由器 BusyBox 无 nohup），随后 `upgrade_firmware.py --yes` 全流程实机刷入 26.08.22-02.24.55 成功（重启上线、开机自检 PASS、verify_flash 复验全部通过）。

## 一、QCA-ALL 定时任务：每6小时 → 每天凌晨4点

- `.github/workflows/QCA-ALL.yml` cron `0 */6 * * *` → `0 20 * * *`（北京时间凌晨4点，与 Auto-Clean 的 UTC=北京-8h 惯例一致）；无上游更新仍跳过编译。

## 二、upgrade_firmware.py：三处修复

- **下载通道**：直连 GitHub release CDN 在国内被反复重置（WinError 10054/10060），3 次重试全败——这就是首次运行失败的直接原因。改为直连 + ghproxy 类镜像（ghproxy.net / gh-proxy.com，可增删 `MIRROR_TEMPLATES`）依次回退，每源重试 3 次、Range 断点续传；新增资产大小校验防镜像劫持/半包。镜像内容照常过 GitHub digest 双重 sha256 校验。实测中直连下到 97% 被掐断，自动丢弃换镜像续传完成。
- **刷机触发**：`nohup sysupgrade &` 在该路由器上静默失败——BusyBox 精简编译没有 nohup applet（实测 jdcloud_re-cs-07），sysupgrade 根本没启动，脚本干等重启 300s 超时。改为 setsid > nohup > 纯后台子壳三级回退，并在触发后 `pgrep` 确认进程真实存在（日志同步打印 pid），杜绝静默失败。
- **本机环境**：Python 3.14 下 paramiko 缺 `cryptography` 依赖，import 即崩（先于一切业务逻辑）。已重装修复。

## 三、verify_flash.py：SSH 会话断线自动重连

- **现象**：刷机后立即复验时出现 1 项不一致——93-buffy-openclash.sh 五个键"实际None"，且第 3 节满屏 `EXEC-ERR: SSH session not active`。
- **根因**：全程复用单条 SSH 连接，重启后路由器 SSH/网络抖动导致会话死亡；`run()` 捕获异常返回空串，uci 全读成空，把"会话断了"误报成"固件不一致"。路由器稳定后单独复跑即全部通过，证实为误报。
- **修复**：引入连接管理器（`ssh_cli`/`ssh_sftp`），transport 失活自动重连后再继续，各比对函数不再透传 cli/sftp。


针对最新 release（26.08.15-21.46.59）实机验收发现两处固件 bug 并修复：proxy_watch 自加入以来从未成功运行（缺执行位）；`ipv6 'auto'` 与显式 wan6 冲突导致 wan_6 接口每秒翻动。均已在仓库修复，并在路由器上应急修复验证通过。

## 一、proxy_watch.sh 缺执行位（每小时代理探测自加入以来静默失败）

- **现象**：cron `5 * * * *` 每次执行 rc=126（Permission denied），crond 无告警、`/tmp/proxy_watch.log` 从未产生——代理中断时唯一的小时级探测完全失效。
- **根因**：git 索引中该文件为 100644（其余 buffy 脚本均 100755）；`Settings.sh` 的 `cp -rf` 原样烤入固件；`WRT-CORE.yml` Check Scripts 的 `chmod +x` 只作用于 maxdepth 3，buffy 脚本在深度 5 救不到。
- **修复**：`git update-index --chmod=+x`（proxy_watch.sh 与 lib-buffy.sh 一并对齐 755）；`Settings.sh` 拷贝后对 `./files/usr/share/buffy/*.sh` 兜底 `chmod +x`。
- **实机验证**：路由器 chmod +x 后直接执行 rc=0、`proxy 204 OK`、失败标记自动清除。

## 二、wan `ipv6 'auto'` 与显式 wan6 冲突（wan_6 每秒翻动，1d855ec 引入的回归）

- **现象**：pppoe wan 的 `ipv6 'auto'` 自动派生 wan_6 虚拟 dhcpv6 接口，与显式 wan6 形成两个 odhcp6c 同链路、同 DUID 冲突；wan_6 永久 pending 且每秒翻动（实测 15 分钟 1682 条日志），logread 环形缓冲被冲爆（只能回看约 3 分钟，掩盖其他故障痕迹），load ~2.1。IPv6 本身经显式 wan6 一直正常（GUA + /60 PD）。
- **修复**：`Files/etc/config/network` wan 段改为 `option ipv6 '1'`——只协商 IPv6CP、不派生 wan_6，DHCPv6 继续由显式 wan6 负责。
- **实机验证**：路由器 uci 同改并 reload 后 wan_6 消失、翻动停止、wan6 重新拿到 GUA + /60、load 从 2.1 回落至 ~1.4。

## 三、verify_flash.py 两处修正

- `compare_secret` 占位符匹配 `.+?` → `.*?`：可选 secret 未配置时构建期置空注入，空串无法匹配 `.+?`，导致 sing-box config.json 误报 FAIL（本次实发）。
- 新增执行位校验：git 索引为 100755 的文件，路由器 /rom 侧必须可执行（Windows 工作区读不到真实权限位，故以 git 索引为准；校验逻辑见 `git_index_mode`）——正是此前漏掉问题一的盲区。
- 注意：本仓库自身提交不触发 CI 构建（定时任务只比较上游 immortalwrt 是否更新），需手动 workflow_dispatch 或等上游更新后，以上固件侧修复才会进入 release。

## 四、代理检测静默模式：手动停止 OpenClash 不再告警

- **需求**：经 LuCI 手动停止 OpenClash 后，proxy_watch（每小时 204 探测）与 boot_selfcheck（重启后开机自检）仍会探测失败并推送"代理中断/自检失败"告警。
- **难点**：enable=0 不等于"手动停止"——init 的 start_fail() 在**启动失败**时同样会清零 enable（boot_selfcheck 原注释明确记录过此行为），只看 enable 会把最需要告警的静默故障静音。
- **方案**（三处配合）：
  - `Handles.sh` 构建期给 openclash init 增加补丁：start_fail() 失败时额外留下 `/etc/.openclash-start-failed` 标记；start_service() 真正开始启动尝试时清除（enable=0 的空跑不清除，避免"失败后仅重启不处理"时标记丢失、告警静默）；
  - `proxy_watch.sh` / `boot_selfcheck.sh` 按状态分流：enable=0 且无标记 → 手动停止，静默跳过；enable=0 且有标记 → 启动失败，照常告警；enable=1 → 运行期崩溃照常告警（运行期崩溃不会清 enable）。
- **边界**：LuCI 停止按钮会置 enable=0（实机确认），纯 CLI `/etc/init.d/openclash stop` 不改 enable，视为临时中断仍会告警一次——需要静默请用 LuCI 停止或 `uci set openclash.config.enable='0'`。
- **实机验证**：手动停止状态 proxy_watch 跳过（rc=0 不发告警）、boot_selfcheck 0 秒跳过；模拟启动失败（enable=0 + 标记）走告警分支（rc=1、204 FAIL、推送告警）。

## 五、OpenClash 周更任务畸形 cron 行修复（GEO/大陆白名单自动更新静默失效）

- **发现**：26.08.16 固件实机验收发现运行时 crontab 里 OpenClash 自动生成的周更任务是 4 字段畸形行（`0  * *  /usr/share/openclash/openclash_geo.sh ipdb`），busybox crond 整行拒绝 → GEO 数据库/大陆白名单的每周自动更新自始无效（此前被首启引导下载掩盖；旧固件同样存在）。
- **根因**：开机流程 `boot() → restart() → stop_service()` 先 `del_cron` 删除烤入的正确 5 字段行（带 #openclash-cron-task 标记），随后 `add_cron()` 按模板 `0 $(day_time) * * $(week_time) cmd` 重新生成；`geo_update_day_time` / `geo_update_week_time` 等 10 个时刻表选项从未配置，`uci_get_config` 对缺失选项返回空且退出码 0，模板里的 `|| 兜底`永不触发 → 两个字段为空。
- **修复**：`93-buffy-openclash.sh` 补齐 5 组时刻表选项（周一凌晨 0-4 点错峰，与 Files/etc/crontabs/root 烤入版一致），`add_cron` 即可自行生成正确行。
- **实机验证**：设置选项并重启 OpenClash 后，add_cron 重新生成全部 5 行标准 5 字段任务，代理 204 恢复正常。

## 六、性能优化落地（第二轮实机评估产出）

- **sysctl 生效顺序修复**：`/etc/init.d/sysctl` 按字典序应用 `/etc/sysctl.d/*.conf`（字母 > 数字），qca-nss-ecm.conf（conntrack_max=65535）在 `99-` 之后应用、覆盖烤入的 131072（实机复现）。文件改名 `99-` → `zz-network-optimizations.conf` 保证最后应用。
- **TCP 缓冲区上限 1MB → 4MB**：代理两段 TCP 均终结于路由器，单流吞吐上限 ≈ 缓冲/RTT，1MB 在 50ms RTT 下仅 ~160Mbps。
- **BBR**：`GENERAL.txt` 增加 `kmod-tcp-bbr`，sysctl 末行启用（旧固件无模块时该行失败、不影响其余行，新固件自动生效）。
- **find-process-mode: always → off**（`Handles.sh` 构建期注入 MihomoPro.yaml）：路由器场景 LAN 流量永远匹配不到本机进程，always 对每个连接白查一次 /proc。
- **移除 coremark**（每日 4:00 跑分无意义）**与 luci-app-samba4**（零共享空转 ~30MB）。
- **评估结论修正**：首轮评估的「DNS 劫持断链」为误报——测试时 OpenClash 处于手动停止状态，明文解析/污染 IP/无 fake-ip 均为停止态设计行为；运行态受控复测 fake-ip（198.18.0.9）、dnsmasq→7874 劫持、国外域名 AAAA 抑制全部正常。IPv6 泄漏担忧同理撤销。
- **路由器应急**（即时生效）：zz- sysctl 部署（conntrack 131072、缓冲 4MB 实测就位）、samba4 停用、coremark cron 删除、find-process-mode 改 off 并重启验证 204 OK。BBR 与包精简待下次构建。

# 变更记录（2026-08-17）：OpenClash url-test 组 tolerance 注入 + YYDS 新版评估

## 一、url-test 策略组注入 tolerance: 50

- **问题**：legacy 模板的 url-test 锚点（BaseUT）无 tolerance（默认 0），节点延迟 1ms 之差即切换出口 IP，破坏会话一致性（流媒体 IP 风控、网页登录态掉线）。
- **修复**：`Handles.sh` 构建期对 BaseUT 锚点注入 `tolerance: 50`（新节点快 50ms 以上才切换；与 YYDS 新版 Pro v2.0.6 的标配取值一致），幂等防重复注入，模板变更 WARN 跳过。
- **实机验证**：路由器注入后 `clash_meta -t` 校验通过、重启后 204 OK。

## 二、YYDS 新版（Pro v2.0.6）评估结论：维持 legacy

- **兼容性实测**：新版注入真实订阅后 `clash_meta -t` 校验通过，与当前 alpha 核心完全兼容。用户此前"起不来"的原因是新版 proxy-providers 为注释掉的示例行，需取消注释并替换 `YOUR_PRIMARY_URL`/`YOUR_BACKUP_URL`（旧版为中文占位符「优质订阅源地址」）。
- **不迁移的原因**：新版 fake-ip-filter 丢失 `rule-set:China/Direct/Private`（仅 5 个固定域名），国内域名将落入 fake-ip、全部挤进 clash 用户态转发——相比 legacy 的「国内域名真实 IP → nft china_ip_route 内核直连 → NSS 硬件加速」是显著性能退步；另缺少欧盟策略组与 AppleCN/Download/抖快书/XPTV 等规则集。新版取向为软路由 TUN 场景。
- **新版优点择优吸收**：其标配的 `tolerance: 50` 已按上节注入 legacy。

## 三、BBR 本地安装验证：不可行

- 实测 `apk add kmod-tcp-bbr` 失败：固件未配置任何软件源，且自编译内核（fork @1f96307）与官方源 kmod 的 vermagic 不匹配，装上也无法加载。
- 正确路径为下次构建（GENERAL.txt 已含 kmod-tcp-bbr），刷入后 `sysctl -n net.ipv4.tcp_congestion_control` 应输出 bbr（sysctl 行已就位）。

## 四、工具链：一键升级 + uci-defaults 运行时校验 + 离线单测

- **`Scripts/upgrade_firmware.py`（新增）**：一键从 GitHub latest release 下载本设备 sysupgrade 固件并刷入。sha256 三重校验（GitHub 资产 digest → 本地 → 路由器侧，任一不符即中止）；刷机前校验 `board_name` 防刷错设备；nohup 触发防 SSH 断连；刷机后按 uptime 下降确认真重启、等待开机自检（含静默模式跳过分支）再自动运行 `verify_flash.py` 复验。支持 `--dry-run` / `--reset`(sysupgrade -n) / `--tag` / `--no-verify`。
- **`verify_flash.py` 增强**：新增第 2 节「uci-defaults 运行时效果」校验——第 1 节 SKIP 掉的 4 个首启消费脚本（dropbear 解绑 / uhttpd 强制 HTTPS / 防火墙卸载与 WAN v6 放行 / OpenClash 全量选项含 cron 时刻表与凭据一致性）现在有运行时断言，补上文件比对覆盖不到的盲区。
- **`Tests/test_upgrade_firmware.py`（新增）**：18 例离线单测（mock GitHub API / SSH / 下载 / 时间），全部通过。
- 已在 26.08.17-00.13.34 固件实测：30 项文件一致 + 4 项 uci-defaults 效果全绿。

# 变更记录（2026-08-13）：开机噪音根治 + 开机自检/全机体检 + 硬件流卸载修复

在上一轮验收基础上收尾四件事：根治 OpenClash 开机日志噪音、加开机自检与告警、加全机体检脚本、修复硬件流量卸载未默认开启。

## 一、根治 OpenClash 开机 shell 噪音（'1/0: not found' + 'sh: out of range'）

- **现象**：每次开机 logread 里都出现 10 行噪音，夹在「OpenClash Already Stop!」与「OpenClash Already Start!」之间：
  ```
  /etc/rc.d/S99openclash: /etc/rc.common: line 42: 1: not found
  /etc/rc.d/S99openclash: /etc/rc.common: line 42: 0: not found
  ...（line 42~48 各两行）
  /etc/rc.d/S99openclash: sh: out of range
  ```
- **根因（设备实测 + 上游 issue #4822/#5084 确认）**：`boot() -> restart() -> stop_service/start_service` 整条启动链路未重定向输出；`start_service` 的 `do_run_file()` 里那行包管理器检测 `[ "$small_flash_memory" == "1" ] || ... || $(opkg status libc ...) || $(apk list libc ...) && mkdir -p /tmp/etc/openclash && CACHE_PATH=...` 的 `&&`/`||` 优先级与命令替换在 busybox ash 下触发 `1/0: not found` + `sh: out of range`（报错行号落在 `/etc/rc.common` 的 `enable()` 函数体 line 42~48）。纯噪音：核心随后照常 `Start Successful`，不影响任何功能（此前已实测）。
- **修复**（`Scripts/Handles.sh` 构建期补丁，最小改动）：把 `boot()` 末尾的 `restart` 改为 `restart >> "$LOG_FILE" 2>/dev/null`——函数重定向会传导到所有子调用（含后台 `check_core_status`），噪音从 stderr 彻底消失；`LOG_*` 本就写 `/tmp/openclash*.log`，诊断信息不受影响。upstream 结构变化时 WARN 跳过、不阻断构建。

## 二、开机自检（防「看似启动、实际未接管流量」的静默故障）

新增 `Files/usr/share/buffy/boot_selfcheck.sh`（rc.local 开机 120s 后台拉起，flock 防重入）：
- 校验核心 `/etc/openclash/core/clash_meta` 存在且可执行；
- 等 `pidof clash` + external-controller(9090/`cn_port`) 应答（最长 5 分钟）；
- 端到端代理 204（路由器自身经 clash + 显式 7890/7891/7893 端口兜底，最长 5 分钟，规避「启动早期节点未就绪」竞态）；
- 失败写 `/tmp/boot_selfcheck.log` 并推 ntfy `buffy-reason195-router`（同次开机去重）；成功只更新时间戳不打扰。
- 守卫按「MihomoPro.yaml 存在即校验」而非 `enable` 标志——因为 init 的 `start_fail()` 失败时会把 enable 清零，只盯 enable 会漏掉最该告警的静默故障。

## 三、全机体检（非 OpenClash 项）

新增 `Files/usr/share/buffy/health_check.sh`（每日 06:30 cron，可手动运行，失败推 ntfy）：
- WAN：IPv4 默认路由/网关可达/公网 IPv4 可达/IPv6 地址与可达性/DNS 解析；
- DDNS 证书：`reason195.duckdns.org` 可解析 + LE 证书剩余天数（>14 天）；
- dnsmasq 备用上游：`60-fallback.conf` 按真实 conf-dir（`/tmp/dnsmasq.<cfgid>.d`）glob 定位、dnsmasq 运行、本地解析；
- 防火墙：IPv6 放行规则（`Allow-WAN-SSH-v6`/`Allow-WAN-LuCI-v6`）、wan 区域 forward=DROP、IPv6 转发；
- 硬件流量卸载：开关 + nft flowtable 状态。

## 四、修复：硬件流量卸载默认未开启

- **根因**：`92-buffy-firewall.sh` 只设了 `flow_offloading_hw=1`。查 fw4 源码（`fw4.uc` 的 `resolve_offload_devices()`）发现它**先判断软件开关 `flow_offloading`，未开启则直接返回空、根本不生成 flowtable**——只开硬件开关等于没开。
- **修复**：补设 `flow_offloading=1`（软件开关负责生成 flowtable + `flow offload` 规则，硬件开关在其上加 `flags offload`；内核不支持硬件时 fw4 自动回退软件卸载，不会断网）。

---

# 变更记录（2026-08-13 追加）：路由器重启起不来 + 构建阶段预置 GEO/白名单/最新面板

用户反映「路由器重启后起不来，必须手动断电才能恢复网络」，同时要求验证并固化构建阶段的 GEO 数据库、大陆白名单下载与面板版本更新。本轮三项改动均已完成并本地验证。

## 一、修复：重启后起不来（需断电恢复）——qca-ssdk 热重启回归

- **现象**：路由器（京东云 RE-CS-07 / IPQ60XX-WIFI-NO）执行重启后无法正常启动，必须断电重新上电才能恢复网络；冷启动正常。
- **根因（三重证据）**：
  1. 上游 [VIKINGYFY/OpenWRT-CI#351](https://github.com/VIKINGYFY/OpenWRT-CI/issues/351)「05/10之后的60xx-wifi-no版本升级出现重启异常问题」，维护者自认「可能是新版ssdk的问题」；
  2. 上游 2026-05-12 提交 `bb72cd01`（`{qca-nss-dp, qca-ssdk} update to win.nss.1.1.r35`）恰好把 ssdk 从 446db12b 升级到 d9a19649，与本固件实际安装的 `kmod-qca-ssdk 2025.11.14~d9a19649` 吻合；
  3. 新旧 ssdk 源码对比：旧版 `ssdk_driver` **无** `.shutdown` 处理器（重启正常）；新版新增 `.shutdown = ssdk_shutdown`（重启时 `cancel_delayed_work_sync` 停掉 mac/sw 同步工作）。与 OpenWrt 官方已确认的 ath11k 热重启回归（[PR #24601](https://github.com/openwrt/openwrt/pull/24601)：新增 shutdown 处理器 → warm reset 后起不来，仅断电可恢复）同型。
- **修复**（最小改动，恢复旧版已知正常行为）：新增补丁 `Scripts/patches/qca-ssdk-012-drop-ssdk-shutdown-handler.patch`，删除 `ssdk_shutdown()` 及 `.shutdown` 注册；`Scripts/Settings.sh` 在 qualcommax 构建时把补丁拷入 `package/qca-nss/qca-ssdk/patches/`（OpenWrt 自动应用，编号 012 接在现有 011 之后）。已在真实 ssdk 源码上验证补丁干净应用、无残留引用（避免未用 static 函数告警）。
- **验证方式**：重新编译刷入后测试 `reboot`（或 LuCI 重启）即可确认；若仍复现，需串口日志定位（SBL1 卡点 / 内核 boot 卡点）。

## 二、构建阶段预置 GEO 数据库 + 大陆白名单（不再依赖首启联网下载）

此前 OpenClash 的 GEO 数据库与 chnroute 只在路由器首启由 `first_boot_download.sh` 下载（依赖首启网络，失败下次开机重试）。本轮改为 **`Scripts/Handles.sh` 构建时直接下载并烤进固件**，刷机首启即用：

- **GEO 数据库**（下载源与 `openclash_geo.sh` 完全一致，jsdelivr 镜像优先、GitHub 直连兜底）：
  - `GeoIP.dat`（Loyalsoldier/v2ray-rules-dat）→ `/etc/openclash/GeoIP.dat`
  - `GeoSite.dat`（同仓库）→ `/etc/openclash/GeoSite.dat`
  - `ASN.mmdb`（xishang0128/geoip）→ `/etc/openclash/ASN.mmdb`
  - `Country.mmdb`（alecthw/mmdb_china_ip_list lite）→ `/etc/openclash/Country.mmdb`
  - 校验：>10KB 且非 HTML 响应，失败终止构建（与核心/规则集/MihomoPro 同策略）。
- **大陆白名单 chnroute**（源 ispip.clang.cn，与 `openclash_chnroute.sh` 相同）：
  - 下载 `all_cn.txt` / `all_cn_ipv6.txt`，按脚本 fw4 分支逐字节生成 `china_ip_route.ipset` / `china_ip6_route.ipset`（ImmortalWRT 使用 firewall4，`93-buffy-openclash.sh` 已设 `china_ip_route=1`），烤进 `/etc/openclash/`。实测 v4 4337 条 / v6 1617 条。
- **实测**：本机完整跑通构建段脚本——4 个 GEO 文件（17.4MB/10.4MB/12MB/212KB）、v4/v6 ipset、面板 zip 全部下载并落位正确。

## 三、构建阶段预置最新面板（Zashboard / Metacubexd）

openclash 包自带的面板是仓库固定版本（可能滞后）。本轮在构建时用与 `openclash_download_dashboard.sh` 相同的源**拉取最新版并覆盖**：

- **Zashboard**：`Zephyruso/zashboard` gh-pages-cdn-fonts 分支 zip → `/usr/share/openclash/ui/zashboard/`
- **Metacubexd**：`MetaCubeX/metacubexd` gh-pages 分支 zip → `/usr/share/openclash/ui/metacubexd/`
- 校验：解压目录存在且 `index.html` 非空，失败终止构建。实测各 17 个文件、index.html 就位（Metacubexd v1.271.0）。
- 说明：路由器的周更 crontab 与 `first_boot_download.sh` 保留不变（刷机后仍可自动追新）；本改动保证**刷机那一刻就是最新版**。

# 变更记录（2026-08-13）：刷机验收 + 构建修复「OpenClash 核心/规则集烤不进固件」

用户刷入最新 release（IPQ60XX-WIFI-NO-VIKINGYFY-main-26.08.12-05.42.01，上游 de810bc，内核 6.18.41）后验收，发现 OpenClash 首启失败，逐层定位出**两个构建侧缺陷**并已修复（路由器上也已同步修复并全链路验证）。

## 一、缺陷 1：核心烤错路径（首启 "Core is not Detected"）

- **现象**：刷机后 OpenClash 启动即报 `【Meta】Core is not Detected installed` → 联网下载核心 → 版本检查失败 → `enable` 被重置为 0 → 整个科学上网不可用。
- **根因**：`Scripts/Handles.sh` 把核心下载到 `$OC_DIR/root/usr/share/openclash/core/clash_meta`，而 OpenClash master 的规范路径是 **`/etc/openclash/core/clash_meta`**（`openclash_core.sh` 的 `meta_core_path`；init 启动时 `[ ! -f /etc/openclash/clash ]` 才触发下载）。固件里 `/usr/share/openclash/core/clash_meta` 一直存在（10.7MB）但 OpenClash 从不检测该路径。
- **修复**（`Scripts/Handles.sh`）：
  - 下载路径改为 `$OC_DIR/root/etc/openclash/core`（随包 root/ 整体安装到 `/etc/openclash/core/`，Makefile `$(CP) root/*` 已确认）。
  - 下载后校验：文件 >5MB 且 `file` 判定 `ARM aarch64` ELF（构建机为 x86_64，不能直接执行 arm64 二进制）——校验失败**终止构建**，不再静默产出无核心坏固件（原逻辑 `download failed; continuing!`）。
- **实测**：修复后 `/etc/openclash/clash` 软链正常指向核心、9090 API 就绪、`OpenClash Start Successful!`，全程不再触发联网下载。

## 二、缺陷 2：首启规则集空缓存死锁（刷机后全屋 DNS 挂）

- **现象**：核心修好后 OpenClash 能启动，但所有 provider 拉取 `EOF`、系统 DNS 对所有域名返回 "No answer"。
- **根因（首启死锁链）**：规则集（rule-set）无本地缓存 → 需联网下载 → 依赖 DNS 解析 github/jsdelivr 域名 → fake-ip-filter 域名走 nameserver(DoH) 解析 → DoH 连接按 `respect-rules` 路由 → 规则未加载 → 落 `MATCH` **空代理组** → EOF → 全链路断。备用订阅是纯 IP URL（`141.148.169.212`）所以能拉成功，反向印证了「只有域名解析是死的」。线上路由器此前正常是因为规则集已有本地缓存；刷机首启无缓存即死锁（此前的验收漏掉了首启场景）。
- **决定性证据**：包里烤入的 `oc-cn-domain.mrs` 首启直接加载 114,954 条规则 → 证明「规则集烤进固件即可首启生效」。
- **修复**（`Scripts/Handles.sh`）：构建时解析 `MihomoPro.yaml` 的 `rule-providers` 段（兼容 YYDS 内联锚点格式 `{<<: *BehaviorDN, url: ...}` 与展开多行格式），按 OpenClash 路径约定 `./rule_provider/<name>` 把**全部规则集烤进** `$OC_DIR/root/etc/openclash/rule_provider/`，任一失败终止构建。39 个 666OS 规则集 + 包自带 oc-cn-domain.mrs ≈ **1MB**，固件体积影响可忽略。
- **实测**：40 个规则文件就位后重启 OpenClash——China 111,338 条 / Proxy 27,274 条等全部加载，kaze1/github 返回真实 IP、google 返回 fake-ip（198.18.0.18 分流正确），主订阅（[优] Hong Kong 节点）+ 备用订阅均拉取成功，`google/generate_204`=204、baidu=200。
- **顺带**：`MihomoPro.yaml` 下载失败也改为终止构建（原来 `continuing!`，与核心/规则集一致）。

## 三、缺陷 3：rc.local 备用 DNS 落错目录（从未生效）

- **现象**：dnsmasq conf-dir 里始终没有 rc.local 写的 `60-fallback.conf`（备用上游 223.5.5.5 等从未生效）。
- **根因**：`Files/etc/rc.local` 用 `uci show dhcp | sed -n "s/^dhcp\.\([^.]*\)\.type='dnsmasq'.*/\1/p"` 提取 cfgid——但本固件 uci 对匿名 dnsmasq section 打印为 `dhcp.@dnsmasq[0]=dnsmasq`，**不存在 `.type='dnsmasq'` 行**，提取恒为空 → 写到 `/tmp/dnsmasq..d` 错误目录。
- **修复**（`Files/etc/rc.local`）：改用与 OpenClash init 相同的方法——`uci -q show 'dhcp.@dnsmasq[0]'` 首行 awk 取 cfgid，再读 `/tmp/etc/dnsmasq.conf.<cfgid>` 的 `conf-dir=`；带 `/tmp/etc/dnsmasq.conf.*` 兜底。已在路由器实测：cfgid=cfg01411c、DIR=/tmp/dnsmasq.cfg01411c.d；停用 OpenClash 期间 baidu/github 正常解析（备用上游接住），OpenClash 重启后 `60-fallback.conf` 保留不被清理。

## 四、刷机验收结论（其余项全部通过）

- 固件版本：与最新 release 完全一致（上游 de810bc / 内核 6.18.41）。
- 核心路径、规则集、MihomoPro.yaml（22.8KB，含订阅注入）、fake-ip-filter 6 条、第二 DNS（reason195.duckdns.org → 真实 IP 13.251.105.66）、dnsmasq cachesize=0、备用上游、DDNS、防火墙 v6 放行、证书自愈、cron 定时任务均按设计就位。
- 首次开机引导：GeoIP/GeoSite/chnroute 更新成功；Zashboard/Metacubexd 面板更新警告（当时 DNS 尚在恢复中），下次开机自动重试（设计行为）。
- 路由器已同步修复：`/etc/openclash/core/clash_meta` 就位、40 个规则集就位、修复版 `/etc/rc.local` 上线（与仓库 HEAD 比对字节一致后覆盖），重启后可自恢复。

# 变更记录（2026-08-12）

本轮工作分两部分：**① 在路由器（京东云 RE-CS-07 / ImmortalWRT SNAPSHOT）上在线完成了一系列优化与修复**；**② 把全部改动固化进本仓库的 `Files/` 与 `Config/`，使重新编译的固件开箱即用（即插即用）**。

---

## 一、路由器在线调整（已全部生效并验证）

### 1. DNS 备用上游 + strict-order（故障切换）
- 现象：dnsmasq 只转发 `127.0.0.1#7874`（OpenClash），clash 一挂全屋 DNS 即断。
- 处理：新增备用上游 `223.5.5.5` / `119.29.29.29` / `2400:3200::1`，并开启 `strictorder`（保证正常时 100% 走 clash 的 fake-ip，只有 clash 不可达才降级备用，避免 fake-ip 模式被真实 IP 绕过）。
- 实测：停用 OpenClash 期间 baidu/github 均正常解析（备用上游接住）；恢复后 fake-ip 正常。
- 关键实现细节：备用服务器**不能**写进 uci 的 `server` 列表——OpenClash 看门狗每 ~30 秒会把该列表强制重置为只剩 7874 一条。因此备用上游写入 **dnsmasq conf-dir**（`/tmp/dnsmasq.<cfg>.d/60-fallback.conf`，看门狗不管理），由 `rc.local` 每次开机重建。

### 2. dnsmasq DNS 缓存（cachesize=2048）持久化
- 现象：`cachesize` 反复被改回 0（OpenClash `disable_masq_cache=1` 的看门狗逻辑 + 启动时无条件归零的 bug）。
- 处理：
  - OpenClash 配置 `disable_masq_cache` 1 → **0**（看门狗不再强制归零）；
  - `dnsmasq_cachesize` 8000 → **2048**（OpenClash 自身记账值同步）；
  - `cachesize_dns` 1 → **0**（清理停止时误恢复为 0 的旧记账）。
  - 完整重启 OpenClash 验证：cachesize 保持 2048。

### 3. DDNS 修复（IPv6 远程访问）
- 现象：已有 DuckDNS 配置（reason195.duckdns.org）从不更新——`ip_interface` 写的是接口名 `wan6`（不存在），实际应写设备名 **`pppoe-wan`**；且 `ddns-scripts` 包此前未安装。
- 处理：修正 `ip_interface`，补装 `ddns-scripts` + `luci-app-ddns`。验证：`reason195.duckdns.org AAAA = 2409:8a5c:1403:4fed:...`（阿里/腾讯 DoH 均可查到），每 10 分钟自动检查更新。

### 4. 防火墙 IPv6 放行（外网访问路由器）
- 新增两条规则（`family ipv6`，`src wan`）：
  - `tcp 22`（SSH）
  - `tcp 80/443`（LuCI / HTTPS）
- dropbear 移除 `DirectInterface lan` 绑定，改为监听所有接口（否则外网 SSH 连不上）。
- 验证：通过 WAN v6 访问 LuCI 返回 200。

### 5. LuCI HTTPS（Let's Encrypt 正式证书）
- uhttpd 开启 `redirect_https`（HTTP 自动 307 跳转 HTTPS）。
- 用 acme.sh（DNS-01 验证，走 DuckDNS TXT，不依赖入站端口）+ DuckDNS 插件签发正式 LE 证书，部署到 uhttpd。
- 验证：Windows schannel 信任该证书链；外网 `https://reason195.duckdns.org` 无告警。
- 续期自动化：每日 00:00 `acme renew` + 00:05 重载 uhttpd。

### 6. 证书续期失败告警（新增）
- DuckDNS 无推送 API、路由器无邮件账户，故选用 **ntfy.sh** 推送（零配置，手机装 ntfy App 或直接访问网页订阅即可收到）。
- 脚本 `/usr/share/buffy/cert_check.sh`（每日 00:20 运行）：
  - 证书缺失 → 尝试签发，连续失败 ≥3 次推送告警；
  - 证书剩余 <14 天 → 尝试续期，失败推送告警；
  - 签发成功 → 自动把 uhttpd 切到 LE 证书。
- 订阅地址：`https://ntfy.sh/buffy-reason195-cert`。
- 改 `NTFY` 变量即可切换 Bark / ServerChan 等通道。

### 8. 按 Aethersailor 方案调整 OpenClash（2026-08-12 追加）
用户要求按 [Custom_OpenClash_Rules 设置方案](https://github.com/Aethersailor/Custom_OpenClash_Rules/wiki/OpenClash-%E8%AE%BE%E7%BD%AE%E6%96%B9%E6%A1%88) 调整，逐项落地并验证：
- **cachesize 归 0**：`disable_masq_cache` 0→**1**、`dnsmasq_cachesize`→**0**、`cachesize_dns`→**1**、dhcp `cachesize`→**0**。重启后运行期 `cache disabled`，方案要求的「禁止 Dnsmasq 缓存 DNS」生效（此前的 2048 缓存工作按用户决定撤销）。
- **第二 DNS（DDNS 域名返回真实 IP）**：采用 LuCI「DNS 设置」页的**第二DNS服务器**开关（`enable_custom_domain_dns_server=1` + `custom_domain_dns_server=223.5.5.5`，dnsmasq 侧，`server=/reason195.duckdns.org/223.5.5.5`）。验证：该域名返回真实 IP（13.251.105.66 / 2409:8a5c:...），不再被 fake-ip 劫持。
- **修正（2026-08-12）**：此前误用 `custom_name_policy`（nameserver-policy，clash DNS 引擎层）实现近似效果——那不是方案内容，且经实测在 0.47.156 下**未真正生效**（运行 yaml 无 nameserver-policy 段、无 reason195 条目）。已改回方案对应的 dnsmasq 侧开关，并关闭失效的 `custom_name_policy`；`custom_fakeip_filter` 则因后续发现的真实需求重新启用（见下节 9）。
- **GeoIP Dat**：`enable_geoip_dat` 0→**1**。
- **清理 Fallback 组**：禁用 `dns.google/dns-query`、`dns.cloudflare.com/dns-query`（方案要求无 fallback，非直连域名交远端解析）。
- **自动更新**：GEO/GeoIP/白名单数据库自动更新本就开启（每周，满足方案要求）；**配置本体的自动更新不适用**——当前是手动 YAML 路径（无订阅条目），方案三选一中的自动更新需改为订阅转换/覆写模块，为避免重蹈断网覆辙未切换。
- 全程带备份（`/root/bak-buffy/`）分步验证，未出现断网；重启后直连域名正常解析、代理域名仍 fake-ip、代理出口仍马来西亚。
- 说明：clash DNS 的 `ipv6: false`（方案在出站不支持 IPv6 时的标准做法）会过滤 AAAA——局域网内用域名访问路由器时只拿到 A 记录（DuckDNS 服务器地址），请直接使用 `192.168.1.1`；外网访问不受影响（手机用自己的 DNS 解析 AAAA）。

### 9. 刷机后验收与重大修复：provider 拉取全部 EOF（2026-08-12 追加）

刷机后的固件 OpenClash 无法拉取任何 provider（主订阅、规则源全部 `EOF`），全网断。逐层排查最终定位：

- **表象**：`[Provider] 优质服务商 pull error: Get "https://kaze1...": EOF`（主订阅+全部域名类规则源失败，仅 IP 直连的备用订阅成功）。
- **排除项**：核心二进制（裸跑对照试验）、nft 防火墙规则（清空规则后仍失败）、YAML 锚点（666OS 模板的 `&2/*2` 锚点结构、展开后仍失败）、TUN、IPv6 路由（补默认路由后 ping6 通）——均非根因。
- **根因（决定性证据）**：clash 的 SOCKS 出站完全正常（kaze1 经规则 DIRECT 得 403 可达），但 **clash DNS 对 kaze1 返回 fake-ip（198.18.0.128）**。provider 定义 `proxy: DIRECT` 拉取时域名经 respect-rules + fake-ip DNS 解析成 198.18.x.x，DIRECT 直连 fake-ip 必然 EOF；而普通连接走了规则（DIRECT 规则 → 真实 IP）所以正常。
- **修复（验证有效）**：启用 OpenClash 的 `custom_fakeip_filter`，把「路由器自身需直连」的域名加入 fake-ip-filter（强制解析真实 IP）：`+.aisaka-taiga.com`（主订阅）、`+.duckdns.org`（DDNS/acme）、`+.github.com`/`+.githubusercontent.com`/`+.githubassets.com`（规则源/面板下载）、`+.jsdelivr.net`（核心/Geo 下载）。
- **验证结果**：主订阅 19818B、备用 1836B 拉取成功，0 pull error；kaze1/duckdns/github 解析真实 IP、google 仍 fake-ip（分流正确）；baidu 200、google 200（经代理）、DuckDNS API 200（DDNS/acme 通路恢复）。
- 锚点排除：666OS 模板的 YAML 锚点/合并键曾高度嫌疑（展开后仍失败），实测**锚点非根因**——带锚点与展开版在修复后均验证可用。live 源配置保留固件烘焙的原始（带锚点）版本，与下次固件一致。

### 10. 订阅更新后 custom_fakeip_filter 持久性验证与自愈加固（2026-08-12 追加）

- **验证结论：更新订阅后修复依然生效**。模拟完整更新流程（重新下载 666OS YYDS 模板 → 注入机场订阅 URL → 替换 `config/MihomoPro.yaml` → 重启 OpenClash）后：运行 yaml 的 fake-ip-filter 自定义条目仍为 6 条、0 pull error、DNS 分流正常、出站正常。原因：`custom_fakeip_filter=1` 存于 uci（overlay），列表文件存于 `/etc/openclash/custom/`（overlay），`yml_change.sh` 每次生成配置时重新合并（`merge_list_from_file` 自带去重）。
- **已排查无风险的操作**：OpenClash stop/restart 的残留清理只删 `/tmp` 与 dnsmasq 配置（`dnsmasq_openclash_custom_domain.conf` 等），**不触碰 `/etc/openclash/custom/`**；`one_key_update`/`plugin_update` 只更新核心/插件，不重置 uci 配置；LuCI「更新配置」（`action_update_config`）走 `openclash.sh` → yml_change 重新合并；provider 节点更新只动 `proxy_provider/` 缓存。
- **自愈加固（rc.local）**：每次启动检查 `custom_fakeip_filter=1` 与列表文件存在性，被误删/改回 0 时自动恢复（内容与 `Files/etc/openclash/custom/openclash_custom_fake_filter.list` 一致）。已实测：删除列表 + 标志归 0 → 运行自愈块 → 列表重建、标志恢复 1 → 重启后运行 yaml 仍 6 条、0 错误。
- **刷机即自愈**：列表文件烘焙进 `/rom`（Files/ → rootfs），恢复出厂设置后 uci-defaults 重新执行 + `/rom` 文件保留，修复不丢。

### 7. 其他排查结论
- **SSH "密码错误" 根因**：非路由器故障，是 `sshpass` 在 Git Bash 下的 PTY 兼容问题。改用 OpenSSH `SSH_ASKPASS` 机制后 root/root 正常登录。
- **SSH 主机密钥变更告警**：known_hosts 里 192.168.1.1 的旧条目来自刷机前的旧固件，已清理（备份 `known_hosts.old`）。
- **cachesize 历史波动**（8000↔0）：OpenClash 自身管理行为，非人为。

---

## 二、固件化改动（本仓库）

### 软件包（`Config/GENERAL.txt`）
新增：
```
CONFIG_PACKAGE_ddns-scripts=y
CONFIG_PACKAGE_ddns-scripts-duckdns=y
CONFIG_PACKAGE_luci-app-ddns=y
CONFIG_PACKAGE_acme=y
```

### OpenClash 来源分支（`Scripts/Packages.sh`）
- `UPDATE_PACKAGE "openclash" "vernesong/OpenClash" "dev"` → **`master`**（稳定分支，与路由器已升级的 0.47.156 一致；已验证 master/dev/0.47.110/0.47.156 的默认配置逐字节相同，`93-buffy-openclash.sh` 完全兼容）。

### 配置文件（`Files/etc/config/`）
| 文件 | 改动 |
|---|---|
| `dhcp` | `cachesize`=**0**（按方案禁用 dnsmasq 缓存）；`quietdhcp 1`、`strictorder 1`、`rebind_domain cn.ntp.org.cn`（修复 DNS-rebind 误报）；SLAAC 混合 RA、静态租约（7 台设备） |
| `ddns` | `ip_interface` wan6→**pppoe-wan**（DDNS 修复），DuckDNS token |
| `network` | PPPoE 账号/密码、LAN 网段、IPv6 中继（wan6/modem） |
| `system` | 主机名 `OWRT`、时区 `CST-8`/`Asia/Shanghai`、NTP 国内服务器 |
| `acme` | **新增**：LE 证书配置（DNS-01 + DuckDNS，含 token），account_email 为真实邮箱 |
| `homeproxy` | 保留用户节点（edgetunnel）与自定义 DNS（未启用） |
| `upnpd` | 保留自定义 UUID / STUN（启用状态） |
| `ubootenv` / `cpufreq` / `autoreboot` / `fstab` / `openssl` / `partexp` / `mdmconfig` / `wireless` | 设备相关或含自定义值的配置，保留 |
| `crontabs/root` | 新增：00:00 续期 / 00:05 重载 uhttpd / 00:20 证书检查告警；周一面板周更（05:00 Zashboard / 06:00 Metacubexd，`openclash_download_dashboard.sh`） |

### 自定义项脚本（`Files/etc/uci-defaults/`，新增）
按「仓库只保留自定义项、其余默认选项由软件包自动生成」原则，把整文件覆盖改为**首次开机 uci-defaults 脚本**（默认选项随软件包版本自动继承，重置/重刷后同样生效）：

| 脚本 | 设置的自定义项 |
|---|---|
| `90-buffy-dropbear.sh` | 删除 `DirectInterface lan`（监听所有接口，外网 SSH 可达）；其余用 dropbear 包默认 |
| `91-buffy-uhttpd.sh` | `redirect_https=1` + 监听 443（自签证书首启自动生成，LE 证书签发后自动切换）；其余用 uhttpd 包默认 |
| `92-buffy-firewall.sh` | 新增 `Allow-WAN-SSH-v6`（tcp 22）/ `Allow-WAN-LuCI-v6`（tcp 80/443）两条 v6 放行规则 + `flow_offloading_hw`/`fullcone6` + wan 区域 `forward=DROP`；区域、默认规则及各软件包 include 均由包自行管理 |
| `93-buffy-openclash.sh` | `en_mode/operation_mode=fake-ip`、`redirect_dns=1`、`enable_respect_rules=1`、`log_level=error`、`china_ip_route=1`、`core_type=Meta`、`core_version=linux-arm64`、`github_address_mod`（镜像）、`enable_geoip_dat=1`、第二 DNS（`enable_custom_domain_dns_server=1` + `custom_domain_dns_server=223.5.5.5`，dnsmasq 侧）、`skip_proxy_address=1`、Meta sniffer、GEO/GeoIP/白名单自动更新、`disable_quic_go_gso`、dashboard 与 API 认证；dns_servers 等其余全部用包默认 |

> 说明：openclash 的 `enable`/`config_path` **不**在 uci-defaults 里设置——`rc.local` 检测到 `/etc/openclash/config/MihomoPro.yaml` 存在时才启用，避免空配置空转。`cachesize_dns`/`dnsmasq_cachesize` 为 OpenClash 运行时记账字段，不固化。

### 删除的冗余文件（与软件包默认值逐字节一致，软件包会自动生成）
用路由器本地 apk 仓库 `apk fetch` + `apk extract` 提取**同版本**包默认配置逐一比对后删除：

- `Files/etc/config/dropbear`、`uhttpd`、`firewall`、`openclash` —— 改为上方 uci-defaults 脚本
- `Files/etc/config/rpcd`、`etherwake`、`samba4`、`syncdial`、`luci`、`radius`（wpad 自带）、`sing-box` —— 与包默认逐字节一致
- `Files/etc/config/ubihealthd`、`wolultra` —— 空文件且无包归属
- `Files/etc/ppp/options`、`filter`、`chap-secrets` —— 与 ppp 包默认一致

### 启动脚本（`Files/etc/rc.local`）
- 每次开机重建 dnsmasq 备用上游 conf 文件（`/tmp` 重启即清）+ 重启 dnsmasq；
- 开机 ~90 秒后台触发证书自愈（首次开机即尝试签发 LE 证书）；
- 开机 ~30 秒后台触发首次引导（等 OpenClash 就绪 + 科学上网可用后自动更新 GEO 数据库 / 大陆白名单 / Zashboard / Metacubexd）。

### 新增脚本
- `Files/usr/share/buffy/cert_check.sh` —— 证书健康检查 + ntfy 告警（见上）。
- `Files/usr/share/buffy/first_boot_download.sh` —— 首次开机引导：等 OpenClash 启动完成、科学上网可用后，后台自动更新 GEO 数据库（GeoIP/GeoSite/ASN/Country，`openclash_geo.sh all`）、大陆白名单（chnroute v4/v6，`openclash_chnroute.sh`）、面板版本（Zashboard / Metacubexd，`openclash_download_dashboard.sh`）；成功写标记 `/etc/.openclash-bootstrap-done` 仅执行一次，失败下次开机重试。
- `Files/usr/lib/acme/client/dnsapi/dns_duckdns.sh` —— acme.sh 的 DuckDNS DNS-01 插件（acme 包不自带，需随固件补齐）。
- `Files/etc/openclash/custom/openclash_custom_domain_dns.list` —— 第二DNS服务器域名列表（`reason195.duckdns.org`，dnsmasq 侧，经 223.5.5.5 解析真实 IP）。
- **已删除** `openclash_custom_fake_filter.list` / `openclash_custom_domain_dns_policy.list` —— 包自带模板文件（luci-app-openclash 自带），旧方案残留；相关开关 `custom_fakeip_filter`/`custom_name_policy` 已关闭（包默认 0），不再烘焙以冻结模板。

---

## 三、固件开箱行为（编译刷机后）

1. **DNS**：dnsmasq 缓存按方案禁用（cachesize 0）；备用上游 223.5.5.5 / 119.29.29.29 / 2400:3200::1 自动就位；clash 异常时全屋 DNS 不中断（严格模式下正常时仍 100% 走 clash fake-ip）；`reason195.duckdns.org` 返回真实 IP（第二 DNS）。
2. **DDNS**：开机即向 DuckDNS 上报公网 IPv6（PPPoE 重拨自动跟进）。
3. **远程访问**：外网 `ssh root@reason195.duckdns.org` 与 `https://reason195.duckdns.org` 可用（防火墙已放行 v6）。
4. **HTTPS**：开机先用自签证书过渡，~90 秒后后台签发正式 LE 证书并自动切换，浏览器无告警；每日自动续期，失败推送 ntfy 告警。
5. **DNS-rebind**：`cn.ntp.org.cn` 等含内网 IP 的域名已放行，局域网 NTP 对时不再被误拦。
6. **首次开机自动更新**：等 OpenClash 启动完成、科学上网可用后，后台自动更新 GEO 数据库（GeoIP/GeoSite/ASN/Country）、大陆白名单（chnroute v4/v6）与面板版本（Zashboard / Metacubexd）；任一步失败下次开机自动重试，全部成功后不再重复（标记 `/etc/.openclash-bootstrap-done`，日志 `/tmp/first_boot_download.log`）。

---

## 四、GitHub Secrets 注入机制（2026-08-12 新增）

敏感值不再入库，改为**占位符 + CI 构建时注入**：

| Secret | 注入位置 | 说明 |
|---|---|---|
| `PPPOE_USERNAME` / `PPPOE_PASSWORD` | `Files/etc/config/network` | PPPoE 拨号账号密码 |
| `DDNS_TOKEN` | `Files/etc/config/ddns` + `Files/etc/config/acme` | DuckDNS token（两处同步） |
| `HP_ADDRESS` / `HP_UUID` | `Files/etc/config/homeproxy` | VLESS 节点地址 / UUID（address/tls_sni/ws_host 三处共用 HP_ADDRESS） |
| `MAIN_AIRPORT_SUB` / `BACKUP_AIRPORT_SUB` | `Scripts/Handles.sh`（构建时写入 MihomoPro.yaml） | 机场主 / 备用订阅地址（YYDS 模板中的「优质订阅源」「备用订阅源」占位符） |
| `ROUTER_ROOT_PASSWORD` | `Files/etc/shadow` | 生成 SHA-256 crypt 哈希（`openssl passwd -5`，与 OpenWrt `$5$` 格式一致）写入 root 行 |

**工作机制**：
- `Files/` 内以 `@@SECRET_NAME@@` 占位符替代明文；`Scripts/Settings.sh` 拷贝 `Files/` 后调用 `inject_secret()`（python3 字面替换，无正则/转义陷阱）注入；root 密码单独生成哈希写 shadow。
- 任何必需 secret **未设置时构建直接失败**（exit 1），且注入后有占位符残留检查——绝不产出带占位符的坏固件。
- `QCA-ALL.yml` 调用 `WRT-CORE.yml` 时 `secrets: inherit`，secrets 以环境变量传入。
- 已用含特殊字符（`&`/`|`/`\`）的密码在本地完整模拟注入流程验证：所有位置替换正确、无残留、shadow 行 9 字段格式完整。

---

## 五、注意事项

- **敏感信息**：全部敏感值已通过 GitHub Secrets 注入，仓库内无明文（`Files/etc/shadow` 保留出厂 root 密码哈希作为兜底，构建时被 `ROUTER_ROOT_PASSWORD` 覆盖）。请确保仓库为私有。
- **account_email**：已与路由器实时状态同步为 `reason195@gmail.com`（Let's Encrypt 到期提醒会发到该邮箱，非敏感值保留明文）。
- **仓库与路由器一致性**：已逐文件比对同步；`ddns`/`acme`/`network`/`system`/`rc.local` 与路由器实时状态字节级一致。`dhcp` 与 live 仅选项顺序差异（功能等价）；`crontabs/root` 未烧入 `coremark` 行（该包安装时自行添加）。
- **配置简化重构**（本次新增）：已用路由器本地 apk 仓库提取的同版本包默认配置，在隔离 UCI 环境（`uci -c` 包装器）中对 4 个 uci-defaults 脚本做了端到端验证——基线为纯包默认（`DirectInterface=lan`、`redirect_https=0`、wan `forward=REJECT`、`log_level=0`），运行后全部正确应用，`enable` 保持默认 0（避免空配置空转），`dns_servers` 等默认内容原样保留。
- **关于烘焙的凭据**：`Files/etc/dropbear/*_host_key` 仍烘焙了 SSH 主机密钥（每台用同一固件的设备共享同一套主机密钥）。如担心固件分发后的安全（同密钥可互信 MITM），建议删除——dropbear 首启会自动重新生成。root 密码已由 `ROUTER_ROOT_PASSWORD` secret 在构建时覆盖，刷机后为 secret 值。
- **OpenClash 升级后**：`disable_masq_cache=1` 是按方案设定的期望状态（cachesize 0）。若后续版本/设置把它改回 0，cachesize 会回升——此时确认是否仍符合方案意图。
- **自动更新说明**：配置本体（MihomoPro.yaml）是手动 YAML 路径，无订阅条目，无法自动更新；更新配置需手动在 OpenClash 中重新获取或重新编译固件（GEO/GeoIP/白名单数据库已每周自动更新）。
- **ntfy 订阅**：`https://ntfy.sh/buffy-reason195-cert`（网页直接订阅，或手机 App）。仅失败/临期时推送，不会刷屏。
- **IPv4 仍是 CGNAT**：外网访问依赖 IPv6，客户端需有 IPv6（手机蜂窝网络默认支持）。
