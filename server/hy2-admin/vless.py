"""生成设备独立的 TCP 节点，不共享设备访问凭据。"""
import hashlib
import hmac
import json
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode


def device_uuid(auth_id, password):
    digest = hmac.new(password.encode(), ('qingzhou-vless-v1:' + auth_id).encode(), hashlib.sha256).digest()
    return str(uuid.UUID(bytes=digest[:16], version=4))


def public_settings(path):
    if not path:
        return None
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('VLESS 公开参数必须是对象')
    for key in ('server', 'server_name', 'public_key', 'short_id'):
        text = value.get(key)
        if not isinstance(text, str) or not text.strip() or any(c in text for c in '\r\n,'):
            raise ValueError('VLESS 公开参数缺失或无效')
    port = value.get('port')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('VLESS 端口无效')
    return value


def node(settings, auth_id, password, label):
    if settings is None:
        return None
    return {**settings, 'uuid': device_uuid(auth_id, password), 'name': label + ' · TCP 备用'}


def uri(value):
    params = {'type': 'tcp', 'security': 'reality', 'encryption': 'none',
              'sni': value['server_name'], 'fp': 'chrome', 'pbk': value['public_key'],
              'sid': value['short_id'], 'flow': 'xtls-rprx-vision'}
    return f"vless://{value['uuid']}@{value['server']}:{value['port']}?{urlencode(params)}#{quote(value['name'], safe='')}"
