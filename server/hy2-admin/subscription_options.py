"""订阅格式能力与启动参数校验。"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SubscriptionFormat:
    label: str
    filename: str
    mime: str = 'text/plain'
    tuning: bool = True


FORMATS = {
    'qingzhou': SubscriptionFormat('轻舟完整配置（节点、规则及资产）', 'qingzhou.json', 'application/json'),
    'shadowrocket': SubscriptionFormat('Shadowrocket 节点订阅', 'shadowrocket.conf'),
    'shadowrocket-full': SubscriptionFormat('Shadowrocket 完整配置', 'shadowrocket-full.conf', tuning=False),
    'mihomo': SubscriptionFormat('Mihomo / Clash 完整配置', 'mihomo.yaml', 'application/yaml'),
    'sing-box': SubscriptionFormat('sing-box 完整配置', 'sing-box.json', 'application/json'),
    'hy2': SubscriptionFormat('通用 HY2 节点', 'hy2.txt'),
}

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
