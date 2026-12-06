#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SG-VPN 订阅拉取 / 配置生成器

用法:
  sub2cfg.py fetch            # 拉订阅 -> 生成 etc/config.yaml + var/nodes.json
  sub2cfg.py render --from f  # 从本地订阅文件渲染
支持三类订阅:  clash/mihomo YAML、Base64 编码订阅、明文节点链接。
"""
import base64, json, os, re, subprocess, sys, urllib.parse

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ETC = os.path.join(HOME, "etc")
VAR = os.path.join(HOME, "var")
CONF = os.path.join(ETC, "profile.conf")


# ---------------- 配置读取 ----------------
def load_profile():
    p = {}
    with open(CONF, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if v[:1] in ('"', "'"):          # 引号值：取引号内内容
                q = v[0]
                end = v.find(q, 1)
                v = v[1:end] if end > 0 else v[1:]
            else:                             # 无引号：去掉行内注释
                m = re.search(r"\s#", v)
                if m:
                    v = v[:m.start()]
            p[k.strip()] = v.strip()
    return p


CFG = load_profile()
SUB_URL = (CFG.get("SUB_URL", "") or os.environ.get("SG_SUB_URL", "")).strip()
MIXED_PORT = int(CFG.get("MIXED_PORT", 7890))
API_PORT = int(CFG.get("API_PORT", 9090))
SECRET = CFG.get("CONTROLLER_SECRET", "")
ALLOW_LAN = CFG.get("ALLOW_LAN", "false").lower() == "true"
SG_KEYS = [x for x in CFG.get("SG_KEYWORDS", "新加坡,SG,Singapore").split(",") if x]
TUN = CFG.get("TUN", "auto")
MAIN_GROUP = CFG.get("MAIN_GROUP", "SG")


def log(msg):
    print(msg, flush=True)


# GEO 数据库下载镜像（GitHub 直连较慢/被限速时使用）
MIRROR = "https://cors.isteed.cc/https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest"
GEOX = ["geox-url:",
        f"  geoip: \"{MIRROR}/geoip.dat\"",
        f"  geosite: \"{MIRROR}/geosite.dat\"",
        f"  mmdb: \"{MIRROR}/country.mmdb\""]


# ---------------- 订阅获取 ----------------
def fetch_sub():
    if not SUB_URL:
        raise SystemExit("[订阅] 未配置订阅地址：请编辑 etc/profile.conf 的 SUB_URL，"
                         "或设置环境变量 SG_SUB_URL 后重试")
    os.makedirs(VAR, exist_ok=True)
    cache = os.path.join(VAR, "sub.cache")
    try:
        r = subprocess.run(
            ["curl", "-sS", "-k", "-L", "--max-time", "40", "-A",
             "clash.meta/v1.19.34 mihomo/v1.19.34",
             "-o", cache, "-w", "%{http_code}", SUB_URL],
            capture_output=True, text=True, timeout=60)
        code = (r.stdout or "").strip()
        if code != "200":
            raise RuntimeError(f"HTTP {code} {r.stderr.strip()[:120]}")
        txt = open(cache, encoding="utf-8", errors="replace").read()
        log(f"[订阅] 拉取成功 {len(txt)} 字节 <- {SUB_URL[:48]}...")
        return txt
    except Exception as e:
        if os.path.exists(cache) and os.path.getsize(cache) > 0:
            log(f"[订阅] 拉取失败({e})，使用本地缓存")
            return open(cache, encoding="utf-8", errors="replace").read()
        raise SystemExit(f"[订阅] 拉取失败且无缓存: {e}")


# ---------------- 格式识别 ----------------
def detect(text):
    t = text.strip()
    if re.search(r"^proxies\s*:", t, re.M) and re.search(r"^proxy-groups\s*:", t, re.M):
        return "clash", t
    if re.search(r"^(vmess|vless|trojan|ss|ssr|hysteria2?|hy2|tuic|wireguard)://", t, re.M):
        return "links", t
    # base64 尝试
    s = re.sub(r"\s+", "", t)
    s += "=" * (-len(s) % 4)
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            plain = dec(s).decode("utf-8", "replace")
        except Exception:
            continue
        if re.search(r"^(vmess|vless|trojan|ss|hysteria2?|hy2|tuic)://", plain, re.M):
            return "links", plain
    if "://" in t:
        return "links", t
    raise SystemExit("[订阅] 无法识别的订阅格式")


# ---------------- 节点解析 (links -> dict) ----------------
def q(url):
    return dict(urllib.parse.parse_qsl(url.query))


def name_of(url, default):
    n = urllib.parse.unquote(url.fragment) if url.fragment else default
    return n.strip() or default


def b64pad(s):
    s = s.replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s)


def parse_link(link, idx):
    link = link.strip()
    if link.startswith("vmess://"):
        try:
            j = json.loads(b64pad(link[8:]).decode("utf-8", "replace"))
        except Exception:
            return None
        p = {"name": j.get("ps") or f"vmess-{idx}", "type": "vmess",
             "server": j.get("add"), "port": int(j.get("port") or 443),
             "uuid": j.get("id"), "alterId": int(j.get("aid") or 0),
             "cipher": j.get("scy") or "auto", "udp": True}
        net = j.get("net") or "tcp"
        tls = (j.get("tls") or "") in ("tls", "reality")
        p["tls"] = tls
        if tls and j.get("sni"):
            p["servername"] = j["sni"]
        if net in ("ws", "grpc", "h2"):
            p["network"] = net
            opts = {}
            if j.get("path"):
                opts["path"] = j["path"]
            if j.get("host"):
                opts["headers"] = {"Host": j["host"]}
            if net == "grpc":
                p["ws-opts"] = None
                p["grpc-opts"] = {"grpc-service-name": j.get("path") or ""}
                p.pop("ws-opts", None)
            else:
                p["ws-opts"] = opts
            if net == "h2":
                p["network"] = "h2"
                p.pop("ws-opts", None)
                p["h2-opts"] = {"path": j.get("path") or "/"}
        if j.get("scy") in ("", None):
            p["cipher"] = "auto"
        p["skip-cert-verify"] = True if j.get("verify_cert") in (False, "false", 0) else True
        return p

    if link.startswith(("vless://", "trojan://")):
        u = urllib.parse.urlparse(link)
        qs = q(u)
        typ = u.scheme
        sec = qs.get("security", "tls" if typ == "trojan" else "none")
        p = {"name": name_of(u, f"{typ}-{idx}"), "type": typ,
             "server": u.hostname, "port": int(u.port or 443), "udp": True}
        p["password" if typ == "trojan" else "uuid"] = u.username
        if typ == "vless" and qs.get("flow"):
            p["flow"] = qs["flow"]
        if typ == "vless":
            p["tls"] = sec in ("tls", "reality")
        if sec in ("tls", "reality"):
            p["servername"] = qs.get("sni") or qs.get("peer") or ""
            p["skip-cert-verify"] = True
            p["client-fingerprint"] = qs.get("fp") or "chrome"
        if sec == "reality":
            p["reality-opts"] = {"public-key": qs.get("pbk", ""), "short-id": qs.get("sid", "")}
            p.pop("skip-cert-verify", None)
        net = qs.get("type", "tcp")
        if net in ("ws", "grpc", "http", "h2"):
            p["network"] = "h2" if net in ("h2", "http") else net
            if net == "grpc":
                p["grpc-opts"] = {"grpc-service-name": qs.get("serviceName", "")}
            elif net == "ws":
                p["ws-opts"] = {"path": urllib.parse.unquote(qs.get("path", "/")),
                                **({"headers": {"Host": qs["host"]}} if qs.get("host") else {})}
            else:
                p["h2-opts"] = {"path": urllib.parse.unquote(qs.get("path", "/")),
                                **({"host": [qs["host"]]} if qs.get("host") else {})}
        p = {k: v for k, v in p.items() if v not in ("", None, {})}
        return p

    if link.startswith("ss://"):
        body = link[5:]
        name = "ss-%d" % idx
        if "#" in body:
            body, frag = body.split("#", 1)
            name = urllib.parse.unquote(frag)
        body = body.split("?")[0]
        if "@" in body:
            userinfo, hostpart = body.rsplit("@", 1)
            try:
                dec = b64pad(userinfo).decode()
            except Exception:
                dec = urllib.parse.unquote(userinfo)
        else:
            dec_host = b64pad(body).decode()
            dec, hostpart = dec_host.rsplit("@", 1)
        method, _, pwd = dec.partition(":")
        host, _, port = hostpart.rpartition(":")
        return {"name": name, "type": "ss", "server": host.strip("[]"),
                "port": int(port), "cipher": method, "password": pwd, "udp": True}

    if link.startswith(("hysteria2://", "hy2://", "hysteria://")):
        u = urllib.parse.urlparse(link)
        qs = q(u)
        p = {"name": name_of(u, f"hy2-{idx}"),
             "type": "hysteria2" if "2" in u.scheme or u.scheme == "hy2" else "hysteria",
             "server": u.hostname, "port": int(u.port or 443),
             "password": u.username or qs.get("auth", ""), "udp": True}
        if qs.get("sni") or qs.get("peer"):
            p["sni"] = qs.get("sni") or qs.get("peer")
        if qs.get("insecure") in ("1", "true"):
            p["skip-cert-verify"] = True
        if qs.get("obfs"):
            p["obfs"] = qs["obfs"]
            p["obfs-password"] = qs.get("obfs-password", "")
        return p

    if link.startswith("tuic://"):
        u = urllib.parse.urlparse(link)
        qs = q(u)
        return {"name": name_of(u, f"tuic-{idx}"), "type": "tuic", "server": u.hostname,
                "port": int(u.port or 443), "uuid": u.username,
                "password": u.password or "", "udp": True,
                "skip-cert-verify": True,
                **({"sni": qs["sni"]} if qs.get("sni") else {}),
                **({"alpn": [qs["alpn"]]} if qs.get("alpn") else {})}
    return None


def yq(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if v is None:
        return "null"
    if isinstance(v, list):
        return "[" + ", ".join(yq(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {yq(x)}" for k, x in v.items()) + "}"
    s = str(v)
    if re.search(r"[:#\{\}\[\],&\*\?\|\>\'\"%@`]", s) or s.strip() != s or s == "":
        return json.dumps(s, ensure_ascii=False)
    return s


def proxy_yaml(p, indent="  "):
    out = [f"{indent}- name: {yq(p['name'])}"]
    for k, v in p.items():
        if k == "name":
            continue
        if isinstance(v, dict):
            out.append(f"{indent}  {k}:")
            for kk, vv in v.items():
                out.append(f"{indent}    {kk}: {yq(vv)}")
        else:
            out.append(f"{indent}  {k}: {yq(v)}")
    return "\n".join(out)


# ---------------- Clash 配置处理 ----------------
TOPKEY = re.compile(r"^(?![ \t#\-])([A-Za-z0-9_.\-]+):", re.M)


def split_top(text):
    """返回 [(key, block_lines)]，保留原有顺序与内容"""
    lines = text.splitlines()
    idx = [i for i, l in enumerate(lines) if TOPKEY.match(l)]
    if not idx:
        return []
    blocks = []
    for n, i in enumerate(idx):
        end = idx[n + 1] if n + 1 < len(idx) else len(lines)
        blocks.append((TOPKEY.match(lines[i]).group(1), lines[i:end]))
    head = lines[: idx[0]]
    return blocks, head


def is_sg(name):
    low = name.lower()
    return any(k.lower() in low for k in SG_KEYS)


def patch_clash(text, tun_on):
    blocks, head = split_top(text)
    if not blocks:
        raise SystemExit("[配置] 解析订阅 YAML 失败")
    keep, proxies, groups, rules, dns = {}, None, None, None, None
    for key, blk in blocks:
        if key in ("proxies",):
            proxies = blk
        elif key in ("proxy-groups", "proxy-providers"):
            if key == "proxy-groups":
                groups = blk
            else:
                keep[key] = blk
        elif key == "rules":
            rules = blk
        elif key == "dns":
            dns = blk
        elif key in ("mixed-port", "port", "socks-port", "redir-port", "tproxy-port",
                     "allow-lan", "bind-address", "mode", "log-level", "secret",
                     "external-controller", "external-controller-tls", "external-ui",
                     "tun", "ipv6", "unified-delay", "geodata-mode", "geox-url",
                     "profile", "interface-name", "routing-mark"):
            continue
        else:
            keep[key] = blk

    if not proxies:
        raise SystemExit("[配置] 订阅里没有 proxies")

    # 节点名列表
    names = re.findall(r"^\s*-\s*name:\s*(.+?)\s*$", "\n".join(proxies), re.M)
    names = [n.strip().strip('"').strip("'") for n in names]
    sg = [n for n in names if is_sg(n)] or names[:]

    out = []
    out.append("# 由 SG-VPN 插件自动生成，请勿手改；改 etc/profile.conf 后执行: sgvpn sub update")
    out.append(f"mixed-port: {MIXED_PORT}")
    out.append(f"allow-lan: {'true' if ALLOW_LAN else 'false'}")
    if ALLOW_LAN:
        out.append("bind-address: '*'")
    out.append("mode: rule")
    out.append("log-level: info")
    out.append("ipv6: false")
    out.append("unified-delay: true")
    out.append(f"external-controller: 127.0.0.1:{API_PORT}")
    out.append(f"secret: \"{SECRET}\"")
    out += GEOX
    out.append("profile:")
    out.append("  store-selected: true")
    out.append("  store-fake-ip: true")
    out.append("")
    if dns:
        out += dns
        out.append("")
    else:
        out += ["dns:", "  enable: true", "  ipv6: false", "  enhanced-mode: fake-ip",
                "  fake-ip-range: 198.18.0.1/16", "  nameserver:",
                "    - https://dns.alidns.com/dns-query", "    - https://doh.pub/dns-query",
                "  fallback:", "    - https://1.1.1.1/dns-query", "    - https://8.8.8.8/dns-query",
                "  fallback-filter:", "    geoip: true", "    geoip-code: CN", ""]
    if tun_on:
        out += ["tun:", "  enable: true", "  stack: mixed", "  dns-hijack:",
                "    - any:53", "  auto-route: true", "  auto-detect-interface: true",
                "  strict-route: false", ""]
    else:
        out += ["tun:", "  enable: false", ""]

    out.append("proxies:")
    out += proxies[1:]
    out.append("")

    # 注入 SG 主策略组 + 保留订阅原有策略组
    out.append("proxy-groups:")
    out.append(f"  - name: {MAIN_GROUP}")
    out.append("    type: select")
    out.append("    proxies:")
    out.append("      - 自动选择")
    for n in sg:
        out.append(f"      - {yq(n)}")
    out.append("      - DIRECT")
    out.append("")
    out.append("  - name: 自动选择")
    out.append("    type: url-test")
    out.append("    url: http://www.gstatic.com/generate_204")
    out.append("    interval: 300")
    out.append("    tolerance: 50")
    out.append("    proxies:")
    for n in sg:
        out.append(f"      - {yq(n)}")
    out.append("")
    if groups:
        emitted = {MAIN_GROUP, "自动选择"}
        skip = False
        for line in groups[1:]:
            m = re.match(r"^\s*-\s*name:\s*(.+?)\s*$", line)
            if m:
                cur = m.group(1).strip().strip('"').strip("'")
                skip = cur in emitted
                if not skip:
                    emitted.add(cur)
            if skip:
                continue
            out.append(line.replace("MATCH,PROXY", f"MATCH,{MAIN_GROUP}"))
        out.append("")

    out.append("rules:")
    if rules:
        for line in rules[1:]:
            out.append(line.replace("MATCH,PROXY", f"MATCH,{MAIN_GROUP}"))
        if not any(re.search(r"MATCH", l) for l in rules[1:]):
            out.append(f"  - MATCH,{MAIN_GROUP}")
    else:
        out += ["  - IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
                "  - IP-CIDR,10.0.0.0/8,DIRECT,no-resolve",
                "  - IP-CIDR,172.16.0.0/12,DIRECT,no-resolve",
                "  - IP-CIDR,192.168.0.0/16,DIRECT,no-resolve",
                "  - GEOIP,CN,DIRECT", f"  - MATCH,{MAIN_GROUP}"]

    for key, blk in keep.items():
        out.append("")
        out += blk
    return "\n".join(out) + "\n", names, sg


def build_from_links(text, tun_on):
    links = [l.strip() for l in text.splitlines()
             if re.match(r"^(vmess|vless|trojan|ss|hysteria2?|hy2|tuic)://", l.strip())]
    if not links:
        raise SystemExit("[配置] 订阅中未解析到任何节点")
    proxies, names = [], []
    for i, l in enumerate(links, 1):
        p = parse_link(l, i)
        if p and p.get("server"):
            p["name"] = p["name"] or f"node-{i}"
            proxies.append(p)
            names.append(p["name"])
    sg = [n for n in names if is_sg(n)] or names
    servers = sorted({p["server"] for p in proxies})

    out = ["# 由 SG-VPN 插件自动生成", f"mixed-port: {MIXED_PORT}",
           f"allow-lan: {'true' if ALLOW_LAN else 'false'}",
           "mode: rule", "log-level: info", "ipv6: false", "unified-delay: true",
           f"external-controller: 127.0.0.1:{API_PORT}", f"secret: \"{SECRET}\"",
           *GEOX,
           "profile:", "  store-selected: true", "",
           "dns:", "  enable: true", "  ipv6: false", "  enhanced-mode: fake-ip",
           "  fake-ip-range: 198.18.0.1/16", "  nameserver:",
           "    - https://dns.alidns.com/dns-query", "    - https://doh.pub/dns-query", ""]
    if tun_on:
        out += ["tun:", "  enable: true", "  stack: mixed", "  dns-hijack:",
                "    - any:53", "  auto-route: true", "  auto-detect-interface: true", ""]
    else:
        out += ["tun:", "  enable: false", ""]
    out.append("proxies:")
    for p in proxies:
        out.append(proxy_yaml(p))
    out += ["", "proxy-groups:", f"  - name: {MAIN_GROUP}", "    type: select",
            "    proxies:", "      - 自动选择"]
    for n in sg:
        out.append(f"      - {yq(n)}")
    out += ["      - DIRECT", "", "  - name: 自动选择", "    type: url-test",
            "    url: http://www.gstatic.com/generate_204", "    interval: 300",
            "    tolerance: 50", "    proxies:"]
    for n in sg:
        out.append(f"      - {yq(n)}")
    out += ["", "rules:"]
    for s in servers:
        out.append(f"  - IP-CIDR,{s}/32,DIRECT,no-resolve")
    out += ["  - IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
            "  - IP-CIDR,10.0.0.0/8,DIRECT,no-resolve",
            "  - IP-CIDR,172.16.0.0/12,DIRECT,no-resolve",
            "  - IP-CIDR,192.168.0.0/16,DIRECT,no-resolve",
            "  - GEOIP,CN,DIRECT", f"  - MATCH,{MAIN_GROUP}"]
    return "\n".join(out) + "\n", names, sg


def want_tun():
    if str(TUN).lower() == "true":
        return True
    if str(TUN).lower() == "false":
        return False
    # auto: 需要 CAP_NET_ADMIN
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("CapEff:"):
                    cap = int(line.split()[1], 16)
                    return bool(cap & (1 << 12))  # CAP_NET_ADMIN
    except Exception:
        pass
    return False


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "fetch"
    if mode == "render" and "--from" in sys.argv:
        text = open(sys.argv[sys.argv.index("--from") + 1], encoding="utf-8", errors="replace").read()
    elif mode == "fetch":
        text = fetch_sub()
    else:
        print(__doc__)
        return 1

    kind, body = detect(text)
    tun_on = want_tun()
    if kind == "clash":
        cfg, names, sg = patch_clash(body, tun_on)
    else:
        cfg, names, sg = build_from_links(body, tun_on)

    os.makedirs(ETC, exist_ok=True)
    open(os.path.join(ETC, "config.yaml"), "w", encoding="utf-8").write(cfg)
    json.dump({"all": names, "sg": sg, "kind": kind, "tun": tun_on,
               "updated": __import__("time").strftime("%Y-%m-%d %H:%M:%S")},
              open(os.path.join(VAR, "nodes.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    log(f"[配置] 格式={kind} 节点={len(names)} 新加坡节点={len(sg)} TUN={'on' if tun_on else 'off'}")
    for n in sg:
        log(f"        • {n}")
    log(f"[配置] 已写入 {os.path.join(ETC,'config.yaml')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
