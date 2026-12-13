import unittest

from route_quality import report


class TestQuality(unittest.TestCase):
    def test_probes(self):
        row = dict(
            node="private",
            service="example",
            time="2026-01-01T12:00:00+00:00",
            outcome="succeeded",
            category="probe",
            latency_ms=30,
        )
        data = report(
            [row] * 20
            + [
                dict(row, outcome="failed"),
                dict(row, node="other"),
                dict(row, time="2026-01-01T03:00:00+08:00"),
            ]
        )
        self.assertNotIn("private", str(data))
        self.assertEqual(len(data["分组"]), 3)
        summary = next(x for x in data["分组"] if x["观察数"] == 21)
        self.assertEqual(summary["时段"], "晚高峰")
        self.assertEqual(summary["P95毫秒"], 30)
        self.assertEqual(summary["成功数"], 20)

    def test_terminal(self):
        start = dict(category="recovery", recoveryID="one", time=10, outcome="started")
        data = report(
            [
                dict(start, time=12, outcome="succeeded", reason="wakeRecovered"),
                start,
                dict(start, recoveryID="two", outcome="cancelled", reason="wakeStopped"),
            ]
        )
        self.assertEqual(data["缺口"]["已取消"], 1)
        self.assertEqual(data["分组"][0]["成功耗时中位毫秒"], 2000)
        self.assertEqual(data["分组"][0]["线路"], "未知")
