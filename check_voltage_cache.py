"""Offline tests. No sockets to live GUIs and no hardware access."""
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import voltage_cache as cache


def watch(directory, events, stop):
    def read():
        events.put(("read", os.getpid()))
        return dict(start=time.monotonic(), pid=os.getpid())

    def accept(sample):
        events.put((os.getpid(), sample["pid"]))

    cache.follow(directory, "test", read, accept, lambda: not stop.is_set(), 0.05)


class CacheTests(unittest.TestCase):
    def test_takeover(self):
        events = mp.Queue()
        with tempfile.TemporaryDirectory() as tmp:
            stops = [mp.Event() for _ in range(3)]
            workers = [mp.Process(target=watch, args=(Path(tmp), events, stop))
                       for stop in stops]
            try:
                for worker in workers:
                    worker.start()
                for count in (3, 2):
                    active = {w.pid for w, stop in zip(workers, stops) if not stop.is_set()}
                    seen = set()
                    owner = None
                    deadline = time.monotonic() + 5
                    while seen != active:
                        self.assertLess(time.monotonic(), deadline)
                        who, pid = events.get(timeout=3)
                        if pid not in active:
                            continue
                        owner = owner or pid
                        self.assertEqual(owner, pid)
                        if who != "read":
                            seen.add(who)
                    self.assertEqual(len(seen), count)
                    index = next(i for i,w in enumerate(workers) if w.pid == owner)
                    stops[index].set()
                    workers[index].join(2)
                    self.assertEqual(workers[index].exitcode, 0)
            finally:
                for stop in stops:
                    stop.set()
                for worker in workers:
                    worker.join(2)
                    if worker.is_alive():
                        worker.terminate()
                        worker.join()

    @patch("voltage_cache.subprocess.run")
    def test_partial(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "outputVoltage.u607 = Opaque: Float: 60 V"),
            subprocess.CompletedProcess([], 0, "outputSwitch.u607 = INTEGER: on(1)"),
            subprocess.CompletedProcess([], 0, "outputMeasurementCurrent.u606 = Float: nan A"),
            subprocess.TimeoutExpired("walk", 5),
            subprocess.CompletedProcess([], 1, "outputStatus.u607 = BITS: 80"),
        ]
        s = cache.collect("test", ["outputVoltage", "outputSwitch", cache.CURRENT,
                                   cache.LIMIT, cache.STATUS],
                          {"u606":"104_N_HV", "u607":"104_P_HV", "u700":"000"})
        self.assertEqual(s["missing"]["outputVoltage"], ["u606"])
        self.assertEqual(s["data"]["outputSwitch"], {"u607":"1"})
        self.assertEqual(s["data"][cache.CURRENT], {})
        self.assertNotIn(cache.LIMIT, s["missing"])
        self.assertEqual(s["errors"][cache.LIMIT], "timeout")
        self.assertEqual(s["data"][cache.STATUS], {})
        self.assertEqual(run.call_count, 5)
        self.assertEqual(s["reader"], "snmpbulkwalk -Cr20")
        for call in run.call_args_list:
            cmd = call.args[0]
            self.assertEqual(cmd[:2], ["snmpbulkwalk", "-Cr20"])
            self.assertEqual(cmd[cmd.index("-v") + 1], "2c")
            precision = "+0.12" if cmd[-1] == cache.CURRENT else "10.8"
            self.assertEqual(cmd[cmd.index("-Op") + 1], precision)
        self.assertTrue(cache.fresh(s["start"]))
        self.assertFalse(cache.fresh(s["start"] - 11))

    def test_consumers(self):
        import sts_voltage_manager_scl as g
        data = {oid:{} for oid in g.object_list}
        g.marked_sensors = {"104": unittest.mock.Mock()}
        data[cache.CURRENT] = {"u606":"0.000001", "u607":"-0.000002"}
        data["outputVoltage"] = {"u607":"60"}
        sample = dict(start=time.monotonic(), data=data, missing={"outputVoltage":["u606"]})
        g.accept_sample(sample)
        status = g.remote_status()
        self.assertFalse(status["sample_ok"])
        self.assertIsNone(status["channels"]["104_N_HV"]["outputVoltage"])
        self.assertEqual(g.graph_currents("u607","u606")[1:], (-2,1))
        g.accept_sample(dict(sample, start=sample["start"] - 11))
        self.assertIsNone(g.graph_currents("u607","u606"))
        self.assertIsNone(g.remote_status()["channels"]["104_P_HV"]["outputVoltage"])


if __name__ == "__main__":
    unittest.main()
