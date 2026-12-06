#!/usr/bin/env bash
# SG-VPN 公共函数库
set -uo pipefail

SG_HOME="${SG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SG_ETC="$SG_HOME/etc"
SG_VAR="$SG_HOME/var"
SG_BIN="$SG_HOME/bin"
SG_CORE="$SG_HOME/core/mihomo"
SG_CONF="$SG_ETC/config.yaml"
SG_PID="$SG_VAR/mihomo.pid"
SG_LOG="$SG_VAR/mihomo.log"
SG_NODES="$SG_VAR/nodes.json"

[ -f "$SG_ETC/profile.conf" ] && . "$SG_ETC/profile.conf"

API="http://127.0.0.1:${API_PORT:-9090}"

c_g() { printf '\033[32m%s\033[0m' "$*"; }
c_r() { printf '\033[31m%s\033[0m' "$*"; }
c_y() { printf '\033[33m%s\033[0m' "$*"; }
c_b() { printf '\033[36m%s\033[0m' "$*"; }
log()  { echo "[$(date '+%H:%M:%S')] $*"; }
die()  { echo "$(c_r '[错误]') $*" >&2; exit 1; }

api() { # api <path> [method] [body]
  local path="$1" method="${2:-GET}" body="${3:-}"
  if [ -n "$body" ]; then
    curl -sS --max-time 5 -X "$method" -H "Authorization: Bearer ${CONTROLLER_SECRET}" \
         -H 'Content-Type: application/json' -d "$body" "$API$path"
  else
    curl -sS --max-time 5 -X "$method" -H "Authorization: Bearer ${CONTROLLER_SECRET}" "$API$path"
  fi
}

is_running() {
  [ -f "$SG_PID" ] || return 1
  local p; p=$(cat "$SG_PID" 2>/dev/null)
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}

wait_api() { # wait_api [秒]
  local n=$(( ${1:-15} * 4 ))
  while [ "$n" -gt 0 ]; do
    api /version >/dev/null 2>&1 && return 0
    sleep 0.25; n=$((n-1))
  done
  return 1
}

tun_enabled() {
  grep -qE '^\s*enable:\s*true' <(sed -n '/^tun:/,/^[a-z]/p' "$SG_CONF" 2>/dev/null) 2>/dev/null && return 0
  return 1
}


proxy_probe() {
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' -x "http://127.0.0.1:${MIXED_PORT}" \
        -m "${1:-8}" "http://www.gstatic.com/generate_204" 2>/dev/null)
  [ "$code" = "204" ] || [ "$code" = "200" ]
}

set_group() { # set_group <节点或策略组名>
  python3 - "$API" "$CONTROLLER_SECRET" "${MAIN_GROUP:-SG}" "$1" <<'PYEOF'
import json,sys,urllib.parse,urllib.request
api,secret,group,name=sys.argv[1:5]
req=urllib.request.Request(api+"/proxies/"+urllib.parse.quote(group),
        data=json.dumps({"name":name}).encode(),method="PUT",
        headers={"Authorization":"Bearer "+secret,"Content-Type":"application/json"})
try:
    urllib.request.urlopen(req,timeout=5); print("OK")
except Exception as e:
    print("ERR",e)
PYEOF
}

sg_heal() { # 依次尝试 自动选择 -> 各节点，直到出口可用
  if set_group "自动选择" | grep -q OK; then
    sleep 2; proxy_probe && { log "$(c_g '已启用自动选择')"; return 0; }
  fi
  local n
  while IFS= read -r n; do
    [ -z "$n" ] && continue
    if set_group "$n" | grep -q OK; then
      sleep 1.5
      if proxy_probe; then log "$(c_g "已回落到可用节点: $n")"; return 0; fi
    fi
  done < <(python3 -c "import json;d=json.load(open('$SG_NODES'));print(chr(10).join(d.get('sg') or d.get('all') or []))" 2>/dev/null)
  log "$(c_y '所有节点均不可达，请检查订阅或网络')"
  return 1
}

sg_start() {
  [ -x "$SG_CORE" ] || die "核心不存在: $SG_CORE，请先执行 ./install.sh"
  [ -f "$SG_CONF" ] || die "配置不存在: $SG_CONF，请先执行 ./install.sh"
  if is_running; then log "已在运行 (PID $(cat "$SG_PID"))"; return 0; fi
  mkdir -p "$SG_VAR"
  local iv="${SUB_UPDATE_INTERVAL:-0}" cache="$SG_VAR/sub.cache"
  if [ "$iv" -gt 0 ] 2>/dev/null && [ -f "$cache" ]; then
    local age=$(( $(date +%s) - $(stat -c %Y "$cache" 2>/dev/null || echo 0) ))
    if [ "$age" -gt "$iv" ]; then
      log "订阅已 $(($age/3600))h 未更新，自动刷新…"
      python3 "$SG_HOME/lib/sub2cfg.py" fetch >/dev/null 2>&1 || log "$(c_y '订阅刷新失败，沿用现有配置')"
    fi
  fi
  : > "$SG_LOG"
  nohup "$SG_CORE" -d "$SG_ETC" -f "$SG_CONF" >>"$SG_LOG" 2>&1 &
  echo $! > "$SG_PID"
  if wait_api 20; then
    log "$(c_g '✔ 已启动')  代理 $(c_b "http://127.0.0.1:${MIXED_PORT}")  (SOCKS5 同端口)"
    sleep 0.5
    proxy_probe 10 || sg_heal
    return 0
  fi
  echo "$(c_r '启动失败，最近日志:')"; tail -n 20 "$SG_LOG"; return 1
}

sg_stop() {
  if ! is_running; then log "未在运行"; rm -f "$SG_PID"; return 0; fi
  local p; p=$(cat "$SG_PID")
  kill "$p" 2>/dev/null
  for _ in $(seq 1 40); do kill -0 "$p" 2>/dev/null || break; sleep 0.2; done
  kill -9 "$p" 2>/dev/null
  rm -f "$SG_PID"
  log "$(c_y '■ 已停止') 全局网络恢复直连"
}

sg_restart() { sg_stop >/dev/null; sleep 0.3; sg_start; }

need_running() { is_running || die "服务未运行，先执行: sgvpn on"; }

json_get() { python3 -c "import sys,json;d=json.load(sys.stdin);print(eval(sys.argv[1],{'d':d}))" "$1" 2>/dev/null; }
