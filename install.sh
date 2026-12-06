#!/usr/bin/env bash
# ============================================================
#  SG-VPN 插件 · 一键自动安装
#  ./install.sh            安装 + 启动
#  ./install.sh --no-start 只装不启动
#  ./install.sh --no-autostart 不写开机自启
#  ./install.sh --root     TUN 全局模式（需 root/CAP_NET_ADMIN）
# ============================================================
set -euo pipefail

SG_HOME="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
CORE="$SG_HOME/core/mihomo"
ETC="$SG_HOME/etc"
VAR="$SG_HOME/var"
VER="1.19.34"
G="\033[32m"; R="\033[31m"; Y="\033[33m"; B="\033[36m"; D="\033[2m"; N="\033[0m"
ok(){ echo -e "${G}✔${N} $*"; }; info(){ echo -e "${B}▸${N} $*"; }
warn(){ echo -e "${Y}!${N} $*"; }; err(){ echo -e "${R}✘${N} $*" >&2; }
step(){ echo; echo -e "${B}━━ $* ━━${N}"; }

DO_START=1
DO_AUTOSTART=1
for a in "$@"; do
  case "$a" in
    --no-start) DO_START=0;;
    --no-autostart) DO_AUTOSTART=0;;
    --root)     ;;
    -h|--help)  sed -n '2,7p' "$0"; exit 0;;
  esac
done

mkdir -p "$ETC" "$VAR" "$SG_HOME/bin" "$SG_HOME/core"

step "1/7 环境检查"
command -v curl >/dev/null || { err "缺少 curl"; exit 1; }
PY=$(command -v python3 || true)
[ -n "$PY" ] && ok "python3: $($PY -V 2>&1)" || { err "缺少 python3"; exit 1; }
ARCH=$(uname -m); OS=$(uname -s)
case "$ARCH" in x86_64|amd64) A=amd64;; aarch64|arm64) A=arm64;; *) err "不支持的架构 $ARCH"; exit 1;; esac
[ "$OS" = "Linux" ] || { err "当前安装脚本仅支持 Linux（$OS）"; exit 1; }
ok "系统: $OS $ARCH"

step "2/7 安装 mihomo 内核 (v$VER-$A)"
if [ -x "$CORE" ] && "$CORE" -v >/dev/null 2>&1; then
  ok "内核已存在: $("$CORE" -v | head -1)"
else
  mkdir -p "$SG_HOME/core"; cd "$SG_HOME/core"
  ASSET="mihomo-linux-$A-compatible-v$VER.gz"
  URLS=(
    "https://github.com/MetaCubeX/mihomo/releases/download/v$VER/$ASSET"
    "https://cors.isteed.cc/https://github.com/MetaCubeX/mihomo/releases/download/v$VER/$ASSET"
    "https://gh-proxy.com/https://github.com/MetaCubeX/mihomo/releases/download/v$VER/$ASSET"
    "https://ghfast.top/https://github.com/MetaCubeX/mihomo/releases/download/v$VER/$ASSET"
  )
  got=0
  for u in "${URLS[@]}"; do
    info "下载: ${u:0:64}…"
    rm -f mihomo.gz
    if command -v aria2c >/dev/null; then
      aria2c -q --allow-overwrite=true -x16 -s16 -k1M --max-tries=4 --timeout=25 \
             -o mihomo.gz "$u" 2>/dev/null || true
    else
      curl -sSL -C - -m 300 --retry 3 -o mihomo.gz "$u" 2>/dev/null || true
    fi
    if [ -s mihomo.gz ] && gzip -t mihomo.gz 2>/dev/null; then got=1; break; fi
    warn "该源不可用，换下一个"
  done
  [ "$got" = 1 ] || { err "内核下载失败，请手动放入 $CORE"; exit 1; }
  gunzip -f mihomo.gz && chmod +x mihomo
  ok "内核安装完成: $("$CORE" -v | head -1)"
fi

step "3/7 生成配置（拉取订阅）"
if [ ! -f "$ETC/profile.conf" ]; then
  cp "$ETC/profile.example.conf" "$ETC/profile.conf"
  ok "已从 etc/profile.example.conf 初始化 etc/profile.conf"
fi
# 生成控制器密钥
if grep -q '__SECRET__' "$ETC/profile.conf" 2>/dev/null; then
  SEC=$(python3 -c 'import secrets;print(secrets.token_hex(16))')
  python3 - "$ETC/profile.conf" "$SEC" <<'PY'
import sys,re
p,s=sys.argv[1],sys.argv[2]
t=open(p,encoding="utf-8").read().replace("__SECRET__",s)
open(p,"w",encoding="utf-8").write(t)
PY
  ok "已生成控制器密钥"
fi
chmod 600 "$ETC/profile.conf"
. "$ETC/profile.conf"

if [ -n "${SG_SUB_URL:-}" ]; then
  python3 - "$ETC/profile.conf" "$SG_SUB_URL" <<'PY'
import re,sys
p,u=sys.argv[1],sys.argv[2]
t=open(p,encoding="utf-8").read()
t=re.sub(r'^SUB_URL=.*$', 'SUB_URL="%s"' % u, t, count=1, flags=re.M)
open(p,"w",encoding="utf-8").write(t)
PY
  ok "已从 SG_SUB_URL 写入订阅地址"
fi
. "$ETC/profile.conf"
[ -n "${SUB_URL:-}" ] || { err "未配置订阅地址：编辑 $ETC/profile.conf 的 SUB_URL，或 SG_SUB_URL=... bash install.sh"; exit 1; }

$PY "$SG_HOME/lib/sub2cfg.py" fetch || { err "订阅解析失败"; exit 1; }
ok "配置文件: $ETC/config.yaml"

step "4/7 校验配置"
if "$CORE" -t -d "$ETC" -f "$ETC/config.yaml" 2>&1 | tee /tmp/sgvpn_test.$$ | tail -1 | grep -qi success; then
  ok "配置校验通过"
else
  warn "配置校验有告警（多数为 GEO 数据库未下载，首次启动会自动补齐）"
  head -5 /tmp/sgvpn_test.$$ >&2 || true
fi
rm -f /tmp/sgvpn_test.$$

step "5/7 安装命令行"
chmod +x "$SG_HOME/bin/sgvpn" "$SG_HOME/lib/sub2cfg.py" "$SG_HOME/webui/server.py" 2>/dev/null || true
BINDIR="$HOME/.local/bin"
if mkdir -p "$BINDIR" 2>/dev/null && [ -w "$BINDIR" ]; then
  ln -sf "$SG_HOME/bin/sgvpn" "$BINDIR/sgvpn"
  ok "命令: $BINDIR/sgvpn"
  case ":$PATH:" in *":$BINDIR:"*) ;; *) warn "把 $BINDIR 加入 PATH: echo 'export PATH=\$HOME/.local/bin:\$PATH' >> ~/.bashrc";; esac
elif [ -w /usr/local/bin ]; then
  ln -sf "$SG_HOME/bin/sgvpn" /usr/local/bin/sgvpn
  ok "命令: /usr/local/bin/sgvpn"
else
  warn "无系统写权限，命令直接使用: $SG_HOME/bin/sgvpn"
  echo -e "  ${D}加入 PATH: export PATH=$SG_HOME/bin:\$PATH${N}"
  cat > "$SG_HOME/sgvpn" <<EOF
#!/usr/bin/env bash
exec "$SG_HOME/bin/sgvpn" "\$@"
EOF
  chmod +x "$SG_HOME/sgvpn"
  ok "已生成快捷入口: $SG_HOME/sgvpn"
fi

step "6/7 开机自启"
if [ "$DO_AUTOSTART" = 1 ]; then
  "$SG_HOME/bin/sgvpn" autostart on || warn "自启设置失败，可稍后执行 sgvpn autostart on"
else
  info "按 --no-autostart 跳过自启"
fi

step "7/7 启动服务"
if [ "$DO_START" = 1 ]; then
  "$SG_HOME/bin/sgvpn" off >/dev/null 2>&1 || true
  "$SG_HOME/bin/sgvpn" on || { err "启动失败，查看日志: $VAR/mihomo.log"; exit 1; }
  "$SG_HOME/bin/sgvpn" web start || true
else
  info "按 --no-start 跳过启动"
fi

echo
echo -e "${G}════════════════════════════════════════════${N}"
echo -e " SG-VPN 安装完成"
echo -e " 一键开关面板 : ${B}http://127.0.0.1:${WEB_PORT:-18081}${N}"
echo -e " 命令行       : ${B}sgvpn on|off|toggle|status|list|use|test|ip${N}"
echo -e " 代理地址     : ${B}http://127.0.0.1:${MIXED_PORT:-7890}${N}  (HTTP + SOCKS5)"
echo -e " 配置/日志    : ${D}$ETC / $VAR${N}"
if ! grep -q '^tun:' -A1 "$ETC/config.yaml" 2>/dev/null || ! sed -n '/^tun:/,/^[a-z]/p' "$ETC/config.yaml" | grep -q 'enable: true'; then
  echo -e " ${Y}当前为代理模式${N}（非 root，无法创建 TUN 网卡）"
  echo -e " ${D}如需全局透明代理: sudo ./install.sh  或  sgvpn tun on${N}"
fi
echo -e "${G}════════════════════════════════════════════${N}"
