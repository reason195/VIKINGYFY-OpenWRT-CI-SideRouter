#!/bin/sh
# Protect public IPv6 on br-lan: drop unsolicited external IPv6 except ICMPv6,
# DHCPv6 client (546), and Tailscale WireGuard (41641).
nft list chain inet fw4 input_lan >/dev/null 2>&1 || exit 0
nft list chain inet fw4 input_lan 2>/dev/null | grep -q "lan6_protect_drop" && exit 0
nft insert rule inet fw4 input_lan meta nfproto ipv6 drop comment "lan6_protect_drop" 2>/dev/null
nft insert rule inet fw4 input_lan meta nfproto ipv6 udp dport { 546, 41641 } accept comment "lan6_protect_ts" 2>/dev/null
nft insert rule inet fw4 input_lan meta nfproto ipv6 meta l4proto icmpv6 accept comment "lan6_protect_icmpv6" 2>/dev/null
nft insert rule inet fw4 input_lan meta nfproto ipv6 ip6 saddr { fe80::/10, fc00::/7 } accept comment "lan6_protect_local" 2>/dev/null
exit 0
