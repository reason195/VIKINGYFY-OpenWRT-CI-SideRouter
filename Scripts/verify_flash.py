#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
#
# verify_flash.py — 校验已刷入路由器的固件与本仓库 Files/ 的一致性（含 secret 脱敏）。
#
# 用法：
#   python3 Scripts/verify_flash.py                     # 默认 192.168.1.2 root/root（旁路由）
#   python3 Scripts/verify_flash.py --host 10.0.0.1 --user admin --password xxxx
#   ROUTER_HOST=... ROUTER_USER=... ROUTER_PASSWORD=... python3 Scripts/verify_flash.py
#
# 依赖：pip install paramiko（仅在本地运行，不会被编译进固件）。
#
# 比对逻辑：
#   1. 固件一致性：把 Files/ 下每个文件与路由器 /rom（只读出厂层）比对。
#      - 含 @@SECRET@@ 占位符的文件做脱敏比对（占位符匹配任意值【含空注入】，并检查无占位符泄漏）；
#      - 构建期会与包默认合并/追加的文件（shadow）按「本地内容须按序出现在路由器中」比对；
#      - uci-defaults 脚本首启即被消费，跳过（改由运行时 uci 状态体现）；
#      - 其余文件逐字节比对（CRLF/LF 归一化）；
#      - git 索引为 100755 的文件额外校验路由器 /rom 侧执行位（Windows 工作区读不到真实
#        权限位，故以 git 索引为准；曾因 644 烤入固件导致 proxy_watch cron 静默失败）。
#   2. 运行时漂移：/etc 与 /rom 的差异仅作提示（openclash/apk 会改写运行时文件，属正常）。
#   3. 关键运行时状态：OpenClash 核心/规则集/DNS/防火墙等抽查。
#
# 退出码：0 = 覆盖层、首启效果及 Clash 运行配置全部通过；1 = 不一致（一般运行时漂移不计入）。

import argparse
import errno
import os
import re
import shlex
import subprocess
import sys

try:
    import paramiko
except ImportError:
    paramiko = None

try:
    sys.stdout.reconfigure(encoding="utf-8")  # 避免 Windows GBK 控制台崩溃
except Exception:
    pass

SECRET_RE = re.compile(r"@@[A-Z0-9_]+@@")

# 首启即被 uci-defaults 消费，路由器上不存在（一致性由运行时 uci 状态体现）
SKIP_ON_ROUTER = {
    "etc/uci-defaults/90-buffy-dropbear.sh",
    "etc/uci-defaults/91-buffy-uhttpd.sh",
    "etc/uci-defaults/92-buffy-firewall.sh",
    "etc/uci-defaults/93-buffy-openclash.sh",
    "etc/uci-defaults/94-buffy-credentials.sh",
    "etc/uci-defaults/95-buffy-idle-services.sh",
    "etc/uci-defaults/96-tailscale-panel-fix.sh",
    "etc/uci-defaults/97-maofan-theme.sh",
}

# 构建期会与软件包默认配置合并/追加的文件：路由器上可能多出重复块或追加的包用户行。
# 比对方式退化为「本地每一行须按序出现在路由器文件中」（见 line_subset）。
MERGE_FILES = {
    "etc/shadow",  # 构建时追加 avahi/ntp/dbus/dnsmasq/logd/sing-box/ubus 等包用户
    # 构建时 Scripts/openclash_sub_domains.py 从 MihomoPro.yaml 推导订阅域名后追加，
    # 路由器侧比仓库多出自动生成的尾部条目（本地行仍按序全部就位）。
    "etc/openclash/custom/openclash_custom_fake_filter.list",
    "etc/openclash/custom/openclash_custom_domain_dns_policy.list",
}

# 连接管理：全程复用一条会话，但刚刷机重启后路由器 SSH/网络可能抖动导致会话死亡，
# 此时自动重连，避免后续命令全部读到空值、把「会话断了」误报成「固件不一致」。
_SSH = {}


def ssh_cli(force=False):
    if not force:
        cli = _SSH.get("cli")
        t = cli.get_transport() if cli is not None else None
        if t is not None and t.is_active():
            return cli
    for x in (_SSH.get("sftp"), _SSH.get("cli")):
        try:
            if x is not None:
                x.close()
        except Exception:
            pass
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(_SSH["host"], username=_SSH["user"], password=_SSH["password"],
                timeout=10, banner_timeout=10, auth_timeout=10)
    if not force:
        print("[warn] SSH 会话失效，已自动重连")
    _SSH["cli"], _SSH["sftp"] = cli, None
    return cli


def ssh_sftp():
    if _SSH.get("sftp") is None:
        _SSH["sftp"] = ssh_cli().open_sftp()
    return _SSH["sftp"]


def norm(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")


def local_bytes(files_dir: str, rel: str) -> bytes:
    with open(os.path.join(files_dir, rel), "rb") as f:
        return f.read()


def router_bytes(path: str):
    for attempt in range(2):
        try:
            with ssh_sftp().open(path, "rb") as f:
                return f.read()
        except IOError as ex:
            if getattr(ex, "errno", None) == errno.ENOENT:
                return None
            _SSH["sftp"] = None
            if attempt == 0:
                ssh_cli(force=True)
            else:
                return None
    return None


def git_index_mode(files_dir: str, rel: str):
    """读 git 索引记录的文件模式（Windows 工作区读不到真实权限位）；不在 git 仓库或未跟踪时返回 None。"""
    try:
        out = subprocess.run(
            ["git", "-C", os.path.dirname(files_dir), "ls-files", "-s", "--", f"Files/{rel}"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip()
        return out.split()[0] if out else None
    except Exception:
        return None


def mask_root_hash(line: str) -> str:
    """把 shadow root 行的密码哈希字段替换为固定 token（两侧同步，密码由 secret 注入，不可比对）。"""
    if line.startswith("root:"):
        parts = line.split(":")
        if len(parts) > 1:
            parts[1] = "HASH"
        return ":".join(parts)
    return line


def line_subset(local_lines, router_lines) -> bool:
    """local 是否按序出现在 router 中（允许 router 多出额外行，用于合并文件比对）。"""
    it = iter(router_lines)
    return all(any(line == r for r in it) for line in local_lines)


def compare_secret(local_text: str, router_text: str):
    """脱敏比对：占位符匹配任意值（含空——可选 secret 未配置时构建期置空）；额外检查路由器侧无 @@ 残留。"""
    pat = "^" + SECRET_RE.sub(r".*?", re.escape(local_text)) + "$"
    if re.search(pat, router_text, re.DOTALL):
        return "OK" if "@@" not in router_text else "FAIL(占位符泄漏)"
    return "FAIL(结构不一致)"


def compare_file(files_dir: str, rel: str):
    lb = norm(local_bytes(files_dir, rel))
    rb = router_bytes("/rom/" + rel)
    if rb is None:
        return "SKIP(路由器无此文件)", f"路由器出厂层不存在 /rom/{rel}"
    rb = norm(rb)

    if rel in MERGE_FILES:
        lt = lb.decode("utf-8", "replace").split("\n")
        rt = rb.decode("utf-8", "replace").split("\n")
        if rel == "etc/shadow":
            lt = [mask_root_hash(x) for x in lt]
            rt = [mask_root_hash(x) for x in rt]
        if line_subset(lt, rt):
            extra = len(rt) - len(lt)
            return "OK(合并)", f"本地 {len(lt)} 行全部就位" + (f"，路由器多 {extra} 行（包默认追加）" if extra > 0 else "")
        missing = [x for x in lt if x not in rt]
        if missing:
            return "FAIL(合并)", "缺失行: " + " | ".join(x[:60] for x in missing[:5])
        return "FAIL(合并)", "行顺序不一致（所有本地行均存在但相对顺序不符）"

    lt = lb.decode("utf-8", "replace")
    rt = rb.decode("utf-8", "replace")

    if SECRET_RE.search(lt):
        status = compare_secret(lt, rt)
        return status, "secret 占位符已注入、结构一致" if status == "OK" else ""

    if lb == rb:
        return "OK", "逐字节一致"

    for i, (a, b) in enumerate(zip(lb, rb)):
        if a != b:
            return "FAIL(内容差异)", f"首个差异 @字节 {i}: 本地={lb[max(0,i-24):i+24]!r} 路由器={rb[max(0,i-24):i+24]!r}"
    return "FAIL(长度差异)", f"本地 {len(lb)} 字节 vs 路由器 {len(rb)} 字节"


def run(cmd, timeout=15):
    try:
        _, out, err = ssh_cli().exec_command(cmd, timeout=timeout)
        return out.read().decode("utf-8", "replace").strip(), err.read().decode("utf-8", "replace").strip()
    except Exception as ex:
        # 下一次调用会因 transport 失活触发重连；本次先如实报告错误
        return "", f"EXEC-ERR: {ex}"


def uci_dump(config):
    """解析 `uci show <config>` 输出为 key -> value（多值 list 项返回 list）。"""
    out, _ = run(f"uci show {config} 2>/dev/null", timeout=20)
    d = {}
    for line in out.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals = re.findall(r"'([^']*)'", v)
        d[k] = vals if len(vals) > 1 else (vals[0] if vals else v)
    return d


def find_named_section(d, type_prefix, name):
    """按 name 选项定位匿名段（如 firewall rule/zone），返回段 key（含索引）。"""
    for k, v in d.items():
        m = re.match(rf"^{re.escape(type_prefix)}\[(\d+)\]\.name$", k)
        if m and v == name:
            return f"{type_prefix}[{m.group(1)}]"
    return None


RUNTIME_CHECKS = [
    ("固件版本", "cat /etc/openwrt_release"),
    ("内核", "uname -a"),
    ("OpenClash 关键项", "uci show openclash 2>/dev/null | grep -E 'en_mode|operation_mode|redirect_dns|enable_respect_rules|core_type|core_version|github_address_mod|enable_geoip_dat|skip_proxy_address|bypass_gateway_compatible|disable_masq_cache|custom_fakeip_filter|china_ip_route|log_level|enable=|config_path'"),
    ("核心与规则集", "ls -la /etc/openclash/core/clash_meta 2>/dev/null; ls /etc/openclash/rule_provider/ 2>/dev/null | wc -l; wc -c /etc/openclash/config/MihomoPro.yaml 2>/dev/null"),
    ("clash 进程与端口", "pidof clash; netstat -tln 2>/dev/null | grep -E ':(9090|7890|7891|7893|7874)'"),
    ("开机自检", "ls -la /etc/.openclash-bootstrap-done 2>/dev/null; cat /tmp/boot_selfcheck.log 2>/dev/null | tail -3"),
    ("dnsmasq 关键项", "uci get dhcp.@dnsmasq[0].cachesize; uci get dhcp.@dnsmasq[0].strictorder; uci get dhcp.@dnsmasq[0].quietdhcp; uci get dhcp.@dnsmasq[0].rebind_domain; uci get dhcp.@dnsmasq[0].authoritative; cat /tmp/dnsmasq.*.d/60-fallback.conf 2>/dev/null"),
    ("旁路由转发就位", "uci show network.lan; uci show dhcp.lan; ip -4 route show default; sysctl -n net.ipv4.ip_forward net.ipv4.conf.all.rp_filter 2>/dev/null"),
    ("防火墙", "uci show firewall | grep -E '@zone|forward=|flow_offloading|fullcone'; nft list table inet fw4 >/dev/null 2>&1 && echo 'fw4 表已加载' || echo 'fw4 表缺失'"),
    ("uhttpd", "uci show uhttpd 2>/dev/null | grep -E 'redirect_https|listen_https'"),
    ("运行时 crontab", "cat /etc/crontabs/root 2>/dev/null"),
]


def check_dns_servers(d):
    expected = [
        ("1", "udp", "119.29.29.29", "default"),
        ("1", "udp", "223.5.5.5", "default"),
        ("1", "https", "dns.cloudflare.com/dns-query", "nameserver"),
        ("1", "https", "dns.google/dns-query", "nameserver"),
    ]
    sections = sorted(
        (key for key in d if re.fullmatch(r"openclash\.@dns_servers\[\d+\]", key)),
        key=lambda key: int(key.split("[")[1][:-1]),
    )
    actual = [tuple(d.get(f"{key}.{opt}") for opt in ("enabled", "type", "ip", "group"))
              for key in sections]
    if actual == expected and all(d[key] == "dns_servers" for key in sections):
        return []
    return [f"dns_servers 期望 {expected} 实得 {actual}"
            "（检查 uci set 是否为单参数 key=value，且没有空段或字面引号）"]


def check_openclash_runtime():
    pids, error = run("pidof clash")
    if error or not re.fullmatch(r"\d+", pids):
        return False, "无法确定唯一 Clash 进程: " + (error or pids or "未运行")
    cmdline = router_bytes(f"/proc/{pids}/cmdline")
    if not cmdline:
        return False, "无法读取 Clash 进程参数"
    args = cmdline.decode("utf-8", "replace").rstrip("\0").split("\0")
    if "-f" not in args or args.index("-f") + 1 >= len(args):
        return False, "Clash 进程参数缺少 -f 配置路径"
    config_path = args[args.index("-f") + 1]
    # UCI config_path 指向订阅原稿；只有进程的 -f 才是经过覆写的运行配置。
    ruby = '''
v = YAML.load_file(ARGV[0])
# Mihomo 新版核心已移除顶层 global-client-fingerprint，改为各 proxy-provider 注入 override.client-fingerprint。
providers = v['proxy-providers']
bad_providers = providers.is_a?(Hash) ? providers.select { |_, p| p.is_a?(Hash) && p.dig('override', 'client-fingerprint') != 'chrome' }.keys : []
fp_ok = !v.key?('global-client-fingerprint') && bad_providers.empty?
puts(fp_ok ? 'PASS client-fingerprint' : "FAIL client-fingerprint: global=#{v['global-client-fingerprint'].inspect} bad_providers=#{bad_providers.inspect}")
expected = [
  [['dns', 'cache-size'], 4096],
  [['dns', 'listen'], '127.0.0.1:7874'],
  [['dns', 'respect-rules'], true],
  [['dns', 'nameserver'], ['https://dns.cloudflare.com/dns-query', 'https://dns.google/dns-query']],
  [['dns', 'default-nameserver'], ['119.29.29.29', '223.5.5.5']]
]
expected.each do |path, wanted|
  actual = path.reduce(v) { |node, key| node.is_a?(Hash) ? node[key] : nil }
  if actual == wanted
    puts "PASS #{path.join('.')}"
  else
    puts "FAIL #{path.join('.')}: expected=#{wanted.inspect} actual=#{actual.inspect}"
  end
end
# 订阅源域名必须返回真实 IP 且走国内 DoH 直连，否则首启拉订阅会死锁（兼容 blacklist 与 rule 两种格式）。
fake_filter = Array(v.dig('dns', 'fake-ip-filter'))
required_fake = ['+.tohno-0.top', '+.de5.net', '+.catalog.openclaw.ai', '+.miwifi.com', '+.market.xiaomi.com']
missing_fake = required_fake.reject do |d|
  bare = d.delete_prefix('+.')
  fake_filter.include?(d) || fake_filter.include?("DOMAIN-SUFFIX,#{bare},real-ip")
end
puts(missing_fake.empty? ? 'PASS dns.fake-ip-filter' : "FAIL dns.fake-ip-filter: missing=#{missing_fake.inspect}")
policy = v.dig('dns', 'nameserver-policy') || {}
direct_dns = ['https://doh.pub/dns-query', 'https://dns.alidns.com/dns-query']
required_domains = ['+.tohno-0.top', '+.de5.net']
covered = required_domains.select do |domain|
  policy.any? do |key, servers|
    key.to_s.split(',').map(&:strip).include?(domain) && (Array(servers) & direct_dns).any?
  end
end
missing_policy = required_domains - covered
puts(missing_policy.empty? ? 'PASS dns.nameserver-policy' : "FAIL dns.nameserver-policy: missing=#{missing_policy.inspect}")
# Google Play 下载/跳转域名必须排在 geosite:cn 之前并走境外 DoH。
policy_entries = policy.to_a
cn_idx = policy_entries.index { |key, _| key.to_s.split(',').map(&:strip).include?('geosite:cn') }
overseas_dns = ['https://dns.cloudflare.com/dns-query', 'https://dns.google/dns-query']
gp_domains = ['+.googleapis.cn', '+.xn--ngstr-lra8j.com', '+.gvt1.com', 'dl.google.com']
missing_gp = gp_domains.reject do |domain|
  idx = policy_entries.index do |key, servers|
    key.to_s.split(',').map(&:strip).include?(domain) && (Array(servers) & overseas_dns).any?
  end
  idx && (cn_idx.nil? || idx < cn_idx)
end
puts(missing_gp.empty? ? 'PASS dns.nameserver-policy.google-play' : "FAIL dns.nameserver-policy.google-play: missing_or_after_cn=#{missing_gp.inspect}")
# 默认代理首项：存在「美国自动」时走「美国优先」fallback，否则回退「自动选择」。
groups = Array(v['proxy-groups'])
default = groups.find { |g| g.is_a?(Hash) && g['name'] == '默认代理' }
us_auto = groups.find { |g| g.is_a?(Hash) && g['name'] == '美国自动' }
us_first = groups.find { |g| g.is_a?(Hash) && g['name'] == '美国优先' }
expected_first = us_auto ? '美国优先' : '自动选择'
us_proxies = us_first ? Array(us_first['proxies']) : []
default_ok = default && Array(default['proxies']).first == expected_first &&
             (!us_auto || (us_first && us_first['type'] == 'fallback' &&
                           (us_proxies == ['美国自动', '自动选择'] || us_proxies == ['美国自动', '自动选择', '备用策略'])))
puts(default_ok ? 'PASS proxy-groups.default-auto' : "FAIL proxy-groups.default-auto: 期望首项 #{expected_first}，实得 #{default && Array(default['proxies']).first.inspect}")
auto = groups.find { |g| g.is_a?(Hash) && g['name'] == '自动选择' }
auto_ok = auto && auto['type'] == 'url-test' && auto['include-all'] == true \
          && auto['filter'].to_s.include?('DIRECT') && auto['filter'].to_s.include?('REJECT')
puts(auto_ok ? 'PASS proxy-groups.auto-select' : "FAIL proxy-groups.auto-select: type=#{auto && auto['type'].inspect} include-all=#{auto && auto['include-all'].inspect} filter=#{auto && auto['filter'].inspect}")
puts 'CHECK_COMPLETE'
'''
    out, error = run("ruby -ryaml -rYAML -I /usr/share/openclash -E UTF-8 -e "
                     + shlex.quote(ruby) + " " + shlex.quote(config_path), timeout=30)
    lines = out.splitlines()
    ok = (not error and len(lines) == 12 and lines[-1] == "CHECK_COMPLETE"
          and all(line.startswith("PASS ") for line in lines[:-1]))
    return ok, f"配置={config_path}; " + "; ".join(lines) + (f"; {error}" if error else "")


def check_uci_defaults():
    """校验首启脚本的运行时效果，返回 [(脚本, ok, 详情)]。"""
    results = []

    # 90-buffy-dropbear.sh：解绑接口监听（旁路由只有 br-lan，解绑后仍只听本机地址）
    d = uci_dump("dropbear")
    bound = [k for k in d if "Interface" in k]
    results.append(("90-buffy-dropbear.sh", not bound,
                    "Interface/DirectInterface 已解绑" if not bound else f"仍存在接口绑定: {bound}"))

    # 91-buffy-uhttpd.sh：关掉 HTTP→HTTPS 强制跳转（本机已无可信证书，LAN 直接走 HTTP）
    d = uci_dump("uhttpd")
    rh = d.get("uhttpd.main.redirect_https")
    lh = d.get("uhttpd.main.listen_https")
    ok = rh is None
    results.append(("91-buffy-uhttpd.sh", ok,
                    f"redirect_https={rh!r}(应为None，即无强制跳转) "
                    f"listen_https={lh!r}(沿用软件包默认，仅记录)"))

    # 92-buffy-firewall.sh：硬件流卸载 + 清除引用已删除接口的 wan 区域/规则 + 清掉 fullcone 残留
    fw_uci = uci_dump("firewall")
    d = fw_uci
    fo = d.get("firewall.@defaults[0].flow_offloading")
    foh = d.get("firewall.@defaults[0].flow_offloading_hw")
    fc6 = d.get("firewall.@defaults[0].fullcone6")
    fc = d.get("firewall.@defaults[0].fullcone")
    lan_sec = find_named_section(d, "firewall.@zone", "lan")
    lan_fwd = d.get(f"{lan_sec}.forward") if lan_sec else None
    # 旁路由没有 wan/wan6 接口：残留的 wan 区域或 src='wan' 规则会让 fw4 引用不存在的接口，
    # 整张表加载失败 → 客户端全断，所以「已清除」本身就是必须成立的断言。
    # fullcone/fullcone6 同理：fullconenat-sonic 扩展已移出固件（fullcone6 是旧镜像写的，
    # fullcone 是 ImmortalWrt 出厂 @defaults 自带的），留着就是指向不存在表达式的开关。
    wan_left = find_named_section(d, "firewall.@zone", "wan")
    wan_rules = [k for k in d if k.endswith(".src") and d[k] == "wan"]
    ok = (fo == "1" and foh == "1" and fc6 is None and fc is None
          and lan_fwd == "ACCEPT" and wan_left is None and not wan_rules)
    results.append(("92-buffy-firewall.sh", ok,
                    f"flow_offloading={fo} hw={foh} fullcone={fc or '已清除'} fullcone6={fc6 or '已清除'} "
                    f"lan.forward={lan_fwd} "
                    f"wan区域残留={'有' if wan_left else '无'} wan规则残留={len(wan_rules)}"))

    # 93-buffy-openclash.sh：核心/规则/订阅/时刻表/凭据等运行时选项
    d = uci_dump("openclash")
    expected = {
        "en_mode": "fake-ip", "operation_mode": "fake-ip", "redirect_dns": "1",
        "enable_respect_rules": "1", "log_level": "error", "china_ip_route": "1",
        "core_type": "Meta", "core_version": "linux-arm64",
        "github_address_mod": "https://testingcf.jsdelivr.net/", "enable_geoip_dat": "1",
        "custom_fakeip_filter": "1", "skip_proxy_address": "1",
        "bypass_gateway_compatible": "1",
        "enable_custom_dns": "1", "custom_name_policy": "1",
        "ipv6_enable": "0", "ipv6_dns": "0",
        "append_wan_dns": "0", "append_default_dns": "0",
        "enable_redirect_dns": "1", "store_fakeip": "1", "dnsmasq_noresolv": "1",
        "enable_meta_sniffer": "1", "enable_meta_sniffer_pure_ip": "1",
        "geo_auto_update": "1", "geoip_auto_update": "1", "geosite_auto_update": "1",
        "geoasn_auto_update": "1", "chnr_auto_update": "1",
        "disable_quic_go_gso": "1", "default_dashboard": "zashboard",
        "chnr_custom_url": "https://ispip.clang.cn/all_cn.txt",
        "chnr6_custom_url": "https://ispip.clang.cn/all_cn_ipv6.txt",
    }
    for name, hour in (("geo", "0"), ("geosite", "2"), ("geoip", "1"), ("geoasn", "3"), ("chnr", "4")):
        expected[f"{name}_update_day_time"] = hour
        expected[f"{name}_update_week_time"] = "1"
    mism = [f"{k}: 期望{v!r}≠实际{d.get('openclash.config.' + k)!r}"
            for k, v in expected.items() if d.get("openclash.config." + k) != v]
    mism.extend(check_dns_servers(d))
    mod_sec = find_named_section(d, "openclash.@config_overwrite", "OC_SelfHeal_AntiLeak")
    if not (mod_sec and d.get(mod_sec + ".enable") == "1" and d.get(mod_sec + ".type") == "file"):
        mod_enable = d.get(mod_sec + ".enable") if mod_sec else None
        mism.append(f"覆写模块 OC_SelfHeal_AntiLeak 未登记/未启用（enable={mod_enable!r}）")
    dash_pw = d.get("openclash.config.dashboard_password")
    api_sec = "openclash.@authentication[0]"
    api_en = d.get(f"{api_sec}.enabled")
    api_user = d.get(f"{api_sec}.username")
    api_pw = d.get(f"{api_sec}.password")
    # 凭据由 luci-app-openclash 自带 uci-defaults 首启随机生成（本仓库不自造），
    # 故只校验「已生成且非空」，不绑定具体值（用户可在 LuCI 里改）。
    if not dash_pw:
        mism.append("dashboard_password: 为空（luci-app-openclash 首启应生成）")
    if api_en != "1" or not api_user or not api_pw:
        mism.append(f"authentication: enabled={api_en!r} username={api_user!r} password空={not api_pw}")
    # 旧版仓库脚本自造值为 username=clash（小写）+ 24 位 hex；非空校验挡不住它，
    # 而该值存在会让上游永不重新生成，故单独提示迁移（93-buffy-openclash.sh）未生效。
    if api_user == "clash" and re.fullmatch(r"[0-9a-fA-F]{24}", api_pw or ""):
        mism.append("authentication: 仍为旧版自造值（clash + 24 位 hex），"
                    "93-buffy-openclash.sh 的迁移未生效")
    creds, _ = run("cat /etc/openclash-credentials.txt 2>/dev/null", timeout=10)
    if not creds:
        mism.append("/etc/openclash-credentials.txt: 不存在"
                    "（/etc/init.d/buffy-credentials 每次开机生成，全新刷机首启由 rc.local 兜底）")
    else:
        cred_dash = re.search(r"^dashboard_password: (\S+)$", creds, re.M)
        cred_api = re.search(r"^api_password: (\S+)$", creds, re.M)
        if not cred_dash or cred_dash.group(1) != dash_pw:
            mism.append("credentials 与 uci dashboard_password 不一致")
        if not cred_api or cred_api.group(1) != api_pw:
            mism.append("credentials 与 uci api_password 不一致")
    ok = not mism
    results.append(("93-buffy-openclash.sh", ok, "全部选项一致" if ok else "; ".join(mism[:5])))

    # 94-buffy-credentials.sh：enable /etc/init.d/buffy-credentials（每次开机刷新凭据快照）。
    # 背景（2026-09-29 实证）：/etc/rc.local 位于 /lib/upgrade/keep.d/base-files-essential，
    # sysupgrade 永久保留 → 实机 /etc/rc.local 可能仍是旧版，写在新版 rc.local 里的开机钩子
    # 在已刷机的路由器上从不执行。故正式落点改为 /etc/init.d/（不在 keep.d，新文件必随固件投放）；
    # 而 /etc/rc.d/ 同样不在 keep.d，升级后 overlay 重建会丢软链，必须由本 uci-defaults 重建。
    init_ok, _ = run("test -x /etc/init.d/buffy-credentials && echo ok", timeout=10)
    link_ok, _ = run("test -L /etc/rc.d/S99buffy-credentials && echo ok", timeout=10)
    ok = init_ok == "ok" and link_ok == "ok"
    results.append(("94-buffy-credentials.sh", ok,
                    "init 脚本可执行、S99 软链已建立" if ok else
                    f"/etc/init.d/buffy-credentials 可执行={'✓' if init_ok == 'ok' else '✗'} "
                    f"/etc/rc.d/S99buffy-credentials 软链={'✓' if link_ok == 'ok' else '✗'}"
                    "（应由 94-buffy-credentials.sh enable 建立）"))

    idle, error = run(
        'for s in wpad relayd radius odhcpd router-tool; do '
        '[ -x "/etc/init.d/$s" ] || continue; '
        'if /etc/init.d/$s enabled; then echo "enabled=$s"; fi; '
        'done; '
        'pidof wpad hostapd wpa_supplicant relayd radius radiusd odhcpd router-tool; '
        'echo CHECK_COMPLETE', timeout=20)
    ok = not error and idle == "CHECK_COMPLETE"
    results.append(("95-buffy-idle-services.sh", ok,
                    "五项服务均未启用、未运行" if ok else f"停用服务检查异常: {idle}; {error}"))

    # 96-tailscale-panel-fix.sh：Tailscale 面板包存在时，校验 helper 补丁、fw4 SNAT include 与日志页 ACL
    ts_out, ts_err = run(
        'if [ ! -x /usr/sbin/tailscale_helper ]; then echo SKIP_NO_PANEL; else '
        'grep -q "TS_IP4=" /usr/sbin/tailscale_helper && echo helper_ok || echo helper_missing; '
        'test -x /etc/fw4-ts-snat.sh && echo snat_exec_ok || echo snat_exec_missing; '
        'if [ -f /usr/share/rpcd/acl.d/luci-app-tailscale.json ]; then '
        'grep -q \'"/sbin/logread"\' /usr/share/rpcd/acl.d/luci-app-tailscale.json && '
        'grep -q \'"/usr/libexec/logread-ubox"\' /usr/share/rpcd/acl.d/luci-app-tailscale.json && echo acl_ok || echo acl_missing; '
        'else echo acl_ok; fi; fi; echo CHECK_COMPLETE', timeout=15)
    ts_lines = ts_out.splitlines()
    if ts_err or not ts_lines or ts_lines[-1] != "CHECK_COMPLETE":
        results.append(("96-tailscale-panel-fix.sh", False, f"检查异常: {ts_out}; {ts_err}"))
    elif ts_lines[0] == "SKIP_NO_PANEL":
        results.append(("96-tailscale-panel-fix.sh", True, "未安装 Tailscale 面板包，跳过"))
    else:
        ts_issues = []
        if "helper_ok" not in ts_lines:
            ts_issues.append("tailscale_helper 缺少 TS_IP4 补丁")
        if "snat_exec_ok" not in ts_lines:
            ts_issues.append("/etc/fw4-ts-snat.sh 不可执行")
        if (fw_uci.get("firewall.ts_snat") != "include"
                or fw_uci.get("firewall.ts_snat.type") != "script"
                or fw_uci.get("firewall.ts_snat.path") != "/etc/fw4-ts-snat.sh"):
            ts_issues.append("firewall.ts_snat include 缺失或配置不符")
        if "acl_ok" not in ts_lines:
            ts_issues.append("luci-app-tailscale ACL 缺少 /sbin/logread read 权限")
        ok = not ts_issues
        results.append(("96-tailscale-panel-fix.sh", ok,
                        "helper 补丁、fw4 SNAT include 与日志页 ACL 均已就位" if ok else "; ".join(ts_issues)))

    # 97-maofan-theme.sh：MaoFan 主题已激活
    luci = uci_dump("luci")
    theme_base = luci.get("luci.main.mediaurlbase")
    theme_reg = luci.get("luci.themes.Maofan")
    ok = theme_base == "/luci-static/maofan" and theme_reg == "/luci-static/maofan"
    results.append(("97-maofan-theme.sh", ok,
                    f"mediaurlbase={theme_base!r} Maofan={theme_reg!r}"))

    return results


def main():
    ap = argparse.ArgumentParser(description="校验已刷入固件与本仓库 Files/ 的一致性")
    ap.add_argument("--host", default=os.environ.get("ROUTER_HOST", "192.168.1.2"))
    ap.add_argument("--user", default=os.environ.get("ROUTER_USER", "root"))
    ap.add_argument("--password", default=os.environ.get("ROUTER_PASSWORD", "root"))
    ap.add_argument("--files", default=None, help="Files/ 目录路径（默认脚本同级的 ../Files）")
    args = ap.parse_args()

    files_dir = args.files or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Files")
    files_dir = os.path.abspath(files_dir)
    if not os.path.isdir(files_dir):
        print(f"ERROR: 找不到 Files/ 目录: {files_dir}")
        return 2

    _SSH.update({"host": args.host, "user": args.user, "password": args.password})
    print(f"== 连接 {args.user}@{args.host} ==")
    try:
        ssh_cli(force=True)
    except Exception as ex:
        print(f"ERROR: SSH 连接失败: {ex}")
        return 2

    print("\n===== 1. Files/ vs /rom（固件一致性） =====")
    failures = 0
    for dirpath, _, files in os.walk(files_dir):
        for fn in files:
            rel = os.path.relpath(os.path.join(dirpath, fn), files_dir).replace(os.sep, "/")
            if rel in SKIP_ON_ROUTER:
                print(f"[SKIP] {rel}  (uci-defaults 首启已消费)")
                continue
            status, detail = compare_file(files_dir, rel)
            # 执行位校验：git 索引 755 的文件，路由器 /rom 侧也必须可执行
            if status.startswith("OK") and git_index_mode(files_dir, rel) == "100755":
                try:
                    if not ssh_sftp().stat("/rom/" + rel).st_mode & 0o111:
                        status, detail = "FAIL(无执行位)", "git 索引为 100755，但路由器 /rom 侧不可执行（cron 直接执行会 rc=126 静默失败）"
                except IOError:
                    pass  # /rom 无此文件，内容比对已报告
            mark = "✅" if status.startswith("OK") else "❌"
            print(f"{mark} [{status:<12}] {rel}")
            if detail:
                print(f"        {detail}")
            if not status.startswith("OK"):
                failures += 1

    print("\n===== 2. uci-defaults 运行时效果（首启已消费的脚本） =====")
    for script, ok, detail in check_uci_defaults():
        print(f"{'✅' if ok else '❌'} [{script}] {detail}")
        if not ok:
            failures += 1

    print("\n===== 3. Clash 实际运行配置 =====")
    ok, detail = check_openclash_runtime()
    print(f"[{'PASS' if ok else 'FAIL'}] {detail}")
    if not ok:
        failures += 1

    print("\n===== 4. 运行时状态抽查 =====")
    for label, cmd in RUNTIME_CHECKS:
        o, e = run(cmd)
        print(f"--- {label}\n{o}" + (f"\n[stderr] {e}" if e else ""))

    print("\n===== 5. /etc vs /rom（运行时漂移，仅提示） =====")
    for dirpath, _, files in os.walk(files_dir):
        for fn in files:
            rel = os.path.relpath(os.path.join(dirpath, fn), files_dir).replace(os.sep, "/")
            if rel in SKIP_ON_ROUTER:
                continue
            rom, etc = router_bytes("/rom/" + rel), router_bytes("/" + rel)
            if rom is None:
                continue
            if etc is None:
                print(f"[!] {rel} 出厂有但运行时被删")
            elif norm(rom) != norm(etc):
                print(f"[~] {rel} 运行时与出厂不同（openclash/apk 改写，属正常）")

    try:
        if _SSH.get("sftp") is not None:
            _SSH["sftp"].close()
        if _SSH.get("cli") is not None:
            _SSH["cli"].close()
    except Exception:
        pass

    print("\n===== 汇总 =====")
    if failures:
        print(f"[FAIL] 固件校验：{failures} 项不一致（详见第 1/2/3 节）")
        return 1
    print("[PASS] 固件校验：全部通过（Files/ 覆盖层 + 首启效果 + Clash 运行配置）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
