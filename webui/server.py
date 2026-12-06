#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SG-VPN 一键开关面板服务（零依赖，仅标准库）

启动: python3 webui/server.py     或  sgvpn web start
访问: http://127.0.0.1:18081
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ETC, VAR = os.path.join(HOME, "etc"), os.path.join(HOME, "var")
SG_BIN = os.path.join(HOME, "bin", "sgvpn")
PIDF, LOGF, NODESF = (os.path.join(VAR, "mihomo.pid"),
                      os.path.join(VAR, "mihomo.log"),
                      os.path.join(VAR, "nodes.json"))


def profile():
    p = {}
    try:
        with open(os.path.join(ETC, "profile.conf"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    p[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return p


P = profile()
MIXED_PORT = int(P.get("MIXED_PORT", 7890))
API_PORT = int(P.get("API_PORT", 9090))
SECRET = P.get("CONTROLLER_SECRET", "")
WEB_PORT = int(P.get("WEB_PORT", 18081))
WEB_HOST = P.get("WEB_HOST", "127.0.0.1")
GROUP = P.get("MAIN_GROUP", "SG")
API = f"http://127.0.0.1:{API_PORT}"

_ipcache = {"t": 0, "v": None}
_lock = threading.Lock()


def run(args, timeout=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return 1, str(e)


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + SECRET,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip() else {}


def running():
    try:
        pid = int(open(PIDF).read().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        return 0


def exit_ip(force=False):
    now = time.time()
    if not force and _ipcache["v"] and now - _ipcache["t"] < 20:
        return _ipcache["v"]
    val = None
    proxy = f"http://127.0.0.1:{MIXED_PORT}"
    try:
        r = subprocess.run(["curl", "-sS", "--max-time", "10", "-x", proxy,
                            "http://ip-api.com/json/?fields=status,country,countryCode,"
                            "regionName,city,isp,query"],
                           capture_output=True, text=True, timeout=15)
        d = json.loads(r.stdout)
        if d.get("status") == "success":
            val = {"ip": d.get("query"), "country": d.get("country", ""),
                   "city": d.get("city", ""), "isp": d.get("isp", "")}
    except Exception:
        val = None
    if not val:
        try:
            r = subprocess.run(["curl", "-sS", "--max-time", "10", "-x", proxy,
                                "https://www.cloudflare.com/cdn-cgi/trace"],
                               capture_output=True, text=True, timeout=15)
            kv = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
            if kv.get("ip"):
                val = {"ip": kv["ip"], "country": kv.get("loc", ""),
                       "city": kv.get("colo", ""), "isp": ""}
        except Exception:
            pass
    _ipcache.update(t=time.time(), v=val)
    return val


def sg_nodes():
    try:
        d = json.load(open(NODESF, encoding="utf-8"))
    except Exception:
        d = {}
    return d.get("sg") or d.get("all") or []


def status(deep=False):
    pid = running()
    st = {"running": bool(pid), "pid": pid, "mode": "", "selected": "",
          "uptime": "", "tun": False, "port": MIXED_PORT, "web_port": WEB_PORT,
          "group": GROUP, "nodes": [], "exit": None,
          "sub_updated": "", "version": ""}
    try:
        meta = json.load(open(NODESF, encoding="utf-8"))
        st["sub_updated"] = meta.get("updated", "")
        st["tun"] = bool(meta.get("tun"))
    except Exception:
        pass
    if pid:
        try:
            st["mode"] = api("/configs").get("mode", "")
            st["version"] = api("/version").get("version", "")
            g = api(f"/proxies/{urllib.parse.quote(GROUP)}")
            st["selected"] = g.get("now", "")
            delays = {}
            for name, v in api("/proxies").get("proxies", {}).items():
                h = v.get("history") or []
                delays[name] = h[-1].get("delay", 0) if h else 0
            st["nodes"] = [{"name": n, "delay": delays.get(n, 0)} for n in sg_nodes()]
            try:
                et = subprocess.run(["ps", "-o", "etimes=", "-p", str(pid)],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
                s = int(et or 0)
                st["uptime"] = f"{s//3600}h{(s%3600)//60}m{s%60}s" if s else ""
            except Exception:
                pass
            st["exit"] = exit_ip(force=deep)
        except Exception as e:
            st["error"] = str(e)[:200]
    return st


class Handler(BaseHTTPRequestHandler):
    server_version = "SGVPN/1.0"

    def log_message(self, fmt, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            try:
                html = open(os.path.join(HOME, "webui", "index.html"), encoding="utf-8").read()
            except OSError:
                return self._send(500, {"error": "index.html missing"})
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/api/status":
            return self._send(200, status())
        if u.path == "/api/log":
            qs = urllib.parse.parse_qs(u.query)
            n = int(qs.get("lines", ["80"])[0])
            try:
                lines = open(LOGF, encoding="utf-8", errors="replace").read().splitlines()[-n:]
            except OSError:
                lines = []
            return self._send(200, {"log": "\n".join(lines)})
        if u.path == "/proxy.pac":
            ph = "0.0.0.0" if P.get("ALLOW_LAN", "false").lower() == "true" else "127.0.0.1"
            pac = ("function FindProxyForURL(url, host) {\n"
                   "  if (isPlainHostName(host) || shExpMatch(host, \"*.local\") ||\n"
                   "      shExpMatch(host, \"127.*\") || shExpMatch(host, \"10.*\") ||\n"
                   "      shExpMatch(host, \"192.168.*\") || shExpMatch(host, \"172.1[6-9].*\"))\n"
                   "    return \"DIRECT\";\n"
                   f"  return \"PROXY {ph}:{MIXED_PORT}; SOCKS5 {ph}:{MIXED_PORT}; DIRECT\";\n"
                   "}\n")
            return self._send(200, pac, "application/x-ns-proxy-autoconfig")
        if u.path == "/api/ip":
            return self._send(200, {"exit": exit_ip(force=True)})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        b = self._body()
        act = u.path.rsplit("/", 1)[-1]
        with _lock:
            if act == "toggle":
                rc, out = run([SG_BIN, "toggle"], timeout=90)
                return self._send(200, {"ok": rc == 0, "out": out[-800:], "status": status()})
            if act == "on":
                rc, out = run([SG_BIN, "on"], timeout=90)
                return self._send(200, {"ok": rc == 0, "out": out[-800:], "status": status()})
            if act == "off":
                rc, out = run([SG_BIN, "off"], timeout=60)
                return self._send(200, {"ok": rc == 0, "out": out[-800:], "status": status(True)})
            if act == "select":
                name = b.get("name", "")
                try:
                    api(f"/proxies/{urllib.parse.quote(GROUP)}", "PUT", {"name": name})
                    return self._send(200, {"ok": True, "status": status(True)})
                except Exception as e:
                    return self._send(200, {"ok": False, "error": str(e)[:200], "status": status()})
            if act == "mode":
                m = b.get("mode", "rule")
                try:
                    api("/configs", "PATCH", {"mode": m})
                    if m == "global":
                        api("/proxies/GLOBAL", "PUT", {"name": GROUP})
                    return self._send(200, {"ok": True, "status": status()})
                except Exception as e:
                    return self._send(200, {"ok": False, "error": str(e)[:200], "status": status()})
            if act == "test":
                delays = {}
                try:
                    delays = api(f"/group/{urllib.parse.quote(GROUP)}/delay?url="
                                 "http://www.gstatic.com/generate_204&timeout=5000")
                except Exception as e:
                    return self._send(200, {"ok": False, "error": str(e)[:200]})
                return self._send(200, {"ok": True, "delays": delays, "status": status(True)})
            if act == "sub":
                rc, out = run([SG_BIN, "sub"], timeout=180)
                return self._send(200, {"ok": rc == 0, "out": out[-1000:], "status": status(True)})
        return self._send(404, {"error": "not found"})


def main():
    srv = ThreadingHTTPServer((WEB_HOST, WEB_PORT), Handler)
    print(f"SG-VPN 面板: http://{WEB_HOST}:{WEB_PORT}  代理端口 {MIXED_PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
