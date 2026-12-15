#!/bin/sh

CONFIG_FILE="$1"
[ -s "$CONFIG_FILE" ] || exit 0

. /usr/share/openclash/ruby.sh

# ruby_edit 的值按 Ruby 表达式执行，字符串必须自带引号。
# 注：Mihomo 新版核心已移除 global-client-fingerprint，改为下方为各 proxy-provider 注入 override.client-fingerprint。
# Ruby 4 的 INTEGER 节点不在插件白名单内；to_i 保持缓存大小为整数。
ruby_edit "$CONFIG_FILE" "['dns']['cache-size']" '"4096".to_i'
ruby_edit "$CONFIG_FILE" "['dns']['listen']" '"127.0.0.1:7874"'

# 单次 Ruby 进程完成全部 YAML 覆写（仅一次 YAML.load_file + YAML.dump，避免嵌入式路由重复解析）：
#   1) 移除废弃的 global-client-fingerprint，为各 proxy-providers 注入 override.client-fingerprint: chrome
#   2) 注入跨地区 url-test「自动选择」与 fallback「美国优先」（美国自动 → 自动选择 [→ 备用策略]）
#   3) 存在「备用服务商」时注入「备用自动」「备用策略」，并将「微软服务」首项固定为「备用策略」
#   4) 补齐 Tailscale 控制面/中继 fake-ip-filter + DIRECT 规则
#   5) 将 fake-ip-filter 切为 rule 模式：置顶 Google Play 下载域名返回 fake-ip 并走「谷歌服务」，
#      其余黑名单转为 real-ip（适配「主路由做网关 + 198.18.0.0/16 静态路由指向旁路由」架构）
ruby -ryaml -rYAML -I /usr/share/openclash -E UTF-8 -e '
  path = ARGV[0]
  data = YAML.load_file(path)
  exit 0 unless data.is_a?(Hash)

  # 1) 指纹覆写
  data.delete("global-client-fingerprint")
  if data["proxy-providers"].is_a?(Hash)
    data["proxy-providers"].each_value do |p|
      next unless p.is_a?(Hash)
      p["override"] ||= {}
      p["override"]["client-fingerprint"] ||= "chrome" if p["override"].is_a?(Hash)
    end
  end

  # 2) 代理组覆写：自动选择 / 美国优先 / 备用策略 / 微软服务
  groups = data["proxy-groups"]
  if groups.is_a?(Array)
    default = groups.find { |g| g.is_a?(Hash) && g["name"] == "默认代理" }
    if default && default["proxies"].is_a?(Array)
      members = default["proxies"].reject { |name| ["自动选择", "直接连接", "美国优先"].include?(name) }
      unless members.empty?
        filter = "^(?!.*(DIRECT|REJECT|直接连接|群|邀请|返利|循环|官网|客服|网站|网址|获取|订阅|流量|到期|机场|下次|版本|官址|备用|过期|已用|联系|邮箱|工单|贩卖|通知|倒卖|防止|国内|地址|频道|无法|说明|使用|提示|特别|访问|支持|教程|关注|更新|作者|加入|USE|USED|TOTAL|EXPIRE|EMAIL|Panel|Channel|Author))"
        auto = groups.find { |g| g.is_a?(Hash) && g["name"] == "自动选择" }
        unless auto
          auto = {
            "name" => "自动选择",
            "icon" => "https://github.com/Koolson/Qure/raw/master/IconSet/Color/Auto.png"
          }
          groups.unshift(auto)
        end
        auto["type"] = "url-test"
        auto["url"] = "https://www.google.com/generate_204"
        auto["interval"] = 180
        auto["tolerance"] = 50
        auto["timeout"] = 5000
        auto["lazy"] = false
        auto["expected-status"] = 204
        auto["empty-fallback"] = "DIRECT"
        auto["include-all"] = true
        auto["filter"] = filter
        auto.delete("proxies")

        # 美国优先：fallback(美国自动 → 自动选择 [→ 备用策略])。
        # 不能直接把「美国策略」放进 fallback：它是 select 组，Alive() 恒为 true。
        us_auto = groups.find { |g| g.is_a?(Hash) && g["name"] == "美国自动" }
        if us_auto
          us_first = groups.find { |g| g.is_a?(Hash) && g["name"] == "美国优先" }
          unless us_first
            us_first = {
              "name" => "美国优先",
              "icon" => "https://github.com/Koolson/Qure/raw/master/IconSet/Color/United_States.png"
            }
            groups.unshift(us_first)
          end
          us_first["type"] = "fallback"
          us_first["proxies"] = ["美国自动", "自动选择"]
          us_first["url"] = "https://www.google.com/generate_204"
          us_first["interval"] = 180
          us_first["timeout"] = 5000
          us_first["lazy"] = false
          us_first["expected-status"] = 204
          us_first["empty-fallback"] = "DIRECT"
          us_first.delete("tolerance")
          us_first.delete("include-all")
          us_first.delete("filter")
          first = "美国优先"
        else
          first = "自动选择"
        end

        # 「自动选择」同时作为兜底成员与手动选项保留，但不能重复出现在 select 组里
        extra = first == "自动选择" ? [] : ["自动选择"]
        tail = default["proxies"].include?("直接连接") ? ["直接连接"] : []
        default["proxies"] = [first] + members + extra + tail
      end
    end

    # 备用策略：单独聚合「备用服务商」（独享节点），含自动测速「备用自动」与手动选节点，
    # 并注入所有含「全球手动」的 select 策略组，方便将 GitHub/微软等服务一键切到独享节点。
    if data["proxy-providers"].is_a?(Hash) && data["proxy-providers"].key?("备用服务商")
      backup_auto = groups.find { |g| g.is_a?(Hash) && g["name"] == "备用自动" }
      unless backup_auto
        backup_auto = {
          "name" => "备用自动",
          "icon" => "https://github.com/Koolson/Qure/raw/master/IconSet/Color/Auto.png"
        }
        groups.push(backup_auto)
      end
      backup_auto["type"] = "url-test"
      backup_auto["use"] = ["备用服务商"]
      backup_auto["url"] = "https://www.google.com/generate_204"
      backup_auto["interval"] = 180
      backup_auto["tolerance"] = 50
      backup_auto["timeout"] = 5000
      backup_auto["lazy"] = false
      backup_auto["expected-status"] = 204
      backup_auto["empty-fallback"] = "DIRECT"
      backup_auto["hidden"] = true
      backup_auto.delete("proxies")
      backup_auto.delete("include-all")
      backup_auto.delete("filter")

      backup_select = groups.find { |g| g.is_a?(Hash) && g["name"] == "备用策略" }
      unless backup_select
        backup_select = {
          "name" => "备用策略",
          "icon" => "https://github.com/Koolson/Qure/raw/master/IconSet/Color/Server.png"
        }
        gm_idx = groups.index { |g| g.is_a?(Hash) && g["name"] == "全球手动" }
        gm_idx ? groups.insert(gm_idx, backup_select) : groups.push(backup_select)
      end
      backup_select["type"] = "select"
      backup_select["proxies"] = ["备用自动"]
      backup_select["use"] = ["备用服务商"]
      backup_select.delete("include-all")
      backup_select.delete("filter")

      # 美国优先追加「备用策略」为最后兜底：主订阅整体失效时仍可落到独享备用线路。
      us_first = groups.find { |g| g.is_a?(Hash) && g["name"] == "美国优先" }
      if us_first && us_first["proxies"].is_a?(Array) && !us_first["proxies"].include?("备用策略")
        us_first["proxies"] = us_first["proxies"] + ["备用策略"]
      end

      groups.each do |g|
        next unless g.is_a?(Hash) && g["type"] == "select" && g["proxies"].is_a?(Array)
        next if g["name"] == "备用策略" || g["proxies"].include?("备用策略")
        idx = g["proxies"].index("全球手动")
        next unless idx
        g["proxies"] = g["proxies"].dup
        g["proxies"].insert(idx, "备用策略")
      end

      # 微软服务固定走备用策略（profile.store-selected 仍尊重用户后续手动选择）
      ms = groups.find { |g| g.is_a?(Hash) && g["name"] == "微软服务" }
      if ms && ms["proxies"].is_a?(Array) && ms["proxies"].include?("备用策略")
        ms["proxies"] = ["备用策略"] + (ms["proxies"] - ["备用策略"])
      end
    end
  end

  # 3) Tailscale 控制面/中继域名必须拿到真实 IP 且直连；
  #    Google Play 下载/跳转域名在 rule 模式下置顶返回 fake-ip 并走「谷歌服务」代理。
  #    （主路由当网关 + 198.18.0.0/16 静态路由架构下，不再把 Telegram 注入 fake-ip-filter。）
  gp_rules = [
    ["DOMAIN-SUFFIX", "googleapis.cn"],
    ["DOMAIN-SUFFIX", "xn--ngstr-lra8j.com"],
    ["DOMAIN-SUFFIX", "gvt1.com"],
    ["DOMAIN-SUFFIX", "gvt2.com"],
    ["DOMAIN-SUFFIX", "gvt3.com"],
    ["DOMAIN", "dl.google.com"],
  ]
  dns = data["dns"]
  if dns.is_a?(Hash)
    old = Array(dns["fake-ip-filter"]).dup
    %w[+.tailscale.com +.tailscale.io +.tailscale.net].each do |d|
      old << d unless old.include?(d)
    end
    out = gp_rules.map { |t, d| "#{t},#{d},fake-ip" }
    append_rule = lambda { |r| out << r unless out.include?(r) }
    old.each do |item|
      s = item.to_s.strip
      next if s.empty? || s == "MATCH,fake-ip"
      if s.end_with?(",real-ip") || s.end_with?(",fake-ip")
        append_rule.call(s)
      elsif s.start_with?("rule-set:")
        s.sub(/^rule-set:/, "").split(",").each do |rs|
          rs = rs.strip
          append_rule.call("RULE-SET,#{rs},real-ip") unless rs.empty?
        end
      elsif s.start_with?("geosite:")
        s.sub(/^geosite:/, "").split(",").each do |gs|
          gs = gs.strip
          append_rule.call("GEOSITE,#{gs},real-ip") unless gs.empty?
        end
      elsif s.include?("*")
        wc = s.start_with?("+.") ? s.sub(/^\+\./, "*.") : (s.start_with?(".") ? "*#{s}" : s)
        append_rule.call("DOMAIN-WILDCARD,#{wc},real-ip")
      elsif s.start_with?("+.")
        append_rule.call("DOMAIN-SUFFIX,#{s.sub(/^\+\./, "")},real-ip")
      elsif s.start_with?(".")
        append_rule.call("DOMAIN-SUFFIX,#{s.sub(/^\./, "")},real-ip")
      else
        append_rule.call("DOMAIN,#{s},real-ip")
      end
    end
    out << "MATCH,fake-ip"
    dns["fake-ip-filter-mode"] = "rule"
    dns["fake-ip-filter"] = out
  end

  rules = data["rules"]
  if rules.is_a?(Array)
    group_names = Array(data["proxy-groups"]).map { |g| g.is_a?(Hash) ? g["name"] : nil }.compact
    target = group_names.include?("谷歌服务") ? "谷歌服务" : "默认代理"
    gp_rules.reverse_each do |t, d|
      prefix = "#{t},#{d},"
      rules.unshift("#{prefix}#{target}") unless rules.any? { |x| x.to_s.start_with?(prefix) }
    end
    %w[DOMAIN-SUFFIX,tailscale.com DOMAIN-SUFFIX,tailscale.io DOMAIN-SUFFIX,tailscale.net].reverse_each do |r|
      rules.unshift("#{r},DIRECT") unless rules.any? { |x| x.to_s.start_with?(r) }
    end
  end

  YAML.dump(data, path)
' "$CONFIG_FILE" 2>/dev/null || true

exit 0
