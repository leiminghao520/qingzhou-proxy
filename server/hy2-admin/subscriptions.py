import hashlib
from pathlib import Path
import json
import re
from urllib.parse import quote

import yaml
from vless import uri as vless_uri


_PORT_RANGE = re.compile(r"^\d{1,5}(-\d{1,5})?(,\d{1,5}(-\d{1,5})?)*$")


def hy2_tuning(ports="", up_mbps="", down_mbps=""):
    """校验 HY2 传输调优参数；全部为空返回 None，表示订阅输出保持原样。"""
    ports = (ports or "").strip()
    up_mbps = str(up_mbps or "").strip()
    down_mbps = str(down_mbps or "").strip()
    if not (ports or up_mbps or down_mbps):
        return None
    if ports:
        if not _PORT_RANGE.match(ports):
            raise ValueError("HY2_HOP_PORTS 格式无效")
        for part in ports.split(","):
            start, _, end = part.partition("-")
            low, high = int(start), int(end or start)
            if not (1 <= low <= high <= 65535):
                raise ValueError("HY2_HOP_PORTS 端口超出范围")
    values = {}
    for key, value in (("up", up_mbps), ("down", down_mbps)):
        if value:
            if not value.isdigit() or not (1 <= int(value) <= 100000):
                raise ValueError("HY2 带宽必须是 1-100000 的整数 Mbps")
            values[key] = int(value)
    return {"ports": ports or None, "up": values.get("up"), "down": values.get("down")}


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


def _shadowrocket_config(server, port, auth, sni, label):
    # Shadowrocket's line-oriented format does not quote names. Keep the
    # display label readable while preventing delimiters/newlines from
    # changing the generated configuration structure.
    node_name = re.sub(r"[\r\n,=]+", "_", label).strip() or "HY2"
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
            f"{node_name} = hysteria2, {server}, {int(port)}, auth={auth}, peer={sni}, udp=1",
            "",
            "[Proxy Group]",
            f"PROXY = select, {node_name}",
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
            {
                "name": label,
                "type": "hysteria2",
                "server": server,
                "port": int(port),
                "password": auth,
                "sni": sni,
                "skip-cert-verify": False,
                "udp": True,
            }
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
    if tuning:
        # Mihomo：ports 为跳跃端口列表，up/down 启用 Brutal 拥塞控制。
        proxy = config["proxies"][0]
        if tuning.get("ports"):
            proxy["ports"] = tuning["ports"]
        if tuning.get("up"):
            proxy["up"] = f"{tuning['up']} Mbps"
        if tuning.get("down"):
            proxy["down"] = f"{tuning['down']} Mbps"
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)


def _sing_box_config(server, port, auth, sni, label, tuning=None):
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
            {
                "type": "hysteria2",
                "tag": "proxy",
                "server": server,
                "server_port": int(port),
                "password": auth,
                "tls": {"enabled": True, "server_name": sni},
            },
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
    if tuning:
        # sing-box：server_ports 与 server_port 冲突，设置跳跃端口时移除单端口。
        outbound = config["outbounds"][0]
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
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


def _qingzhou_config(username, server, port, password, sni, label, tuning=None):
    # 规则模板只包含配置和资产，设备密码在受令牌保护的订阅响应中动态生成。
    path = Path(__file__).resolve().with_name("qingzhou-default.json")
    content = path.read_bytes()
    if len(content) > 1024 * 1024:
        raise ValueError("qingzhou template exceeds size limit")
    template = json.loads(content)
    if template.get("version") != 1 or not template.get("rules"):
        raise ValueError("invalid qingzhou template")
    configuration = json.dumps(template, ensure_ascii=False, separators=(",", ":"))
    return json.dumps({
        "format": "qingzhou.subscription", "version": 1,
        "name": "轻舟 VPS 完整配置",
        "revision": hashlib.sha256(configuration.encode("utf-8")).hexdigest(),
        "configurationJSON": configuration,
        "nodes": [_hy2_uri(username, server, port, password, sni, label, tuning)],
    }, ensure_ascii=False, separators=(",", ":")) + "\n"


def render_subscription(kind, username, server, port, password, tls_sni=None, display_name=None, vless=None, tuning=None):
    body = _render_subscription(kind, username, server, port, password, tls_sni, display_name, tuning)
    if vless is None:
        return body
    if kind in ('hy2', 'shadowrocket'):
        return body + vless_uri(vless) + '\n'
    if kind == 'qingzhou':
        config = json.loads(body)
        config['nodes'].append(vless_uri(vless))
        return json.dumps(config, ensure_ascii=False, separators=(',', ':')) + '\n'
    if kind == 'mihomo':
        config = yaml.safe_load(body)
        config['proxies'].append({'name': vless['name'], 'type': 'vless', 'server': vless['server'],
            'port': vless['port'], 'uuid': vless['uuid'], 'network': 'tcp', 'tls': True,
            'flow': 'xtls-rprx-vision', 'servername': vless['server_name'], 'client-fingerprint': 'chrome',
            'reality-opts': {'public-key': vless['public_key'], 'short-id': vless['short_id']}, 'udp': True})
        config['proxy-groups'][0]['proxies'].insert(1, vless['name'])
        return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
    if kind == 'sing-box':
        config = json.loads(body)
        config['outbounds'][0]['tag'] = 'hy2'
        config['outbounds'].insert(0, {'type': 'selector', 'tag': 'proxy', 'outbounds': ['hy2', 'vless-tcp'], 'default': 'hy2'})
        config['outbounds'].append({'type': 'vless', 'tag': 'vless-tcp', 'server': vless['server'],
            'server_port': vless['port'], 'uuid': vless['uuid'], 'flow': 'xtls-rprx-vision',
            'tls': {'enabled': True, 'server_name': vless['server_name'],
                'utls': {'enabled': True, 'fingerprint': 'chrome'},
                'reality': {'enabled': True, 'public_key': vless['public_key'], 'short_id': vless['short_id']}}})
        return json.dumps(config, ensure_ascii=False, indent=2) + '\n'
    # Shadowrocket 完整配置复用原规则，仅扩展节点与选择组。
    name = re.sub(r'[\r\n,=]+', '_', vless['name']).strip()
    line = (f"{name} = vless, {vless['server']}, {vless['port']}, username={vless['uuid']}, "
            f"tls=true, peer={vless['server_name']}, reality-pbk={vless['public_key']}, "
            f"reality-sid={vless['short_id']}, flow=xtls-rprx-vision, udp=1")
    body = body.replace('[Proxy]\n', '[Proxy]\n' + line + '\n', 1)
    return re.sub(r'^(PROXY = select, .+)$', lambda match: match[1] + ', ' + name, body, count=1, flags=re.MULTILINE)


def _render_subscription(kind, username, server, port, password, tls_sni=None, display_name=None, tuning=None):
    sni = tls_sni or server
    label = display_name or username
    auth = f"{username}:{password}"
    if kind == "qingzhou":
        return _qingzhou_config(username, server, port, password, sni, label, tuning)
    if kind == "hy2":
        return _hy2_uri(username, server, port, password, sni, label, tuning) + "\n"
    if kind == "shadowrocket":
        return _hy2_uri(username, server, port, password, sni, label, tuning) + "\n"
    if kind == "shadowrocket-full":
        return _shadowrocket_config(server, port, auth, sni, label)
    if kind == "mihomo":
        return _mihomo_config(server, port, auth, sni, label, tuning)
    if kind == "sing-box":
        return _sing_box_config(server, port, auth, sni, label, tuning)
    raise ValueError("unsupported subscription format")
