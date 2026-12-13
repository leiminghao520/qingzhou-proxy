"""本地读取汐航事件或脱敏探测 JSONL。仅报告观察，不切换节点。"""

import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

ZONE = timezone(timedelta(hours=8))


def report(events):
    groups = defaultdict(list)
    recoveries = defaultdict(list)
    missing = Counter()
    labels = {}
    for row in events:
        try:
            t = row["time"]
            when = (
                datetime.fromtimestamp(t + 978307200, ZONE)
                if isinstance(t, (float, int))
                else datetime.fromisoformat(t)
            )
            when = when.astimezone(ZONE) if when.tzinfo else when.replace(tzinfo=ZONE)
            if row.get("category") not in ("recovery", "probe"):
                continue
            name = row.get("node")
            network = row.get("network")
            service = row.get("service")
            if not name:
                missing["无节点的事件"] += 1
            key = tuple(
                labels.setdefault((i, v), f"{i}-{len(labels) + 1}") if v else "未知"
                for i, v in zip(("线路", "网络", "目标"), (name, network, service))
            )
            period = "晚高峰" if 19 <= when.hour < 23 else "凌晨" if when.hour < 7 else "其他时段"
            if row["category"] == "recovery":
                if row.get("recoveryID"):
                    recoveries[row["recoveryID"]].append((when, key, period, row))
                else:
                    missing["缺恢复编号"] += 1
            else:
                latency = row.get("latency_ms")
                if latency is not None and (not math.isfinite(latency) or latency < 0):
                    raise ValueError
                if row["outcome"] not in ("succeeded", "failed"):
                    raise ValueError
                groups[key, period, "探测"].append((row["outcome"] == "succeeded", latency))
        except (KeyError, TypeError, ValueError, OverflowError):
            missing["无效记录"] += 1
    for rows in recoveries.values():
        rows.sort(key=lambda r: r[0])
        start, key, period, first = rows[0]
        end, _, _, last = rows[-1]
        if last.get("outcome") == "cancelled":
            missing["已取消"] += 1
            continue
        if last.get("reason") not in ("wakeRecovered", "wakeStopped") or len({r[1] for r in rows}) > 1:
            missing["无终态或跨线路"] += 1
            continue
        elapsed = (end - start).total_seconds() * 1000 if first.get("outcome") == "started" else None
        groups[key, period, "唤醒"].append((last["reason"] == "wakeRecovered", elapsed))
    results = []
    for ((node, network, service), period, kind), items in sorted(groups.items()):
        times = sorted(t for ok, t in items if ok and t is not None)
        results.append(
            dict(
                线路=node,
                网络=network,
                目标=service,
                时段=period,
                类型=kind,
                观察数=len(items),
                成功数=sum(ok for ok, _ in items),
                成功率=round(sum(ok for ok, _ in items) / len(items), 4),
                有耗时数=len(times),
                成功耗时中位毫秒=round(median(times), 2) if times else None,
                P95毫秒=round(times[math.ceil(len(times) * 0.95) - 1], 2) if len(times) >= 20 else None,
            )
        )
    return dict(
        分组=results,
        缺口=dict(missing),
        说明="仅为观测成功率，非在线率。上海时间 19–23 时为晚高峰，0–7 时为凌晨。匿名编号只适用于本次输入。",
    )


if __name__ == "__main__":
    path = (
        Path(sys.argv[1]).expanduser()
        if len(sys.argv) > 1
        else Path.home() / "Library/Application Support/Qingzhou/network-events.jsonl"
    )
    with path.open() as f:
        print(
            json.dumps(report(json.loads(line) for line in f if line.strip()), ensure_ascii=False, indent=2)
        )
