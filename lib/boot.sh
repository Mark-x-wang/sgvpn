#!/usr/bin/env bash
# 开机引导：起核心 + 面板 + 守护，然后前台驻留（供 systemd/cron 调用）
SG_HOME="${SG_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
export SG_HOME
"$SG_HOME/bin/sgvpn" on
"$SG_HOME/bin/sgvpn" web start
"$SG_HOME/bin/sgvpn" watch start
if [ "${1:-}" = "--daemon" ]; then exit 0; fi
exec sleep infinity
