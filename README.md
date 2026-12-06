# SG-VPN · 一键访问新加坡网络

> 自安装的 mihomo 封装：**读订阅 → 生成配置 → 一键开关**，带网页面板、命令行、掉线自愈、开机自启。
> 零外部依赖（只要 `curl` + `python3` + `bash`），不依赖 Docker，不需要 root 也能跑（代理模式）。
> 专为「只想点一下就能用新加坡节点」的场景而写，也适合挂在 NAS / 小主机 / 树莓派上常驻。

```
┌────────────┐   一键开关   ┌──────────────┐   rule/global   ┌──────────────┐
│ 网页面板   │ ───────────▶ │ mihomo 内核  │ ──────────────▶ │ 新加坡节点   │
│ :18081     │   on/off     │ :7890 混合代理│   SG 策略组     │ HY2 / VLESS  │
└────────────┘              └──────────────┘                 └──────────────┘
        ▲                          ▲
        │  CLI: sgvpn on|off|toggle │  守护: 每 60s 探活，掉线自动切换/重启
```

## 特性

| 能力 | 说明 |
| --- | --- |
| 一键开关 | 面板大圆环 / `sgvpn toggle` / `POST /api/toggle`，三种入口同一套逻辑 |
| 订阅自适应 | 支持 Clash·mihomo YAML 与 Base64 / 明文节点链接（vmess·vless·trojan·ss·hysteria2·tuic） |
| 自动建组 | 自动识别新加坡节点（`新加坡/SG/Singapore…` 关键字可配），生成 `SG` 主策略组与 `自动选择` 测速组 |
| 自愈 | 启动探针失败 → 自动切「自动选择」→ 逐个试节点；手动换到坏节点自动回退；`sgvpn watch` 常驻守护 |
| 双模式 | `rule` 国内直连 / 国外走 SG；`global` 全部走 SG（自动把 GLOBAL 绑到 SG 组） |
| 局域网共享 | `sgvpn lan on` 后手机、电视、另一台电脑填 `NAS_IP:7890` 即可用 |
| 订阅保鲜 | 缓存超 6h（可配）自动重拉；`sgvpn sub` 手动热更新 |
| 真·透明代理 | 有 root/CAP_NET_ADMIN 时 `install.sh` 自动写入 TUN（`auto-route` + `dns-hijack`） |
| GEO 内置 | `geosite.dat / geoip.dat / country.mmdb` 安装时预拉，`geox-url` 指到可用镜像，避免首启卡住 |

## 安装

```bash
git clone https://github.com/Mark-x-wang/sgvpn.git
cd sgvpn

# 订阅地址不写进仓库，安装时注入（二选一）
SG_SUB_URL='https://你的订阅地址' bash install.sh
# 或先编辑 etc/profile.conf 里的 SUB_URL，再 bash install.sh
```

`install.sh` 会依次完成：环境检查 → 下载内核（GitHub 直连 / cors.isteed.cc / gh-proxy / ghfast 多镜像回退，有 aria2c 则 16 线程分段）→ 拉订阅 → 生成并校验配置 → 装 CLI → 写开机自启 → 启动服务 → 起面板。

安装完的入口：

| 入口 | 地址 |
| --- | --- |
| 一键开关面板 | <http://127.0.0.1:18081> |
| 本地代理 | `http://127.0.0.1:7890`（HTTP 与 SOCKS5 同端口） |
| 命令行 | 安装末尾会打印绝对路径，形如 `<安装目录>/bin/sgvpn` |

```bash
export PATH="<安装目录>/bin:$PATH"
```

## 一键开关

```bash
sgvpn on        # 开：规则命中的流量走新加坡
sgvpn off       # 关：立刻恢复直连
sgvpn toggle    # 一键切换（面板圆环就是它）
sgvpn status    # 状态 + 当前节点 + 出口 IP 归属地
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `on / off / toggle / restart` | 一键开 / 关 / 切换 / 重启 |
| `status` | 运行状态、模式、当前节点、出口 IP |
| `list` | 新加坡节点列表 + 延迟 |
| `use 1` / `use auto` | 指定节点 / 自动择优（换完自动验证，不通自动回退） |
| `test` | 全节点测速 |
| `ip` | 出口 IP 与归属地 |
| `mode rule` / `global` | 规则分流 / 全局代理 |
| `sub` | 重拉订阅并热重启 |
| `web start / stop` | 启停面板 |
| `lan on / off` | 局域网共享 |
| `watch start / stop` | 掉线自愈守护 |
| `autostart on / off` | 开机自启（systemd --user 优先，其次 crontab @reboot） |
| `tun on / off` | 切换 TUN 透明代理（需 root） |
| `env` | 输出可 `source` 的代理环境变量 |
| `pac` | 输出浏览器 PAC 地址 |
| `log -n 100` | 内核日志 |

## 让流量真正走上代理

```bash
eval "$(sgvpn env)"                                  # 当前 shell
curl -s https://www.cloudflare.com/cdn-cgi/trace | grep -E 'ip|loc|colo'
# ip=<节点IP>
# loc=SG
# colo=SIN

sgvpn lan on                                         # 局域网：手机/电视填 NAS_IP:7890
sudo ./install.sh                                    # 或 sudo sgvpn tun on  → TUN 全局
```

浏览器也可用自动配置脚本 `http://127.0.0.1:18081/proxy.pac`。

## 面板 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/status` | 运行状态 / 节点 / 延迟 / 出口 IP |
| POST | `/api/toggle` | 一键开 / 关 |
| POST | `/api/select` `{"name":"节点名"}` | 切换节点 |
| POST | `/api/mode` `{"mode":"rule\|global"}` | 切换模式（global 自动绑定 SG 组） |
| POST | `/api/test` | 全节点测速 |
| POST | `/api/sub` | 刷新订阅 |
| GET | `/api/ip` · `/api/log?lines=120` · `/proxy.pac` | 出口 IP / 日志 / PAC |

```bash
curl -s -X POST http://127.0.0.1:18081/api/toggle | jq '.status | {running, selected, exit}'
```

## 目录结构

```
.
├── install.sh                 一键安装（幂等）
├── uninstall.sh               卸载（停服务 + 清自启）
├── bin/sgvpn                  CLI 主程序
├── lib/
│   ├── common.sh              启停 / 探针 / 自愈 / 控制器 API
│   ├── sub2cfg.py             订阅拉取·解析·配置生成
│   ├── watchdog.sh            守护进程
│   └── boot.sh                开机引导
├── webui/
│   ├── server.py              零依赖 Web 服务 + JSON API
│   └── index.html             一键开关面板
├── etc/
│   ├── profile.example.conf   配置模板（首次安装自动复制为 profile.conf）
│   └── profile.conf           本地配置（含订阅地址 / 控制器密钥，已被 .gitignore 排除）
└── core/ var/                 内核与运行期产物（不入库）
```

## 配置项（`etc/profile.conf`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `SUB_URL` | 空 | 订阅地址，也可用 `SG_SUB_URL` 环境变量临时注入 |
| `MIXED_PORT` | 7890 | 本地混合代理端口 |
| `API_PORT` | 9090 | mihomo 控制器端口（仅本机） |
| `WEB_PORT` / `WEB_HOST` | 18081 / 127.0.0.1 | 面板 |
| `ALLOW_LAN` | false | 局域网共享 |
| `SG_KEYWORDS` | `新加坡,SG,Singapore,…` | 新加坡节点识别关键字 |
| `TUN` | auto | `auto` 有权限才开 / `true` 强制 / `false` 关闭 |
| `MAIN_GROUP` | SG | 主策略组名 |
| `SUB_UPDATE_INTERVAL` | 21600 | 订阅自动刷新间隔（秒） |

改完执行 `sgvpn sub && sgvpn restart`。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 面板打不开 | `sgvpn web start`，看 `var/webui.log` |
| 出口 IP 查询失败 | `sgvpn test` 看哪个节点通，再 `sgvpn use auto` |
| 节点报 `REALITY authentication failed` | 该节点密钥已过期（订阅方问题），插件会自动跳过并回落 |
| 想改端口 / 开局域网 / 关 TUN | 编辑 `etc/profile.conf` → `sgvpn sub && sgvpn restart` |
| 内核日志 | `sgvpn log -n 200` |
| 内核下载总是失败 | 手动放二进制到 `core/mihomo` 并 `chmod +x`，再跑 `install.sh` |

## 说明

- 本工具只是 mihomo 内核的安装器与控制面板，**不提供任何节点或订阅**；网络流量与合规责任由使用者与其订阅服务商承担。
- 订阅地址、控制器密钥只保存在本地 `etc/profile.conf`（已加入 `.gitignore`），不会提交到仓库。
- 仅在你拥有或获授权使用的设备/网络上部署。

## License

MIT
