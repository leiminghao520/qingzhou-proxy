import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("HY2_DATA_DIR", "/var/lib/hy2-admin"))
DATABASE = Path(os.environ.get("HY2_DATABASE", DATA_DIR / "hy2-admin.sqlite3"))
SECRET_KEY = os.environ.get("HY2_SECRET_KEY")
ENCRYPTION_KEY = os.environ.get("HY2_ENCRYPTION_KEY")
SESSION_COOKIE_SECURE = os.environ.get("HY2_COOKIE_SECURE", "1") == "1"
LOGIN_LIMIT = int(os.environ.get("HY2_LOGIN_LIMIT", "5"))
LOGIN_WINDOW_SECONDS = int(os.environ.get("HY2_LOGIN_WINDOW", "300"))
SERVER_NAME = os.environ.get("HY2_SERVER_NAME", "proxy.lmh1103.icu")
SERVER_PORT = int(os.environ.get("HY2_SERVER_PORT", "443"))
# HY2 传输调优（可选）：端口跳跃范围如 "40000-49999"，带宽单位 Mbps；留空则订阅输出保持原样。
HY2_HOP_PORTS = os.environ.get("HY2_HOP_PORTS", "").strip()
HY2_UP_MBPS = os.environ.get("HY2_UP_MBPS", "").strip()
HY2_DOWN_MBPS = os.environ.get("HY2_DOWN_MBPS", "").strip()
PUBLIC_BASE_URL = os.environ.get("HY2_PUBLIC_BASE_URL", "https://sub.lmh1103.icu")
# Shadowrocket 一键导入分组名与控制台站点标识（可选）。
SHADOWROCKET_TITLE = os.environ.get("HY2_SHADOWROCKET_TITLE", "").strip()
SITE_LABEL = os.environ.get("HY2_SITE_LABEL", "").strip()
STATS_URL = os.environ.get("HY2_STATS_URL", "http://127.0.0.1:9999")
STATS_SECRET = os.environ.get("HY2_STATS_SECRET")
HELPER_PATH = os.environ.get("HY2_HELPER_PATH", "/usr/local/sbin/hy2-admin-helper")
