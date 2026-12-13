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
    series = defaultdict(list)
    errors = Counter()
    for row in events:
        try:
            t = row["time"]
            when = (
                datetime.fromtimestamp(t + 978307200, ZONE)
                if isinstance(t, (float, int))
                else datetime.fromisoformat(t)
            )
            when = when.astimezone(ZONE) if when.tzinfo else when.replace(tzinfo=ZONE)
            if row.get("category") not in ("recovery", "probe", "routineResult", "wakeResult"):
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
                kind = {"probe": "探测", "routineResult": "日常恢复", "wakeResult": "唤醒计时"}[
                    row["category"]
                ]
                ok = row["outcome"] == "succeeded"
                groups[key, period, kind].append((ok, latency))
                if not ok:
                    errors[kind] += 1
                if name and network and service and kind == "探测":
                    series[key, period].append((when, ok, latency))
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
    warnings = []
    choices = defaultdict(list)
    for ((node, network, service), period), items in series.items():
        items.sort(key=lambda x: x[0])
        if len(items) < 5:
            continue
        window = items[-10:]
        times = [n for _, ok, n in window if ok and n is not None]
        if len(times) >= 4 and len(times) / len(window) >= 0.8:
            choices[network, service, period].append((median(times), node, len(window)))
        if len(items) >= 20:
            previous = [n for _, ok, n in items[-20:-10] if ok and n is not None]
            if (
                len(previous) >= 6
                and len(times) >= 6
                and median(times) > median(previous) * 1.5
                and median(times) - median(previous) >= 50
            ):
                warnings.append(
                    dict(
                        线路=node,
                        网络=network,
                        时段=period,
                        之前中位=median(previous),
                        最近中位=median(times),
                    )
                )
    suggestions = []
    for (network, service, period), rows in choices.items():
        if len(rows) > 1:
            speed, node, count = min(rows)
            suggestions.append(
                dict(网络=network, 时段=period, 目标=service, 优先复测=node, 中位毫秒=speed, 近期样本=count)
            )
    return dict(
        分组=results,
        延迟恶化=warnings,
        同场景对比=suggestions,
        失败终态=dict(errors),
        缺口=dict(missing),
        说明="仅为观测成功率，非在线率。上海时间 19–23 时为晚高峰，0–7 时为凌晨。匿名编号只适用于本次输入。",
    )


def read_events(paths):
    for path in paths:
        with path.open() as f:
            for line in f:
                if line.strip():
                    try:
                        row = json.loads(line)
                        yield row if isinstance(row, dict) else {}
                    except ValueError:
                        yield {}


if __name__ == "__main__":
    folder = Path.home() / "Library/Application Support/Qingzhou"
    paths = [Path(v).expanduser() for v in sys.argv[1:]] or [
        p for p in (folder / "network-events.jsonl", folder / "route-observations.jsonl") if p.is_file()
    ]
    if not paths:
        sys.exit("本机尚无线路样本")
    print(json.dumps(report(read_events(paths)), ensure_ascii=False, indent=2, allow_nan=False))
