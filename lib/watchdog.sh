#!/usr/bin/env bash
# SG-VPN 守护进程：掉线自动重启 / 节点失效自动切换
SG_HOME="${SG_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
export SG_HOME
. "$SG_HOME/lib/common.sh"

INTERVAL="${WATCH_INTERVAL:-60}"
log "守护启动 探针间隔 ${INTERVAL}s  (PID $$)"
while true; do
  sleep "$INTERVAL"
  if ! is_running; then
    log "服务掉线 → 自动重启"
    sg_start
    continue
  fi
  if ! proxy_probe 12; then
    log "出口探针失败 → 自动切换节点"
    sg_heal || { log "自愈失败 → 重启核心"; sg_restart; }
  fi
done
