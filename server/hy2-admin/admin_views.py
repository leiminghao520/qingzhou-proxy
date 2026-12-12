"""后台展示数据。单张卡片的数据无效时，其余页面仍可使用。"""
import math
import sqlite3
from datetime import datetime, timedelta, timezone

from client_cache import parse_cache, parse_timestamp, read_manifest
from vless import node, public_settings, uri


BEIJING = timezone(timedelta(hours=8))


def bjtime(value):
    try:
        return parse_timestamp(value).astimezone(BEIJING).strftime('%Y-%m-%d %H:%M')
    except (ValueError, TypeError, OverflowError):
        return '尚无记录'


def unixtime(value):
    try:
        return datetime.fromtimestamp(int(value), BEIJING).strftime('%Y-%m-%d %H:%M')
    except (ValueError, TypeError, OverflowError, OSError):
        return '尚无记录'


def tcp_preview(path, device, fernet):
    if not path:
        return None
    try:
        settings = public_settings(path)
    except (OSError, ValueError):
        return None
    password = fernet.decrypt(device['encrypted_password']).decode()
    tcp = node(settings, device['auth_id'], password, device['name'])
    return {**tcp, 'uri': uri(tcp)}


def _number(value):
    if type(value) in (int, float) and 0 <= value <= 1e308 and math.isfinite(value):
        return value
    return None


def _package(pkg, resource_type):
    unit = pkg.get('unit')
    if unit not in ('GB', 'GiB'):
        scope = pkg.get('scope') or resource_type
        unit = {'instance_package': 'GiB', 'lighthouse': 'GiB', 'shared_package': 'GB', 'cvm': 'GB'}.get(scope)
    total, remaining = _number(pkg.get('total_gb')), _number(pkg.get('remaining_gb'))
    percent = None
    if total and remaining is not None and remaining <= total:
        percent = round((1 - remaining / total) * 100, 1)

    def amount(value):
        return f'{value:.1f} {unit}' if value is not None and unit else '—'

    return {**pkg, 'total': amount(total), 'remaining': amount(remaining), 'percent': percent}


def _card(row):
    card = parse_cache(row)
    data = card['data']
    if not isinstance(data, dict):
        return None
    if row['key'] == 'billing':
        packages = data.get('packages')
        data['packages'] = [_package(p, data.get('resource_type')) for p in packages if isinstance(p, dict)] if isinstance(packages, list) else []
    else:
        resources = data.get('resources')
        data['resources'] = {k: _number(resources.get(k)) for k in (
            'load', 'memory_available', 'disk_free'
        )} if isinstance(resources, dict) else None
    return card


def read_client_cache(conn, backup_dir=None):
    cache = {'status': None, 'billing': None, 'backup': None}
    try:
        rows = conn.execute("SELECT key, value, captured_at FROM client_cache WHERE key IN ('status', 'billing')")
        for row in rows:
            try:
                cache[row['key']] = _card(row)
            except (ValueError, TypeError):
                continue
    except sqlite3.OperationalError:
        pass
    try:
        configured = conn.execute("SELECT 1 FROM settings WHERE key='backup_recipient'").fetchone() is not None
    except sqlite3.OperationalError:
        configured = False
    try:
        latest = read_manifest(backup_dir) if backup_dir else None
    except (OSError, ValueError):
        latest = None
    if latest:
        latest['size'] = _number(latest.get('size'))
    cache['backup'] = {'configured': configured, 'latest': latest}
    return cache
