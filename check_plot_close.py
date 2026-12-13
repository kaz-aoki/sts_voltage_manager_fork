"""Test actual Tk buttons over a private socket. Requires DISPLAY, no SNMP."""
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import time
import tkinter as tk
from tkinter import ttk

import sts_voltage_ctl as ctl
import sts_voltage_manager_scl as g


def check():
    root = g.root = tk.Tk()
    root.withdraw()
    sensors = [m for m in g.d_sens.values() if m.isdigit()]
    g.marked_sensors = {m: tk.BooleanVar(root, False) for m in sensors}
    a, b = sensors[:2]
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool, \
            patch.object(ctl, "address", lambda w: tmp + "/" + w), \
            patch.object(g, "subprocess") as process:
        ctl.listen(root, g.control_window, g.dispatch_control)

        def call(command):
            result = pool.submit(ctl.request, g.control_window, command.split())
            end = time.monotonic() + 4
            while not result.done():
                assert time.monotonic() < end
                root.update()
                time.sleep(.005)
            return result.result()

        def window():
            w = tk.Toplevel(root)
            w.withdraw()
            ttk.Frame(w, name="controls").pack()
            return w

        old, active, stopped, notice, manual = [window() for _ in range(5)]
        g.show_ramp_completion(a, old, "done")
        g.show_ramp_completion(b, manual, "done")
        manual.destroy()
        g.ramp_stop_windows[b] = notice
        g.show_ramp_result(b, "interrupted", stopped.destroy)
        dialog = next(reversed(g.plot_buttons)).master
        dialog.withdraw()
        interrupt = Mock()
        g.active_ramps[a] = interrupt
        ready = call("preview status")["plots_ready"]
        assert ready == [{"module": a, "result": "completed"},
                         {"module": b, "result": "interrupted"}]
        assert call("preview plot close all")["targets"] == ready
        assert "error" in call("apply plot close 999")
        assert "error" in call("apply plot close")
        assert old.winfo_exists() and stopped.winfo_exists()
        assert call("apply plot close " + a)["closed"] == 1
        assert not old.winfo_exists() and stopped.winfo_exists()
        assert call("apply plot close " + a)["state"] == "nothing_to_close"
        assert call("apply plot close all")["closed"] == 1
        assert not any(w.winfo_exists() for w in (dialog, notice, stopped))
        assert not call("preview status")["plots_ready"]
        assert active.winfo_exists() and g.active_ramps[a] is interrupt
        interrupt.assert_not_called()
        process.assert_not_called()
        root.destroy()
        print(g.control_window, "plot close OK")


if __name__ == "__main__":
    check()
