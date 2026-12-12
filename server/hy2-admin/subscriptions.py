import hashlib
from pathlib import Path
import json
import re
from urllib.parse import quote

import yaml
from subscription_options import FORMATS, hy2_tuning as hy2_tuning
from vless import uri as vless_uri


def _hy2_uri(username, server, port, password, sni, label, tuning=None):
    auth = f"{username}:{password}"
    # 端口跳跃与带宽沿用常见客户端（含汐航）识别的 mport/upmbps/downmbps 参数。
    extra = ""
    if tuning:
        if tuning.get("ports"):
            extra += f"&mport={quote(tuning['ports'], safe=',')}"
        if tuning.get("up"):
            extra += f"&upmbps={tuning['up']}"
        if tuning.get("down"):
            extra += f"&downmbps={tuning['down']}"
    return (
        f"hysteria2://{quote(auth, safe='')}@{server}:{int(port)}/"
        f"?sni={quote(sni, safe='')}{extra}#{quote(label, safe='')}"
    )


def _shadowrocket_config(server, port, auth, sni, label, vless):
    # 行式配置不能引用名称，先替换分隔符和换行。
    node_name = re.sub(r"[\r\n,=]+", "_", label).strip() or "HY2"
    nodes = [f"{node_name} = hysteria2, {server}, {int(port)}, auth={auth}, peer={sni}, udp=1"]
    choices = [node_name]
    if vless:
        name = re.sub(r'[\r\n,=]+', '_', vless['name']).strip()
        line = (f"{name} = vless, {vless['server']}, {vless['port']}, username={vless['uuid']}, "
                f"tls=true, peer={vless['server_name']}, reality-pbk={vless['public_key']}, "
                f"reality-sid={vless['short_id']}, flow=xtls-rprx-vision, udp=1")
        nodes.insert(0, line)
        choices.append(name)
    return "\n".join(
        (
            "[General]",
            "ipv6 = false",
            "dns-server = 223.5.5.5, 119.29.29.29",
            "fallback-dns-server = 8.8.8.8, 1.1.1.1",
            "bypass-system = true",
            "skip-proxy = 127.0.0.1, localhost, *.local, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16",
            "",
            "[Proxy]",
            *nodes,
            "",
            "[Proxy Group]",
            "PROXY = select, " + ", ".join(choices),
            "",
            "[Rule]",
            "IP-CIDR,10.0.0.0/8,DIRECT,no-resolve",
            "IP-CIDR,172.16.0.0/12,DIRECT,no-resolve",
            "IP-CIDR,192.168.0.0/16,DIRECT,no-resolve",
            "IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
            "GEOIP,CN,DIRECT",
            "FINAL,PROXY",
            "",
        )
    )


def _mihomo_node(server, port, auth, sni, label, tuning):
    proxy = {
        "name": label,
        "type": "hysteria2",
        "server": server,
        "port": int(port),
        "password": auth,
        "sni": sni,
        "skip-cert-verify": False,
        "udp": True,
    }
    if tuning:
        # Mihomo：ports 为跳跃端口列表，up/down 启用 Brutal 拥塞控制。
        if tuning.get("ports"):
            proxy["ports"] = tuning["ports"]
        if tuning.get("up"):
            proxy["up"] = f"{tuning['up']} Mbps"
        if tuning.get("down"):
            proxy["down"] = f"{tuning['down']} Mbps"
    return proxy


def _mihomo_config(server, port, auth, sni, label, tuning=None):
    config = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "ipv6": False,
        "unified-delay": True,
        "tcp-concurrent": True,
        "profile": {"store-selected": True, "store-fake-ip": True},
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "default-nameserver": ["223.5.5.5", "119.29.29.29"],
            "nameserver": [
                "https://dns.alidns.com/dns-query",
                "https://doh.pub/dns-query",
            ],
            "fallback": [
                "https://8.8.8.8/dns-query#PROXY",
                "https://1.1.1.1/dns-query#PROXY",
            ],
            "proxy-server-nameserver": [
                "https://dns.alidns.com/dns-query",
                "https://doh.pub/dns-query",
            ],
            "fallback-filter": {
                "geoip": True,
                "geoip-code": "CN",
                "domain": [
                    "+.google.com",
                    "+.googleapis.com",
                    "+.openai.com",
                    "+.chatgpt.com",
                    "+.github.com",
                    "+.youtube.com",
                ],
            },
        },
        "proxies": [
            _mihomo_node(server, port, auth, sni, label, tuning)
        ],
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": [label, "DIRECT"]}
        ],
        "rules": [
            "IP-CIDR,10.0.0.0/8,DIRECT,no-resolve",
            "IP-CIDR,172.16.0.0/12,DIRECT,no-resolve",
            "IP-CIDR,192.168.0.0/16,DIRECT,no-resolve",
            "IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
            "GEOSITE,cn,DIRECT",
            "GEOIP,CN,DIRECT,no-resolve",
            "MATCH,PROXY",
        ],
    }
    return config


def _sing_box_node(server, port, auth, sni, tuning):
    outbound = {
        "type": "hysteria2",
        "tag": "proxy",
        "server": server,
        "server_port": int(port),
        "password": auth,
        "tls": {"enabled": True, "server_name": sni},
    }
    if tuning:
        # sing-box：server_ports 与 server_port 冲突，设置跳跃端口时移除单端口。
        if tuning.get("ports"):
            outbound.pop("server_port")
            outbound["server_ports"] = [part.replace("-", ":") if "-" in part else f"{part}:{part}"
                                        for part in tuning["ports"].split(",")]
            outbound["hop_interval"] = "60s"
            outbound["hop_interval_max"] = "180s"
        if tuning.get("up"):
            outbound["up_mbps"] = tuning["up"]
        if tuning.get("down"):
            outbound["down_mbps"] = tuning["down"]
    return outbound


def _sing_box_config(server, port, auth, sni, tuning=None):
    config = {
        "log": {"level": "info", "timestamp": True},
        "dns": {
            "servers": [
                {
                    "type": "udp",
                    "tag": "dns-cn",
                    "server": "223.5.5.5",
                    "server_port": 53,
                },
                {
                    "type": "tls",
                    "tag": "dns-global",
                    "server": "8.8.8.8",
                    "server_port": 853,
                    "tls": {"enabled": True, "server_name": "dns.google"},
                    "detour": "proxy",
                },
            ],
            "rules": [
                {
                    "rule_set": "geosite-cn",
                    "action": "route",
                    "server": "dns-cn",
                }
            ],
            "final": "dns-global",
        },
        "inbounds": [
            {
                "type": "mixed",
                "tag": "mixed-in",
                "listen": "127.0.0.1",
                "listen_port": 2080,
                "set_system_proxy": False,
            }
        ],
        "outbounds": [
            _sing_box_node(server, port, auth, sni, tuning),
            {"type": "direct", "tag": "direct"},
        ],
        "route": {
            "rules": [
                {"action": "sniff"},
                {"protocol": "dns", "action": "hijack-dns"},
                {"ip_is_private": True, "outbound": "direct"},
                {
                    "rule_set": ["geosite-cn", "geoip-cn"],
                    "outbound": "direct",
                },
            ],
            "rule_set": [
                {
                    "type": "remote",
                    "tag": "geosite-cn",
                    "format": "binary",
                    "url": "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-cn.srs",
                    "download_detour": "proxy",
                    "update_interval": "1d",
                },
                {
                    "type": "remote",
                    "tag": "geoip-cn",
                    "format": "binary",
                    "url": "https://raw.githubusercontent.com/SagerNet/sing-geoip/rule-set/geoip-cn.srs",
                    "download_detour": "proxy",
                    "update_interval": "1d",
                },
            ],
            "final": "proxy",
            "auto_detect_interface": True,
            "default_domain_resolver": "dns-cn",
        },
        "experimental": {"cache_file": {"enabled": True}},
    }
    return config


def _qingzhou_config(nodes):
    # 规则模板只包含配置和资产，设备密码在受令牌保护的订阅响应中动态生成。
    path = Path(__file__).resolve().with_name("qingzhou-default.json")
    content = path.read_bytes()
    if len(content) > 1024 * 1024:
        raise ValueError("qingzhou template exceeds size limit")
    template = json.loads(content)
    if template.get("version") != 1 or not template.get("rules"):
        raise ValueError("invalid qingzhou template")
    configuration = json.dumps(template, ensure_ascii=False, separators=(",", ":"))
    return {
        "format": "qingzhou.subscription", "version": 1,
        "name": "轻舟 VPS 完整配置",
        "revision": hashlib.sha256(configuration.encode("utf-8")).hexdigest(),
        "configurationJSON": configuration,
        "nodes": nodes,
    }


def _mihomo_tcp(vless):
    return {
        "name": vless["name"], "type": "vless", "server": vless["server"],
        "port": vless["port"], "uuid": vless["uuid"], "network": "tcp", "tls": True,
        "flow": "xtls-rprx-vision", "servername": vless["server_name"], "client-fingerprint": "chrome",
        "reality-opts": {"public-key": vless["public_key"], "short-id": vless["short_id"]}, "udp": True,
    }


def _sing_box_tcp(vless):
    return {
        "type": "vless", "tag": "vless-tcp", "server": vless["server"],
        "server_port": vless["port"], "uuid": vless["uuid"], "flow": "xtls-rprx-vision",
        "tls": {
            "enabled": True, "server_name": vless["server_name"],
            "utls": {"enabled": True, "fingerprint": "chrome"},
            "reality": {"enabled": True, "public_key": vless["public_key"], "short_id": vless["short_id"]},
        },
    }


def render_subscription(kind, username, server, port, password, tls_sni=None, display_name=None, vless=None, tuning=None):
    if kind not in FORMATS:
        raise ValueError("unsupported subscription format")
    sni = tls_sni or server
    label = display_name or username
    auth = f"{username}:{password}"
    if not FORMATS[kind].tuning:
        tuning = None
    if kind == "shadowrocket-full":
        return _shadowrocket_config(server, port, auth, sni, label, vless)
    if kind == "mihomo":
        config = _mihomo_config(server, port, auth, sni, label, tuning)
        if vless:
            config["proxies"].append(_mihomo_tcp(vless))
            config["proxy-groups"][0]["proxies"].insert(1, vless["name"])
        return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
    if kind == "sing-box":
        config = _sing_box_config(server, port, auth, sni, tuning)
        if vless:
            outbounds = config["outbounds"]
            outbounds[0]["tag"] = "hy2"
            outbounds.insert(0, {"type": "selector", "tag": "proxy", "outbounds": ["hy2", "vless-tcp"], "default": "hy2"})
            outbounds.append(_sing_box_tcp(vless))
        return json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    nodes = [_hy2_uri(username, server, port, password, sni, label, tuning)]
    if vless:
        nodes.append(vless_uri(vless))
    if kind == "qingzhou":
        return json.dumps(_qingzhou_config(nodes), ensure_ascii=False, separators=(",", ":")) + "\n"
    return "\n".join(nodes) + "\n"
