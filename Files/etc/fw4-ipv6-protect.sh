#!/bin/sh
# Protect public IPv6 on br-lan: atomically drop unsolicited external IPv6
# except link-local/ULA, ICMPv6, and Tailscale WireGuard (41641).
# (DHCPv6 client 546 communicates over link-local fe80::/10, already allowed by lan6_protect_local.)
nft list chain inet fw4 input_lan >/dev/null 2>&1 || exit 0
nft list chain inet fw4 input_lan 2>/dev/null | grep -q 'lan6_protect_drop' && exit 0
nft -f - <<'EOF' 2>/dev/null
insert rule inet fw4 input_lan meta nfproto ipv6 drop comment "lan6_protect_drop"
insert rule inet fw4 input_lan meta nfproto ipv6 udp dport 41641 accept comment "lan6_protect_ts"
insert rule inet fw4 input_lan meta nfproto ipv6 meta l4proto icmpv6 accept comment "lan6_protect_icmpv6"
insert rule inet fw4 input_lan meta nfproto ipv6 ip6 saddr { fe80::/10, fc00::/7 } accept comment "lan6_protect_local"
EOF
exit 0
