#!/usr/bin/env python3
"""Root-owned allow-listed bridge for Hysteria configuration and service state."""
import json
import os
import subprocess
import sys

def run(argv, timeout=15):
    return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=timeout, check=False)

def status():
    h = run(["systemctl", "is-active", "hysteria-server.service"])
    n = run(["systemctl", "is-active", "nginx.service"])
    a = run(["systemctl", "is-active", "hy2-auth.service"])
    # 仅在系统已部署 qz-vless.service 时附带 TCP 通道运行状态，不影响无 VLESS 节点与既有判断逻辑。
    vless_exists = run(["systemctl", "cat", "qz-vless.service"])
    vless_state = run(["systemctl", "is-active", "qz-vless.service"]).stdout.strip() if vless_exists.returncode == 0 else None
    generation = run(["systemctl", "show", "hysteria-server.service", "--property=InvocationID", "--value"])
    payload = {
        "hysteria": h.stdout.strip(),
        "nginx": n.stdout.strip(),
        "auth": a.stdout.strip(),
        "generation": generation.stdout.strip() if h.returncode == 0 and generation.returncode == 0 else None,
        "can_sync_vless": True,
        "ok": h.returncode == n.returncode == a.returncode == 0,
    }
    if vless_state is not None:
        payload["vless"] = vless_state
    return payload

def main():
    if os.geteuid() != 0: raise SystemExit("must run as root")
    if len(sys.argv) != 2: raise SystemExit("one operation required")
    op = sys.argv[1]
    if op == "status": result = status()
    elif op == "sync-vless":
        # 每次创建独立任务，避免并发设备变更被 systemctl start 合并遗漏。
        result = run(['systemd-run', '--quiet', '--wait', '--collect',
                      '--property=EnvironmentFile=/etc/hy2-admin.env',
                      '/opt/hy2-admin/.venv/bin/python', '/opt/hy2-admin/vless_sync.py'])
        if result.returncode: raise RuntimeError('TCP 设备凭据同步失败')
        result = {'ok': True}
    elif op == "reload":
        n = run(["nginx", "-t"])
        if n.returncode: raise RuntimeError("nginx validation failed")
        result = run(["systemctl", "reload", "nginx.service"])
        if result.returncode: raise RuntimeError("nginx reload failed")
        result = {"ok": True, **status()}
    # Version 2 rollback must restore code, database and configuration together.
    else: raise SystemExit("operation not allowed")
    print(json.dumps(result, ensure_ascii=False))

if __name__ == "__main__":
    try: main()
    except Exception as exc:
        print(str(exc), file=sys.stderr); raise SystemExit(1)
