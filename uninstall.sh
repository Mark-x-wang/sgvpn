#!/usr/bin/env bash
# SG-VPN 插件卸载：停服务、停守护、停面板、清自启（保留订阅配置）
set -uo pipefail
SG_HOME="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
echo "== 停止服务 =="
"$SG_HOME/bin/sgvpn" watch stop 2>/dev/null
"$SG_HOME/bin/sgvpn" web stop 2>/dev/null
"$SG_HOME/bin/sgvpn" off 2>/dev/null
echo "== 清理自启 =="
systemctl --user disable --now sgvpn.service 2>/dev/null
( crontab -l 2>/dev/null | grep -v '# sgvpn' ) | crontab - 2>/dev/null
rm -f "$HOME/.config/systemd/user/sgvpn.service" 2>/dev/null
rm -f "$HOME/.local/bin/sgvpn" /usr/local/bin/sgvpn 2>/dev/null
echo "== 清理运行数据 =="
rm -rf "$SG_HOME/var" "$SG_HOME/etc/config.yaml" "$SG_HOME/sgvpn"
echo "完成。插件目录仍保留在 $SG_HOME（如需彻底删除: rm -rf $SG_HOME）"
