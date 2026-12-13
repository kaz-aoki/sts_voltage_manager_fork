"""Offline test. Run with python3 -B check_voltage_ctl.py [1|2]."""
import tempfile
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch
from pathlib import Path
import sts_voltage_ctl as ctl
import sts_voltage_manager_scl as g


def check():
    root = g.root = tk.Tcl()
    root.grab_current = lambda: None
    g.subprocess = Mock()
    g.write_snmp_value = Mock()
    g.start_ramp = Mock(return_value=True)
    g.stop_task = Mock()
    g.confirm_marked_operation = Mock(return_value=True)
    sensors = [s for s in g.d_sens.values() if s.isdigit()]
    s = sensors[0]
    g.marked_sensors = {m: tk.BooleanVar(root, True) for m in sensors}
    g.marked_lv_sides = {(m, side): tk.BooleanVar(root, side == "N")
                         for m in sensors for side in "PN"}
    g.last_sample = {oid: dict.fromkeys(g.number_to_name, "0") for oid in g.object_list}
    g.sample_time = time.monotonic()

    def wait(predicate):
        end = time.monotonic() + 3
        while not predicate():
            assert time.monotonic() < end
            root.update()
            time.sleep(.005)

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
        ctl.address = lambda w: tmp + "/" + w
        ctl.listen(root, g.control_window, g.dispatch_control)

        def call(cmd):
            future = pool.submit(ctl.request, g.control_window, cmd.split())
            wait(future.done)
            return future.result()

        original = g.checkbox_snapshot()
        g.marks_path = Path(tmp) / "checkbox_defaults.csv"
        assert "error" in call("apply checks load")
        defaults = {m: {"HV": 0, "P": 1, "N": 0} for m in sensors}
        g.checkbox_csv.save(g.marks_path, defaults)
        check = call("preview checks check")
        assert not check["matches"] and len(check["differences"]) == 3 * len(sensors)
        assert call("preview checks load")["state"] == "preview"
        assert g.checkbox_snapshot() == original
        g.lv_busy = True
        assert "error" in call("apply checks load")
        g.lv_busy = False
        assert call("apply checks load")["matches"]
        assert call("preview checks check")["differences"] == []
        assert call("preview checks snapshot")["snapshot"] == defaults
        assert call("preview lv on all")["targets"] == [[m, "P"] for m in sensors]
        out = Path(tmp) / "テスト selection.csv"
        with patch.object(ctl.sys, "argv", ["ctl", "-w", g.control_window, "--apply",
                                            "checks", "save", str(out)]), patch("builtins.print"):
            for expected in [0, 1]:
                future = pool.submit(ctl.main)
                wait(future.done)
                assert future.result() == expected
        assert out.read_bytes() == g.marks_path.read_bytes()
        for body in [f"{s},0,1,0", f"{s},1,0,0\n{s},0,1,1", f"{s},1,2,0"]:
            g.marks_path.write_text("sensor,HV,P,N\n" + body + "\n")
            assert "error" in call("apply checks load")
            assert g.checkbox_snapshot() == defaults
        g.checkbox_csv.save(g.marks_path, original, overwrite=True)
        with patch.object(g, "messagebox") as dialogs, patch.object(g, "filedialog") as files:
            g.checkbox_dialog("check")
            assert g.checkbox_snapshot() == defaults
            g.checkbox_dialog("load")
            assert g.checkbox_snapshot() == original
            files.asksaveasfilename.return_value = str(out)
            g.checkbox_dialog("save")
            assert out.read_bytes() == g.marks_path.read_bytes()
            dialogs.showerror.assert_not_called()
            if g.control_window != "full":
                files.asksaveasfilename.return_value = str(g.marks_path)
                g.checkbox_dialog("save")
                dialogs.showerror.assert_called_once()
        g.write_snmp_value.assert_not_called()
        g.start_ramp.assert_not_called()
        assert call("preview status")["modules"] == sensors
        assert len(call("preview hv up all")["starts"]) == len(sensors)
        assert len(call("preview lv off all")["channels"]) == 2 * len(sensors)
        assert "error" in call(f"apply hv on {s} P")
        assert "error" in call("apply lv on 999 N")
        assert "error" in call(f"apply lv on {s}")
        assert len(call(f"preview lv on {s} PN")["channels"]) == 4
        g.write_snmp_value.assert_not_called()
        g.start_ramp.assert_not_called()
        assert call(f"apply hv on {s}")["state"] == "queued"
        wait(lambda: not g.remote_pending)
        g.start_ramp.assert_called_once_with(s, "RampUp", 15, 5, 0., 75.)
        p, n = g.search_HVch_number(s)
        for ch in (p, n):
            g.last_sample["outputVoltage"][ch] = "75"
            g.last_sample["outputSwitch"][ch] = "1"
        assert call("preview hv down all")["starts"] == {s: 75.}
        g.last_sample["outputVoltage"][n] = "70"
        assert "error" in call(f"apply hv off {s}")
        g.active_ramps[s] = Mock()
        assert call("apply hv stop all")["targets"] == [s]
        g.stop_task.assert_called_once_with(s)
        g.active_ramps.clear()
        assert call(f"apply lv off {s} N")["state"] == "queued"
        wait(lambda: not g.remote_pending and not g.lv_busy)
        assert [c.args for c in g.write_snmp_value.call_args_list] == [
            ("outputSwitch", g.name_to_number[s + "_N" + rail], "i", "0")
            for rail in ("2.5", "2.3")]
        assert call("preview status")["lv_result"] == "writes complete"
        g.confirm_marked_operation.assert_not_called()
        g.confirm_marked_operation.return_value = False
        g.switch_marked_lv(True)
        g.ramp_marked_sensors("RampUp")
        assert g.confirm_marked_operation.call_count == 2
        assert not g.subprocess.mock_calls
        print(g.control_window, sensors, "OK")


if __name__ == "__main__":
    check()
