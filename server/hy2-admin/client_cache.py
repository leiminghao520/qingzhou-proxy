"""联动接口与管理后台共用原始缓存和备份清单的解析规则。"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def parse_timestamp(value):
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def parse_cache(row):
    return {'captured_at': row['captured_at'], 'data': json.loads(row['value'])}


def read_manifest(directory):
    try:
        manifest = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    name = manifest.get('name') if isinstance(manifest, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r'backup-[0-9]{8}T[0-9]{6}Z\.tar\.age', name):
        raise ValueError('备份文件名无效')
    return manifest
