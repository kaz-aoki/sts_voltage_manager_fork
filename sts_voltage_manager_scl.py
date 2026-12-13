#!/usr/bin/python3
import csv
from pathlib import Path
import threading
import queue
import math
import copy
import subprocess
import time
from datetime import datetime

import sys

import tkinter as tk
from tkinter import simpledialog, messagebox, filedialog
import checkbox_csv
import voltage_cache as cache
from tkinter import font
import tkinter.ttk as ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.pyplot as plt


iwin = -1

if len(sys.argv) > 1:
    try:
        iwin = int(sys.argv[1])
    except:
        print(f'{sys.argv[0]} [1/2]')
        exit(1)

if iwin == 1:
    display_nrow = 3
    display_ncol = 2
elif iwin == 2:
    display_nrow = 3
    display_ncol = 2
else:
    display_nrow = 6
    display_ncol = 2
window_width = 1560
window_height = 810

file_name = "./Vch_name.txt"

ip = '192.168.48.46'

#d_sens = {0:'test', 1:'GBT', 2:'RP', 3:'104', 4:'106', 5:'107', 6:'109', 7:'207', 8:'RP', 9:'GBT'}
#d_sens = {0:'101', 1:'102', 2:'207', 3:'104', 4:'106', 5:'107', 6:'109', 7:'RP', 8:'GBT', 9:'RP'}
if iwin == 1:
    d_sens = {0:'101', 1:'102', 2:'103', 3:'104', 4:'106', 5:'107'}
elif iwin == 2:
    d_sens = {0:'108', 1:'109', 2:'206', 3:'207', 4:'RP', 5:'GBT'}
else:
    d_sens = {0:'101', 1:'102', 2:'103', 3:'104', 4:'106', 5:'107', 6:'108', 7:'109', 8:'206', 9:'207', 10:'RP', 11:'GBT', 12:'RP'}

update_time = 1 #second

number_to_name = {}
name_to_number = {}

all_snmp_walk_status = {}

text_update_items = []
button_update_items = []


gbt_s_nm = 0
rp_s_nm = 0

gbt_sensors = []
rp_sensors = []


object_list = ['outputVoltage','outputSwitch','outputUserConfig','outputMeasurementSenseVoltage','outputMeasurementCurrent', 'outputSupervisionMaxTerminalVoltage','outputMeasurementTerminalVoltage', cache.STATUS]

all_snmp_walk_status = {}

for obj in object_list:
    all_snmp_walk_status[obj]={}

snmp_data_lock = threading.Lock()
display_sample = None
snmp_thread_running = True

text_widget_map ={}     # key=(oid, ch_number) -> [("sensor", label, row, sens_name), ("device", label, ch_name)]
max_tv_edit_enabled = False
max_tv_labels = []

button_widget_map = {}  # key=(special, ch_number) -> [("onoff_sensor", button, row, sens_name), ...]

def add_text_widget_binding(oid, ch_name, item):
    ch_number = str(search_ch_number(ch_name))
    key = (oid, ch_number)
    text_widget_map.setdefault(key, []).append(item)

def add_button_widget_binding(kind, ch_name,item):
    ch_number = str(search_ch_number(ch_name))
    key = (kind, ch_number)
    button_widget_map.setdefault(key,[]).append(item)
    
    
with open(file_name, 'r') as file:
    for line in file:
        parts = line.strip().split(',')
        if len(parts) == 2:
            key, value = parts
            if ('GBT' in value) or ('RP' in value):
                term = value.split('_')
                sensors = term[-1]
                if 'GBT' in value:
                    gbt_sensors.append(sensors)#[101/102]
                    gbt_s_nm += 1
                else:
                    rp_sensors.append(sensors)
                    rp_s_nm += 1
                sensors = value.strip('_')
            number_to_name[key] = value

name_to_number = {v: k for k, v in number_to_name.items()}

# Only Tk callbacks read or modify this per-sensor registry.
active_ramps = {}
DEFAULT_HV_RAMP_UP_TARGET = '75'
default_marks = set()
marked_sensors = {}
marked_lv_sides = {}
marked_lv_buttons = []
hv_target_labels = {}


marks_path = Path(__file__).resolve().with_name("checkbox_defaults.csv")


def checkbox_vars(sensor):
    return {"HV": marked_sensors[sensor],
            "P": marked_lv_sides[sensor, "P"], "N": marked_lv_sides[sensor, "N"]}


def checkbox_snapshot():
    return {s: {field: int(var.get()) for field, var in checkbox_vars(s).items()}
            for s in marked_sensors}


def checkbox_command(args, apply=False):
    snapshot = checkbox_snapshot()
    if args == ["snapshot"]:
        return dict(window=control_window, snapshot=snapshot)
    if args not in (["check"], ["load"]):
        raise ValueError("Expected checks check/load/save")
    defaults = checkbox_csv.read_marks(marks_path, required=snapshot)
    differences = []
    for sensor, values in snapshot.items():
        for field, value in values.items():
            expected = int((sensor, field) in defaults)
            if value != expected:
                differences.append(dict(sensor=sensor, field=field, current=value, csv=expected))
    state = "compared"
    if args == ["load"]:
        state = "preview"
        if apply:
            if active_ramps or lv_busy or remote_pending:
                raise ValueError("Voltage operation pending or active. Checkboxes unchanged.")
            for diff in differences:
                checkbox_vars(diff["sensor"])[diff["field"]].set(diff["csv"])
            state = "loaded"
    return dict(window=control_window, modules=list(snapshot), state=state,
                matches=not differences or state == "loaded", differences=differences)


def checkbox_dialog(action):
    title = "checkbox"
    try:
        if action == "save":
            name = filedialog.asksaveasfilename(
                parent=root, title=f"表示中のモジュールを保存 ({control_window})",
                initialdir=str(marks_path.parent), defaultextension=".csv",
                filetypes=[("CSV", "*.csv"), ("All files", "*")], confirmoverwrite=True)
            if not name:
                return
            path = Path(name)
            if control_window != "full" and path.resolve() == marks_path.resolve():
                raise ValueError("分割画面から共通のDefault設定は上書きできません。別名で保存してください。")
            checkbox_csv.save(path, checkbox_snapshot(), overwrite=True)
            messagebox.showinfo(title, f"保存しました。\n{path}", parent=root)
            return
        result = checkbox_command([action], apply=True)
        lines = [f"{d['sensor']} {d['field']}  {d['current']} → {d['csv']}"
                 for d in result["differences"]]
        if not lines:
            text = "表示中の全項目が checkbox_defaults.csv と一致しています。"
        elif action == "load":
            text = "チェックを反映しました（変更前 → 変更後）。電源操作はありません。"
        else:
            text = "checkbox_defaults.csv との差分（現在 → CSV）"
        messagebox.showinfo(title, "\n".join([text, *lines]), parent=root)
    except (OSError, ValueError, csv.Error) as exc:
        messagebox.showerror(title, str(exc), parent=root)


def hv_target_text(sensor):
    if sensor not in hv_target_labels:
        hv_target_labels[sensor] = tk.StringVar(master=root, value=f"({DEFAULT_HV_RAMP_UP_TARGET} V)")
    return hv_target_labels[sensor]

def search_ch_number(search_value):
    search_value_str = str(search_value)
    ch_number = 0
    if search_value_str in name_to_number:
        ch_number = name_to_number[search_value_str]
    return ch_number

def search_HVch_number(search_value):
    return name_to_number[f"{search_value}_P_HV"], name_to_number[f"{search_value}_N_HV"]


def snmp_set(oid, var, ch_number):#var=str
    if oid == 'outputUserConfig' or oid == 'outputSwitch':
        output = subprocess.run('snmpset -v 2c -m +WIENER-CRATE-MIB -c guru' +' '+ ip + ' '+oid + '.'+ch_number+' i '+ var,shell=True, stdout = subprocess.PIPE)
    else:
        output = subprocess.run('snmpset -v 2c -m +WIENER-CRATE-MIB -c guru' +' '+ ip + ' '+oid + '.'+ch_number+' F '+ var,shell=True, stdout = subprocess.PIPE)

    print(ch_number)
    print(output)


def write_snmp_value(oid, ch_number, kind, value):
    target = f'{oid}.{ch_number}'
    try:
        result = subprocess.run(
            ['snmpset', '-v', '2c', '-m', '+WIENER-CRATE-MIB', '-c', 'guru',
             ip, target, kind, value],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f'{target}: {type(exc).__name__}') from exc
    if result.returncode:
        raise RuntimeError(f'{target}: {result.stderr.strip() or "SNMP write failed"}')


def snmp_hvset(voltage, ch_number):
    switch = '1' if float(voltage) != 0 else '0'
    for oid, kind, value in [('outputVoltage', 'F', voltage), ('outputSwitch', 'i', switch)]:
        write_snmp_value(oid, ch_number, kind, value)


sample_info = {}


def accept_sample(sample):
    global last_sample, sample_time, sample_info
    with snmp_data_lock:
        last_sample = sample["data"]
        sample_time = sample["start"]
        sample_info = sample


def snmp_walk_all_worker():
    import sts_voltage_ctl
    directory = Path(sts_voltage_ctl.address(control_window)).parent
    cache.follow(directory, ip, lambda: cache.collect(ip, object_list, number_to_name),
                 accept_sample, lambda: snmp_thread_running, update_time)


def get_value_use_all(ch_name,oid_name):#strで入れてstrで返す。
    ch_number = str(search_ch_number(ch_name))
    item_status = 0
    item_status_raw = all_snmp_walk_status.get(oid_name, {}).get(ch_number)
    if item_status_raw is None:
        return '--'

    if oid_name != 'outputSwitch' and oid_name != 'outputUserConfig':
        item_status_raw_float = float(item_status_raw)
        if 'HV' in ch_name:
            if oid_name != 'outputMeasurementCurrent':
                item_status_raw_float_2 = "{:.2f}".format(item_status_raw_float)
                item_status = str(item_status_raw_float_2)
            else:
                var_micro = "{:.2f}".format(item_status_raw_float*1000000)
                item_status = str(var_micro)
        else:
            item_status_raw_float_2 = "{:.2f}".format(item_status_raw_float)
            item_status = str(item_status_raw_float_2)
    else:
        item_status = item_status_raw

    return item_status

####################################################################################################################################################
def gui_value(row,sens_name,oid_name):
    if row == 1:
        ch_name = str(sens_name) + '_P2.5'
    elif row == 2:
        ch_name = str(sens_name) + '_P2.3'
    elif row == 3:
        ch_name = str(sens_name) + '_N2.5'
    elif row == 4:
        ch_name = str(sens_name) + '_N2.3'
    elif row == 6:
        ch_name = str(sens_name) + '_N_HV'
    elif row == 7:
        ch_name = str(sens_name) + '_P_HV'

    label_text = f"{get_value_use_all(ch_name,oid_name)}"
    return label_text

def on_off_value(row,sens_name):
    on_off = gui_value(row,sens_name,'outputSwitch')

    if on_off == '1':
        on_off_label = 'ON'
        button_bg = 'green'
    elif on_off == '0':
        on_off_label = 'OFF'
        button_bg = 'gray80'
    else :
        on_off_label = 'none'
        button_bg = 'gray80'

    return on_off_label,button_bg


def on_off_device_value(ch_name):
    on_off = get_value_use_all(ch_name,'outputSwitch')
    if on_off == '1':
        on_off_label = 'ON'
        button_bg = 'green'
    elif on_off == '0':
        on_off_label = 'OFF'
        button_bg = 'gray80'
    else :
        on_off_label = 'none'
        button_bg = 'gray80'

    return on_off_label,button_bg

def userconfig_device_value(ch_name):
    on_off = get_value_use_all(ch_name,'outputUserConfig')

    if on_off == '2':
        on_off_label = 'ON'
        button_bg = 'deep sky blue'
    elif on_off == '8':
        on_off_label = 'OFF'
        button_bg = 'gray80'
    else :
        on_off_label = 'none'
        button_bg = 'gray80'

    return on_off_label,button_bg

def userconfig_value(row,sens_name):
    on_off = gui_value(row,sens_name,'outputUserConfig')

    if on_off == '2':
        on_off_label = 'ON'
        button_bg = 'deep sky blue'
    elif on_off == '8':
        on_off_label = 'OFF'
        button_bg = 'gray80'
    else :
        on_off_label = 'none'
        #button_bg = 'f"{window_height}"f"{window_height}"gray80'
        button_bg = 'gray80'

    return on_off_label,button_bg

#POWER & SW mode ON/OFF#######################################################################################################################################################
def on_off_window(row,sens_name,oid):
    def on_click():
        ch_number=search_ch_number(ch_name)
        if oid == 'outputSwitch':
            on_judge = '1'
        else:
            on_judge = '2'
        snmp_set(oid, on_judge, ch_number)
        on_off_wd.destroy()

    def off_click():
        ch_number=search_ch_number(ch_name)
        if oid == 'outputSwitch':
            off_judge = '0'
        else:
            off_judge = '8'
        snmp_set(oid, off_judge, ch_number)
        on_off_wd.destroy()

    # 新規ウィンドウを表示
    on_off_wd = tk.Toplevel(root)
    on_off_wd.title("Fix window")
    on_off_wd.geometry("300x80")
    place_window_near_mouse(on_off_wd)

    if row == 1:
        ch_name = str(sens_name) + '_P2.5'
    elif row == 2:
        ch_name = str(sens_name) + '_P2.3'
    elif row == 3:
        ch_name = str(sens_name) + '_N2.5'
    elif row == 4:
        ch_name = str(sens_name) + '_N2.3'

    if oid == 'outputSwitch':
        text_name = '【ON/OFF : '+ch_name+' LV】'
    else:
        text_name = '【ON/OFF : '+ch_name+' SW mode】'
    la = tk.Label(on_off_wd, text=text_name,font=14)
    la.pack(fill='x')

    frame1 = tk.Frame(on_off_wd,pady=10)
    frame1.pack()

    bt_on = tk.Button(frame1, text='ON', command=on_click, bg='green')
    bt_on.pack(side="left")
    bt_off = tk.Button(frame1, text='OFF', command=off_click, bg='gray80')
    bt_off.pack(side="left")

#    on_off_wd.mainloop()

def on_off_device_wd(ch_name,oid):
    def on_click():
        ch_number=search_ch_number(ch_name)
        if oid == 'outputSwitch':
            on_judge = '1'
        else:
            on_judge = '2'
        snmp_set(oid, on_judge, ch_number)
        on_off_wd.destroy()

    def off_click():
        ch_number=search_ch_number(ch_name)
        if oid == 'outputSwitch':
            off_judge = '0'
        else:
            off_judge = '8'
        snmp_set(oid, off_judge, ch_number)
        on_off_wd.destroy()

    # 新規ウィンドウを表示
    on_off_wd = tk.Toplevel(root)
    on_off_wd.title("Fix window")
    on_off_wd.geometry("300x80")
    place_window_near_mouse(on_off_wd)

    if oid == 'outputSwitch':
        text_name = '【ON/OFF : '+ch_name+' LV】'
    else:
        text_name = '【ON/OFF : '+ch_name+' SW mode】'
    la = tk.Label(on_off_wd, text=text_name,font=14)
    la.pack(fill='x')

    frame1 = tk.Frame(on_off_wd,pady=10)
    frame1.pack()

    bt_on = tk.Button(frame1, text='ON', command=on_click, bg='green')
    bt_on.pack(side="left")
    bt_off = tk.Button(frame1, text='OFF', command=off_click, bg='gray80')
    bt_off.pack(side="left")

#    on_off_wd.mainloop()

#Low VOLTAGE#####################################################################################################################################################
def toggle_max_tv_edit():
    global max_tv_edit_enabled
    max_tv_edit_enabled = not max_tv_edit_enabled
    for label in max_tv_labels:
        label.configure(cursor="hand2" if max_tv_edit_enabled else "")
    max_tv_permission_button.configure(
        text="MaxTV変更を無効にする（現在許可中・危険）" if max_tv_edit_enabled else "MaxTV変更許可（危険）",
        bg="red" if max_tv_edit_enabled else "gray80",
        fg="white" if max_tv_edit_enabled else "black",
        activebackground="red" if max_tv_edit_enabled else "gray80",
        activeforeground="white" if max_tv_edit_enabled else "black",
    )


def max_terminal_voltage_window(ch_name):
    if not max_tv_edit_enabled:
        return

    ch_number = name_to_number.get(ch_name)
    if ch_number is None:
        messagebox.showerror("Set MaxTV", f"Unknown channel: {ch_name}", parent=root)
        return

    current_limit = get_value_use_all(ch_name, 'outputSupervisionMaxTerminalVoltage')
    if current_limit == '--':
        messagebox.showwarning("Set MaxTV", "MaxTV unavailable", parent=root)
        return
    voltage = simpledialog.askfloat(
        "Set MaxTV",
        f"{ch_name} ({ch_number})\nMax terminal voltage [V]:",
        initialvalue=float(current_limit),
        minvalue=0.0,
        parent=root,
    )
    if voltage is None or not max_tv_edit_enabled:
        return
    if not math.isfinite(voltage):
        messagebox.showerror("Set MaxTV", "Enter a finite voltage.", parent=root)
        return

    snmp_set('outputSupervisionMaxTerminalVoltage', str(voltage), ch_number)


def device_lv_fix_wd(ch_name):
    def enter_button_click():
        voltage = voltage_set.get()
        voltage_str = str(voltage)
        ch_number = search_ch_number(ch_name)
        snmp_set('outputVoltage' ,voltage_str, ch_number)
        fix_wd.destroy()

    fix_wd = tk.Toplevel(root)
    fix_wd.title("Fix window")
    fix_wd.geometry("300x110")
    place_window_near_mouse(fix_wd)

    text_name = '【Set Voltage : '+ch_name+' LV】'
    la = tk.Label(fix_wd, text=text_name,font=14)
    la.pack(fill='x')

    frame1 = tk.Frame(fix_wd,pady=10)
    frame1.pack()
    label_time = tk.Label(frame1,text="Voltage [V]:")
    label_time.pack(side="left")
    voltage_set = tk.Entry(frame1,justify="center",width=15)
    voltage_now = get_value_use_all(ch_name,'outputVoltage')
    voltage_set.insert(0, voltage_now)
    voltage_set.pack(side="left")

    bt = ttk.Button(fix_wd, text='ENTER', command=enter_button_click)
    bt.pack()

#    fix_wd.mainloop()

def lv_fix_window(row,sens_name):
    def enter_button_click():
        voltage = voltage_set.get()
        voltage_str = str(voltage)
        ch_number = search_ch_number(ch_name)
        snmp_set('outputVoltage' ,voltage_str, ch_number)
        fix_wd.destroy()

    fix_wd = tk.Toplevel(root)
    fix_wd.title("Fix window")
    fix_wd.geometry("300x110")
    place_window_near_mouse(fix_wd)

    if row == 1:
        ch_name = str(sens_name) + '_P2.5'
    elif row == 2:
        ch_name = str(sens_name) + '_P2.3'
    elif row == 3:
        ch_name = str(sens_name) + '_N2.5'
    else:
        ch_name = str(sens_name) + '_N2.3'
    sens_name_str = ch_name+' '

    text_name = '【Set Voltage : '+sens_name_str+' LV】'
    la = tk.Label(fix_wd, text=text_name,font=14)
    la.pack(fill='x')

    frame1 = tk.Frame(fix_wd,pady=10)
    frame1.pack()
    label_time = tk.Label(frame1,text="Voltage [V]:")
    label_time.pack(side="left")
    voltage_set = tk.Entry(frame1,justify="center",width=15)
    voltage_now = gui_value(row,sens_name,'outputVoltage')
    voltage_set.insert(0, voltage_now)
    voltage_set.pack(side="left")

    bt = ttk.Button(fix_wd, text='ENTER', command=enter_button_click)
    bt.pack()

#    fix_wd.mainloop()

#High VOLTAGE###################################################################################################################################################
def hv_fix_window(sens_name):
    def enter_button_click():
        if sens_name in active_ramps:
            messagebox.showwarning("HV Fix", f"{sens_name}: ramp in progress.", parent=fix_wd)
            return
        voltage = voltage_set.get()
        p_HVch_number,n_HVch_number = search_HVch_number(sens_name)
        try:
            snmp_hvset(voltage, p_HVch_number)
            snmp_hvset(voltage, n_HVch_number)
        except (ValueError, RuntimeError) as exc:
            messagebox.showerror("HV Fix", str(exc), parent=fix_wd)
            return
        hv_target_text(sens_name).set(f"({voltage.strip()} V)")
        fix_wd.destroy()

    fix_wd = tk.Toplevel(root)
    fix_wd.title("Fix window")
    fix_wd.geometry("300x160")
    place_window_near_mouse(fix_wd)


    sens_name_str = str(sens_name)
    text_name = '【Set Voltage : '+sens_name_str+' HV】'
    la = tk.Label(fix_wd, text=text_name,font=14)
    la.pack(fill='x')

    text_name = '*Note that HV automatically \nswitches ON/OFF when voltage is set!'
    la = tk.Label(fix_wd, text=text_name)
    la.pack(fill='x')

    #Voltageの設定
    frame1 = tk.Frame(fix_wd,pady=10)
    frame1.pack()
    label_time = tk.Label(frame1,text="Voltage [V]:")
    label_time.pack(side="left")
    voltage_set = tk.Entry(frame1,justify="center",width=15)
    voltage_now = gui_value(6,sens_name,'outputVoltage')#row=6はN側
    voltage_set.insert(0, voltage_now)
    voltage_set.pack(side="left")

    bt = ttk.Button(fix_wd, text='ENTER', command=enter_button_click)
    bt.pack()

#    fix_wd.mainloop()
#RAMP############################################################################################################################################
def click_close():
    pass

ramp_stop_windows = {}


def stop_task(sens_name):
    if sens_name in active_ramps and sens_name not in ramp_stop_windows:
        stop_wd = tk.Toplevel(root)
        ramp_stop_windows[sens_name] = stop_wd
        stop_wd.title("Fix window")
        stop_wd.geometry("400x150")
        place_window_near_mouse(stop_wd)
        stop_wd.configure(bg="red")
        la = tk.Label(stop_wd, text='【Interrupt button pressed】\nDo not operate until \nthe next window appears!', font=30, fg="red",bg = 'yellow')
        la.pack(anchor='center',expand=1)
        stop_wd.protocol("WM_DELETE_WINDOW", click_close)

        active_ramps[sens_name]()

def graph_currents(p, n):
    with snmp_data_lock:
        if not cache.fresh(sample_time):
            return None
        values = last_sample.get(cache.CURRENT, {})
        if p not in values or n not in values:
            return None
        return sample_time, float(values[p]) * 1e6, float(values[n]) * 1e6


def hv_current_graph(sens_name, stop_ramp=None):
    p_HVch_number, n_HVch_number = search_HVch_number(sens_name)
    graph_wd = tk.Toplevel(root)
    graph_wd.title("HV_Current_Graph")
    graph_wd.geometry("1200x560")

    p_side_currents = []
    n_side_currents = []
    stopped = threading.Event()
    samples = []
    after_id = None

    fig = Figure(figsize=(15, 5), dpi=100)
    ax = fig.add_subplot(111)
    fig.text(0.5, 0.93, f'{sens_name}_HV', ha='center', transform=fig.transFigure, fontsize=12, color='green')
    fig.subplots_adjust(right=0.85)
    ax.set_xlim(0, 30)
    ax.set_xlabel('Time relative to latest sample [s]')
    ax.set_ylabel('Current [µA]')
    ax.axhline(y=0, color='gray', linestyle='--')
    p_line, = ax.plot([], [], label='P-side Current')
    n_line, = ax.plot([], [], label='N-side Current')
    p_label = ax.text(0, 0, '', color='blue')
    n_label = ax.text(0, 0, '', color='orange')
    ax.legend(loc='upper left', bbox_to_anchor=(1, 1))
    canvas = FigureCanvasTkAgg(fig, master=graph_wd)
    widget = canvas.get_tk_widget()
    graph_wd.grid_rowconfigure(0, weight=1)
    graph_wd.grid_columnconfigure(0, weight=1)
    widget.grid(row=0, column=0, sticky="nsew")
    status_label = tk.Label(graph_wd, text="Reading current...")
    status_label.grid(row=1, column=0)

    def update_graph(last, current_p, current_n):
        samples.append(last)
        p_side_currents.append(current_p)
        n_side_currents.append(current_n)
        while samples[0] < last - 30:
            samples.pop(0)
            p_side_currents.pop(0)
            n_side_currents.pop(0)
        ax.set_xlim(last - 30, last)
        ax.xaxis.set_major_formatter(lambda x, pos: f"{x - last:.0f}")
        p_line.set_data(samples, p_side_currents)
        n_line.set_data(samples, n_side_currents)
        p_label.set_position((last, current_p))
        p_label.set_text(f'{current_p:.2f}')
        n_label.set_position((last, current_n))
        n_label.set_text(f'{current_n:.2f}')

        low = min(min(p_side_currents), min(n_side_currents))
        high = max(max(p_side_currents), max(n_side_currents))
        margin = (high - low) * 0.1 if high != low else (abs(low) or 1) * 0.05
        limits = (low - margin, high + margin)
        if ax.get_ylim() != limits:
            ax.set_ylim(*limits)
        canvas.draw_idle()

    def stop_update():
        nonlocal after_id
        stopped.set()
        if after_id is not None:
            root.after_cancel(after_id)
            after_id = None

    def close_graph():
        stop_update()
        graph_wd.destroy()

    def on_destroy(event):
        if event.widget == graph_wd:
            stop_update()

    def refresh():
        nonlocal after_id
        if stopped.is_set():
            return
        point = graph_currents(p_HVch_number, n_HVch_number)
        if point is None:
            status_label.configure(text="Current missing or stale", fg="red")
        elif not samples or point[0] != samples[-1]:
            status_label.configure(text="")
            update_graph(*point)
        after_id = root.after(250, refresh)

    graph_wd.protocol("WM_DELETE_WINDOW", close_graph)
    graph_wd.bind("<Destroy>", on_destroy, add="+")
    controls = ttk.Frame(graph_wd, name="controls")
    controls.grid(row=2, column=0, pady=4)
    if stop_ramp is None:
        stop_button = tk.Button(controls, text="Stop Plot", command=stop_update)
    else:
        stop_button = tk.Button(controls, text="Stop Ramp", command=stop_ramp)
    stop_button.pack(side="left")

    refresh()
    return graph_wd

#######################################################
RAMP_COMPLETION_DELAY_MS = 5000


# Track the actual OK buttons, not just the last ramp result per sensor.
# A previous graph may still be open when another ramp starts.
plot_buttons = {}


def register_plot_ok(sensor, outcome, parent, dismiss, **layout):
    button = ttk.Button(parent, text="OK", command=dismiss)
    button.pack(**layout)
    plot_buttons[button] = dict(module=str(sensor), result=outcome)
    button.bind("<Destroy>", lambda event: plot_buttons.pop(button, None), add="+")


def plot_command(args, apply):
    if len(args) != 3 or args[1] != "close":
        raise ValueError("Expected plot close all or plot close MODULE")
    module = args[2]
    if module != "all" and module not in marked_sensors:
        raise ValueError(f"Unknown module in window {control_window}: {module}")
    targets = [(button, info) for button, info in plot_buttons.items()
               if module == "all" or info["module"] == module]
    response = dict(window=control_window, targets=[info for _, info in targets],
                    active_ramps=[m for m in active_ramps if module in ("all", m)])
    if not apply:
        return dict(state="preview", **response)
    for button, _ in targets:
        button.invoke()
    closed = sum(button not in plot_buttons for button, _ in targets)
    if closed != len(targets):
        return dict(error="Some plot dialogs remain open", closed=closed, **response)
    return dict(state="closed" if closed else "nothing_to_close", closed=closed, **response)


def show_ramp_completion(sensor, graph_window, message):
    if graph_window is None or not graph_window.winfo_exists():
        return
    controls = graph_window.nametowidget("controls")
    ttk.Label(controls, text=message).pack(side="left", padx=6)
    register_plot_ok(sensor, "completed", controls, graph_window.destroy, side="left")


def show_ramp_result(sensor, message, close_graph):
    stop_window = ramp_stop_windows.pop(sensor, None)
    dialog = tk.Toplevel(root)
    dialog.title(f"{sensor} HV")
    dialog.geometry("300x100")
    dialog.configure(bg="deep sky blue")

    def dismiss():
        close_graph()
        if stop_window is not None and stop_window.winfo_exists():
            stop_window.destroy()
        dialog.destroy()

    tk.Label(dialog, text=message, font=20, bg="deep sky blue").pack(anchor="center", expand=True)
    register_plot_ok(sensor, "interrupted", dialog, dismiss)
    dialog.protocol("WM_DELETE_WINDOW", dismiss)


def write_ramp_step(channels, voltage, results):
    try:
        for side, channel in zip(("P", "N"), channels):
            snmp_hvset(voltage, channel)
    except Exception as exc:
        results.put(f"{side} ({channel}), {voltage} V: {exc}")
    else:
        results.put(None)


def start_ramp(sensor, direction, time_int, voltage_int, vol_from, vol_to):
    if sensor in active_ramps:
        messagebox.showwarning(direction, f"{sensor}: ramp already in progress.", parent=root)
        return False
    try:
        interval, step, voltage, target = map(float, (time_int, voltage_int, vol_from, vol_to))
        if not all(map(math.isfinite, (interval, step, voltage, target))) or interval < 0 or step <= 0:
            raise ValueError("Enter a positive voltage step and a non-negative time interval.")
        channels = search_HVch_number(sensor)
    except (ValueError, KeyError) as exc:
        messagebox.showerror(direction, str(exc), parent=root)
        return False

    increasing = direction == "RampUp"
    results = queue.Queue(maxsize=1)
    interrupted = False
    next_step_id = None

    def close_graph():
        if graph.winfo_exists():
            graph.destroy()

    def finish_interruption():
        del active_ramps[sensor]
        ramp_results[sensor] = "interrupted"
        show_ramp_result(sensor, f"{direction} successfully interrupted", close_graph)

    def interrupt():
        nonlocal interrupted
        interrupted = True
        if next_step_id is not None:
            root.after_cancel(next_step_id)
            finish_interruption()
        # During a write, finish the current P/N step before releasing the sensor.

    def poll_step(started):
        nonlocal next_step_id
        try:
            error = results.get_nowait()
        except queue.Empty:
            root.after(50, poll_step, started)
            return
        if error is not None:
            del active_ramps[sensor]
            ramp_results[sensor] = error
            stop_window = ramp_stop_windows.pop(sensor, None)
            if stop_window is not None:
                stop_window.destroy()
            messagebox.showerror(f"{sensor} {direction}", error, parent=root)
        elif interrupted:
            finish_interruption()
        elif voltage == target:
            del active_ramps[sensor]
            ramp_results[sensor] = "writes complete"
            root.after(RAMP_COMPLETION_DELAY_MS, lambda: show_ramp_completion(sensor, graph, f"{direction} is complete!"))
        else:
            delay = max(0, interval - (time.monotonic() - started))
            next_step_id = root.after(math.ceil(delay * 1000), begin_step)

    def begin_step():
        nonlocal voltage, next_step_id
        next_step_id = None
        voltage = min(voltage + step, target) if increasing else max(voltage - step, target)
        started = time.monotonic()
        worker = threading.Thread(target=write_ramp_step, args=(channels, str(voltage), results), daemon=False)
        try:
            worker.start()
        except RuntimeError as exc:
            results.put(str(exc))
        root.after(50, poll_step, started)

    def stop_from_plot():
        # A completed plot may still be open when this sensor starts a new ramp.
        if active_ramps.get(sensor) is interrupt:
            stop_task(sensor)

    graph = hv_current_graph(sensor, stop_ramp=stop_from_plot)
    hv_target_text(sensor).set(f"({str(vol_to).strip()} V)")
    ramp_results.pop(sensor, None)
    active_ramps[sensor] = interrupt
    begin_step()
    return True


def stop_marked_ramps():
    for sensor, marked in marked_sensors.items():
        if marked.get() and sensor in active_ramps:
            stop_task(sensor)


def confirm_marked_operation(title, warning):
    dialog = tk.Toplevel(root)
    dialog.title(title)
    dialog.transient(root)
    tk.Label(dialog, text=warning, fg="red", wraplength=460).pack(padx=20, pady=12)
    buttons = ttk.Frame(dialog)
    buttons.pack(pady=(0, 12))
    confirmed = False

    def confirm():
        nonlocal confirmed
        confirmed = True
        dialog.destroy()

    ttk.Button(buttons, text="Yes", command=confirm).pack(side="left", padx=5)
    no = ttk.Button(buttons, text="No", command=dialog.destroy)
    no.pack(side="left", padx=5)
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    dialog.grab_set()
    no.focus_set()
    root.wait_window(dialog)
    return confirmed


def switch_marked_lv(enabled, confirmed_targets=None):
    global lv_busy, lv_result
    selected = confirmed_targets if confirmed_targets is not None else [
        key for key, mark in marked_lv_sides.items() if mark.get()]
    if not selected:
        messagebox.showinfo("LV", "Mark at least one P or N side first.", parent=root)
        return

    targets = []
    for sensor, side in selected:
        first_row = 1 if side == "P" else 3
        for row, rail in ((first_row, "1.8V"), (first_row + 1, "1.2V")):
            channel = name_to_number.get(sensor_row_to_ch_name(row, sensor))
            if channel is None:
                messagebox.showerror("LV", f"Missing channel: {sensor} {side} {rail}", parent=root)
                return
            targets.append((f"{sensor} {side} {rail}", channel))

    action = "ON" if enabled else "OFF"
    sides = ", ".join(f"{sensor} {side}" for sensor, side in selected)
    warning = (f"Switch both 1.8V and 1.2V {action} for the following sides?\n"
               f"{sides}\nAre you sure you want to proceed?")
    if confirmed_targets is None and not confirm_marked_operation(f"Confirm marked LV {action}", warning):
        return
    if lv_busy:
        raise RuntimeError("LV busy")
    lv_busy = True
    lv_result = None

    results = queue.Queue(maxsize=1)

    def write_switches():
        for index, (label, channel) in enumerate(targets):
            try:
                write_snmp_value("outputSwitch", channel, "i", "1" if enabled else "0")
            except Exception as exc:
                results.put(f"{label}: {exc}\n{index}/{len(targets)} writes succeeded. Remaining writes stopped.")
                return
        results.put(None)

    def poll():
        global lv_busy, lv_result
        try:
            error = results.get_nowait()
        except queue.Empty:
            root.after(50, poll)
            return
        lv_busy = False
        lv_result = error or "writes complete"
        for button in marked_lv_buttons:
            button.state(["!disabled"])
        if error:
            messagebox.showerror(f"LV {action}", error, parent=root)

    for button in marked_lv_buttons:
        button.state(["disabled"])
    try:
        threading.Thread(target=write_switches, daemon=False).start()
    except RuntimeError as exc:
        results.put(str(exc))
    root.after(50, poll)


def ramp_marked_sensors(direction):
    sensors = [sensor for sensor, mark in marked_sensors.items() if mark.get()]
    if not sensors:
        messagebox.showinfo(direction, "Mark at least one sensor first.", parent=root)
        return

    up = direction == "RampUp"
    target = float(DEFAULT_HV_RAMP_UP_TARGET) if up else 0.0
    interval, step = (15, 5) if up else (10, 10)
    action = "up" if up else "down"
    warning = (f"Ramp {action} all marked HV to {target:g} V?\n"
               f"Sensors: {', '.join(map(str, sensors))}\n"
               f"{step} V per step, every {interval} s.\nAre you sure you want to proceed?")
    if not confirm_marked_operation("Confirm marked HV", warning):
        return

    # Check all selected channels before launching the first ramp.
    starts = {}
    with snmp_data_lock:
        setpoints = last_sample.get("outputVoltage", {}) if cache.fresh(sample_time) else {}
    for sensor in sensors:
        if sensor in active_ramps:
            messagebox.showwarning(direction, f"{sensor}: ramp already in progress.", parent=root)
            return
        try:
            p, n = search_HVch_number(sensor)
            vp, vn = float(setpoints[p]), float(setpoints[n])
        except (KeyError, ValueError, TypeError):
            messagebox.showwarning(direction, f"{sensor}: HV setpoint unavailable.", parent=root)
            return
        if not math.isfinite(vp) or not math.isfinite(vn) or vp != vn:
            messagebox.showwarning(direction, f"{sensor}: check P/N setpoints before starting.", parent=root)
            return
        if (up and vp > target) or (not up and vp < target):
            messagebox.showwarning(direction, f"{sensor}: {vp:g} V is outside the requested ramp direction.", parent=root)
            return
        if vp != target:
            starts[sensor] = vp

    if not starts:
        messagebox.showinfo(direction, "All marked HV setpoints are already at the target.", parent=root)
        return
    for sensor, start in starts.items():
        if not start_ramp(sensor, direction, interval, step, start, target):
            break


def rampup_window(sens_name):
    def enter_button_click():
        if start_ramp(sens_name, "RampUp", time_interval.get(), voltage_interval.get(),
                      voltage_from.get(), voltage_to.get()):
            ramp_wd.destroy()

    ramp_wd = tk.Toplevel(root)
    ramp_wd.title("RampUp window")
    ramp_wd.geometry("300x210")

    sens_name_str = str(sens_name)
    text_name = '【Ramp UP : '+sens_name_str+'】'
    la = tk.Label(ramp_wd, text=text_name,font=14)
    la.pack(fill='x')

    #TimeIntervalの設定
    frame1 = tk.Frame(ramp_wd,pady=10)
    frame1.pack()
    label_time = tk.Label(frame1,text="Time Interval [s]:")
    label_time.pack(side="left")
    time_interval = tk.Entry(frame1,justify="center",width=15)
    time_interval.insert(0, '15')
    time_interval.pack(side="left")

    #VoltageIntervalの設定
    frame2 = tk.Frame(ramp_wd,pady=10)
    frame2.pack()
    label_voltage = tk.Label(frame2, text="Voltage Interval [V]:")
    label_voltage.pack(side="left")
    voltage_interval = tk.Entry(frame2,justify="center",width=15)
    voltage_interval.insert(0, '5')
    voltage_interval.pack(side="left")

    #VoltageFromToの設定
    frame3 = tk.Frame(ramp_wd,pady=10)
    frame3.pack()
    label_v = tk.Label(frame3, text="Voltage Range[V]:")
    label_v.pack(side="left")

    voltage_from = tk.Entry(frame3,justify="center", width=8)
    voltage_now = gui_value(6,sens_name,'outputVoltage')#row=6はN側
    voltage_from.insert(0, voltage_now)
    voltage_from.pack(side="left")

    label_from = tk.Label(frame3, text="→")
    label_from.pack(side="left")

    voltage_to = tk.Entry(frame3,justify="center",width=8)
    voltage_to.insert(0, DEFAULT_HV_RAMP_UP_TARGET)
    voltage_to.pack(side="left")


    bt = ttk.Button(ramp_wd, text='ENTER', command=enter_button_click)
    bt.pack()

#    ramp_wd.mainloop()

#---DOWN---------------------------------------------------------------------
def rampdown_window(sens_name):
    def enter_button_click():
        if start_ramp(sens_name, "RampDown", time_interval.get(), voltage_interval.get(),
                      voltage_from.get(), voltage_to.get()):
            ramp_wd.destroy()

    ramp_wd = tk.Toplevel(root)
    ramp_wd.title("RampDown window")
    ramp_wd.geometry("300x210")

    sens_name_str = str(sens_name)
    text_name = '【Ramp DOWN : '+sens_name_str+'】'
    la = tk.Label(ramp_wd, text=text_name,font=14)
    la.pack(fill='x')

    #TimeIntervalの設定
    frame1 = tk.Frame(ramp_wd,pady=10)
    frame1.pack()
    label_time = tk.Label(frame1,text="Time Interval [s]:")
    label_time.pack(side="left")
    time_interval = tk.Entry(frame1,justify="center",width=15)
    time_interval.insert(0, '10')
    time_interval.pack(side="left")

    #VoltageIntervalの設定
    frame2 = tk.Frame(ramp_wd,pady=10)
    frame2.pack()
    label_voltage = tk.Label(frame2, text="Voltage Interval [V]:")
    label_voltage.pack(side="left")
    voltage_interval = tk.Entry(frame2,justify="center",width=15)
    voltage_interval.insert(0, '10')
    voltage_interval.pack(side="left")

    #VoltageFromToの設定
    frame3 = tk.Frame(ramp_wd,pady=10)
    frame3.pack()
    label_v = tk.Label(frame3, text="Voltage Range[V]:")
    label_v.pack(side="left")

    voltage_from = tk.Entry(frame3,justify="center", width=8)
    voltage_now = gui_value(6,sens_name,'outputVoltage')#row=6はN側
    voltage_from.insert(0,voltage_now)
    voltage_from.pack(side="left")

    label_from = tk.Label(frame3, text="→")
    label_from.pack(side="left")

    voltage_to = tk.Entry(frame3,justify="center",width=8)
    voltage_to.insert(0, '0')
    voltage_to.pack(side="left")

    bt = ttk.Button(ramp_wd, text='ENTER', command=enter_button_click)
    bt.pack()

#    ramp_wd.mainloop()

#UPDATE#########################################################################################################################################
def sensor_display(row, sens_name, oid):
    current_text = gui_value(row,sens_name,oid)
    try:
        float_current_text = float(current_text)
    except ValueError:
        return "--", "orange"
    if row == 6 or row ==7:
        if abs(float_current_text) !=0 and oid == 'outputMeasurementSenseVoltage':
            if sens_name in active_ramps:
                bg_onoff = 'yellow'
            elif abs(float_current_text) > 1.5:
                bg_onoff = 'green'
            else:
                bg_onoff = 'gray90'
        else:
            bg_onoff = 'gray90'
    elif oid == 'outputMeasurementTerminalVoltage':
        limit = gui_value(row, sens_name, cache.LIMIT)
        if limit == "--":
            return current_text, "orange"
        if float_current_text > float(limit)-0.1 and abs(float_current_text) > 0.1:
            bg_onoff = 'yellow'
        else:
            bg_onoff = 'gray90'
    else:
        bg_onoff = 'gray90'

    return current_text, bg_onoff


def update_text(label,row,sens_name,oid):
    current_text, bg_onoff = sensor_display(row, sens_name, oid)
    old_text = getattr(label, "_last_text", None)
    old_bg = getattr(label, "_last_bg", None)

    if old_text != current_text or old_bg != bg_onoff:
        label.config(text=current_text, bg=bg_onoff)
        label._last_text = current_text
        label._last_bg = bg_onoff
#    root.after(update_time*1000, lambda: update_text(label,row,sens_name,oid))

def update_device_text(label,ch_name,oid):
    current_text = get_value_use_all(ch_name,oid)
    old_text = getattr(label, "_last_text", None)
    if old_text != current_text:
        label.config(text=current_text)
        label._last_text = current_text
#    root.after(update_time*1000, lambda: update_device_text(label,ch_name,oid))

def update_on_off_button(button,row,sens_name):
    current_txt, current_bg = on_off_value(row,sens_name)
    old_text = getattr(button, "_last_text", None)
    old_bg = getattr(button, "_last_bg", None)

    if old_text != current_txt or old_bg != current_bg:
        button.config(text=current_txt ,bg=current_bg)
        button._last_text = current_txt
        button._last_bg = current_bg
#    root.after(update_time*1000, lambda: update_on_off_button(button,row,sens_name))

def update_on_off_device_button(button,ch_name):
    current_txt, current_bg = on_off_device_value(ch_name)
    button.config(text=current_txt ,bg=current_bg)
#    root.after(update_time*1000, lambda: update_on_off_device_button(button,ch_name))

def update_userconfig_button(button,row,sens_name):
    current_txt, current_bg = userconfig_value(row,sens_name)
    button.config(text=current_txt ,bg=current_bg)
#    root.after(update_time*1000, lambda: update_userconfig_button(button,row,sens_name))

def update_userconfig_device_button(button,ch_name):
    current_txt, current_bg = userconfig_device_value(ch_name)
    button.config(text=current_txt ,bg=current_bg)
#    root.after(update_time*1000, lambda: update_userconfig_device_button(button,ch_name))

def update_all_widgets():
    for item in text_update_items:
        kind = item[0]

        if kind == 'sensor':
            _, label, row, sens_name, oid = item
            update_text(label, row, sens_name, oid)

        elif kind == 'device':
            _, label, ch_name, oid = item
            update_device_text(label, ch_name, oid)

    for item in button_update_items:
        kind = item[0]

        if kind == 'onoff_sensor':
            _, button, row, sens_name = item
            update_on_off_button(button, row, sens_name)

        elif kind == 'onoff_device':
            _, button, ch_name = item
            update_on_off_device_button(button, ch_name)

        elif kind == 'userconfig_sensor':
            _, button, row, sens_name = item
            update_userconfig_button(button, row, sens_name)

        elif kind == 'userconfig_device':
            _, button, ch_name = item
            update_userconfig_device_button(button, ch_name)

    root.after(update_time*1000, update_all_widgets)

def process_changed_widgets():
    global display_sample, all_snmp_walk_status
    with snmp_data_lock:
        valid = cache.fresh(sample_time)
        stamp = (sample_time, valid)
        data = last_sample if valid else {}
        info = sample_info
    local_changed = set()
    if stamp != display_sample:
        display_sample = stamp
        for oid in object_list:
            old, new = all_snmp_walk_status.get(oid, {}), data.get(oid, {})
            for ch in old.keys() | new.keys():
                if old.get(ch) != new.get(ch):
                    local_changed.add((oid, ch))
                    if oid == cache.LIMIT:
                        local_changed.add(("outputMeasurementTerminalVoltage", ch))
        all_snmp_walk_status = data
        issues = list(dict.fromkeys([*info.get("errors", {}), *info.get("missing", {})]))
        if not valid:
            sample_label.config(text="SNMP: stale" if info else "SNMP: waiting", fg="red")
        else:
            clock = time.strftime("%H:%M:%S", time.localtime(info["timestamp"]))
            sample_label.config(text="SNMP " + clock + ("  incomplete" if issues else ""),
                                fg="red" if issues else "darkgreen")

    for oid, ch_number in local_changed:
        # text widgets
        for item in text_widget_map.get((oid, ch_number), []):
            kind = item[0]

            if kind == 'sensor':
                _, label, row, sens_name = item
                update_text(label, row, sens_name, oid)

            elif kind == 'measurement':
                _, canvas, row, col = item
                canvas.refresh(row, col)

            elif kind == 'device':
                _, label, ch_name = item
                update_device_text(label, ch_name, oid)

        # buttons
        if oid == 'outputSwitch':
            for item in button_widget_map.get(('outputSwitch', ch_number), []):
                kind = item[0]

                if kind == 'onoff_sensor':
                    _, button, row, sens_name = item
                    update_on_off_button(button, row, sens_name)

                elif kind == 'onoff_device':
                    _, button, ch_name = item
                    update_on_off_device_button(button, ch_name)

        elif oid == 'outputUserConfig':
            for item in button_widget_map.get(('outputUserConfig', ch_number), []):
                kind = item[0]

                if kind == 'userconfig_sensor':
                    _, button, row, sens_name = item
                    update_userconfig_button(button, row, sens_name)

                elif kind == 'userconfig_device':
                    _, button, ch_name = item
                    update_userconfig_device_button(button, ch_name)

    root.after(100, process_changed_widgets)


def update_time_fun():
    current_datetime = datetime.now()
    current_day = time.strftime("%Y/%m/%d")
    current_time = time.strftime("%H:%M:%S")
    day_of_week = current_datetime.strftime("[%a]")
    time_label.config(text=f"{day_of_week}  {current_day} {current_time}")
    root.after(1000, update_time_fun)

#CREAT FRAME##################################################################################################################################################
class SensorMeasurements(tk.Canvas):
    oids = (
        "outputMeasurementTerminalVoltage",
        "outputMeasurementSenseVoltage",
        "outputMeasurementCurrent",
    )

    def __init__(self, frame, rows, sens_name):
        self.table_font = font.nametofont("TkDefaultFont")
        headers = ("TVmeas [V]", "Vmeas [V]", "Imeas [A]")
        hv_headers = (*headers[:2], "Imeas [uA]")
        self.widths = [self.table_font.measure(title) + 6 for title in hv_headers]
        super().__init__(frame, width=sum(self.widths), height=1,
                         highlightthickness=0, borderwidth=0, takefocus=0)
        self.sens_name = sens_name
        self.cells = {}
        self.displayed = {}
        self.grid(row=0, column=6, rowspan=rows, columnspan=3, sticky="nsew")
        for row in range(rows):
            frame.grid_rowconfigure(row, minsize=self.table_font.metrics("linespace") + 4)
            header = row in (0, 5)
            for col, oid in enumerate(self.oids):
                title = (hv_headers if row == 5 else headers)[col] if header else ""
                box = self.create_rectangle(0, 0, 0, 0, outline="black",
                                            fill="gray70" if header else "gray90")
                text = self.create_text(0, 0, text=title, font=self.table_font)
                self.cells[row, col] = box, text
                if not header:
                    channel = sensor_row_to_ch_name(row, sens_name)
                    add_text_widget_binding(oid, channel, ("measurement", self, row, col))
                    self.refresh(row, col)
        self.bind("<Configure>", self.layout)

    def layout(self, event):
        # Match the actual grid rows, including rows enlarged by the control buttons.
        for (row, col), (box, text) in self.cells.items():
            _, top, _, height = self.master.grid_bbox(6, row)
            left = sum(self.widths[:col])
            right = left + self.widths[col]
            self.coords(box, left, top, right - 1, top + height - 1)
            self.coords(text, (left + right) / 2, top + height / 2)

    def refresh(self, row, col):
        value, color = sensor_display(row, self.sens_name, self.oids[col])
        old_value, old_color = self.displayed.get((row, col), (None, None))
        box, text = self.cells[row, col]
        if value != old_value:
            self.itemconfigure(text, text=value)
            width = self.table_font.measure(value) + 6
            if width > self.widths[col]:
                self.widths[col] = width
                self.configure(width=sum(self.widths))
        if color != old_color:
            self.itemconfigure(box, fill=color)
        self.displayed[row, col] = value, color


def create_frame(root, rows, columns, sens_name):
    frame = tk.Frame(root)
    labels = []
    buttons = []

    SensorMeasurements(frame, rows, sens_name)
    for row in range(rows):
        row_labels = []
        row_buttons = []

        for col in range(min(columns, 6)):
            # Each spanning cell needs only one widget at its grid position.
            if col == 0 and row > 1:
                continue
            if row == 7 and col in (3, 4):
                continue
            if row == 6 and col == 1:
                # The shared HV setpoint displays the P-side value (row 7).
                continue

            #Sensor name
            if row >= 1 and col == 0:

                label_text = f"{sens_name}"
                lv_channel = name_to_number.get(f"{sens_name}_P2.5", "")
                if lv_channel.startswith("u") and lv_channel[1:].isdigit():
                    crate_number = int(lv_channel[1:]) // 100
                    label_text += f"\n(c{crate_number})"
                cell = tk.Frame(frame, borderwidth=1, relief="solid", bg="gray70")
                cell.grid(row=row, column=col, rowspan=rows-1, sticky="nsew")
                group = tk.Frame(cell, bg="gray70")
                group.pack(expand=True)
                mark = tk.BooleanVar(master=cell, value=(sens_name, "HV") in default_marks)
                marked_sensors[sens_name] = mark
                tk.Checkbutton(group, variable=mark, bg="gray70").pack()
                label = tk.Label(group, text=label_text, bg="gray70")
                label.pack()
                row_labels.append(label)

            #LV name
            elif row > 0 and row < 5 and col == 1:
                bg_color = 'gray70'

                if row == 1:
                    label_text = 'P 1.8V'
                elif row == 2:
                    label_text = 'P 1.2V'
                elif row == 3:
                    label_text = 'N 1.8V'
                elif row == 4:
                    label_text = 'N 1.2V'

                if row in (1, 3):
                    side = "P" if row == 1 else "N"
                    mark = tk.BooleanVar(master=frame, value=(sens_name, side) in default_marks)
                    marked_lv_sides[sens_name, side] = mark
                    cell = tk.Frame(frame, bg=bg_color, borderwidth=1, relief="solid")
                    cell.grid(row=row, column=col, sticky="nsew")
                    # Equal side columns keep the voltage text on the same centerline as the 1.2V row.
                    for side_col in (0, 2):
                        cell.grid_columnconfigure(side_col, weight=1, uniform="side")
                    cell.grid_rowconfigure(0, weight=1)
                    check = tk.Checkbutton(cell, variable=mark, bg=bg_color, padx=0)
                    check.grid(row=0, column=0, sticky="e")
                    label = tk.Label(cell, text=label_text, bg=bg_color)
                    label.grid(row=0, column=1)
                    for widget in (cell, label):
                        widget.bind("<Button-1>", lambda event, button=check: button.invoke())
                else:
                    label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg=bg_color)
                    label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

            #HV outputVoltage
            elif row > 5 and col == 1:
                merged_frame = tk.Frame(frame, borderwidth=1, relief="solid")
                merged_frame.grid(row=6, column=1, rowspan=2, sticky="nsew")
                merged_frame.grid_columnconfigure(0, weight=1)
                merged_frame.grid_columnconfigure(1, weight=1)
                merged_frame.grid_rowconfigure(0, weight=1)

                label_text = '0'
                label = tk.Label(merged_frame, text=label_text, bg= 'gray90')

                button_text = 'Fix'
                button = ttk.Button(merged_frame, text=button_text, command=lambda: hv_fix_window(sens_name))

                label.grid(row=0, column=0, sticky="nsew")
                row_labels.append(label)
                ### text_update_items.append(('sensor', label, row, sens_name, 'outputVoltage'))
                ch_name = sensor_row_to_ch_name(row, sens_name)
                add_text_widget_binding('outputVoltage', ch_name, ('sensor',label, row, sens_name))
                update_text(label,row,sens_name,'outputVoltage')

                target_label = tk.Label(merged_frame, textvariable=hv_target_text(sens_name), bg='gray90')
                target_label.grid(row=1, column=0, sticky="nsew")
                button.grid(row=0, column=1, rowspan=2, sticky="nsew")
                row_buttons.append(button)

            #LV Power & UserConfig
            elif row > 0 and row < 5 and(col==2 or col==5):
                if col == 2 :
                    subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                    subframe.grid(row=row, column=col, sticky="nsew")
                    subframe.grid_columnconfigure(0, weight=1)
                    subframe.grid_rowconfigure(0, weight=1)

                    button_text_onoff,button_bg_onoff = on_off_value(row,sens_name)
                    if row == 1:
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda: on_off_window(1,sens_name,'outputSwitch'), bg=button_bg_onoff )
                    elif row == 2:
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda: on_off_window(2,sens_name,'outputSwitch'), bg=button_bg_onoff )
                    elif row == 3:
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda: on_off_window(3,sens_name,'outputSwitch'), bg=button_bg_onoff )
                    elif row == 4:
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda: on_off_window(4,sens_name,'outputSwitch'), bg=button_bg_onoff)

                    button.grid(row=0, column=0, sticky=tk.EW)
                    row_buttons.append(button)

                    if row == 1:
                        ch_name = str(sens_name) + '_P2.5'
                    elif row == 2:
                        ch_name = str(sens_name) + '_P2.3'
                    elif row == 3:
                        ch_name = str(sens_name) + '_N2.5'
                    elif row == 4:
                        ch_name = str(sens_name) + '_N2.3'
                    else:
                        ch_name = None
                    if ch_name is not None:
                        #button_update_items.append(('onoff_sensor', button, row, sens_name))
                        add_button_widget_binding('outputSwitch', ch_name,
                                                  ('onoff_sensor', button, row, sens_name))

                    update_on_off_button(button,row,sens_name)

                if col == 5:
                    subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                    subframe.grid(row=row, column=col, sticky="nsew")
                    subframe.grid_columnconfigure(0, weight=1)
                    #subframe.grid_columnconfigure(1, weight=1)
                    subframe.grid_rowconfigure(0, weight=1)

                    button_text_sw,button_bg_sw = userconfig_value(row,sens_name)
                    if row == 1:
                        button = tk.Button(subframe, text=button_text_sw, command=lambda: on_off_window(1,sens_name,'outputUserConfig'), bg=button_bg_sw)
                    elif row == 2:
                        button = tk.Button(subframe, text=button_text_sw, command=lambda: on_off_window(2,sens_name,'outputUserConfig'), bg=button_bg_sw)
                    elif row == 3:
                        button = tk.Button(subframe, text=button_text_sw, command=lambda: on_off_window(3,sens_name,'outputUserConfig'), bg=button_bg_sw)
                    else:
                        button = tk.Button(subframe, text=button_text_sw, command=lambda: on_off_window(4,sens_name,'outputUserConfig'), bg=button_bg_sw)

                    button.grid(row=0, column=0, sticky=tk.EW)
                    row_buttons.append(button)
                    ### button_update_items.append(('userconfig_sensor', button, row, sens_name))
                    
                    ch_name = sensor_row_to_ch_name(row, sens_name)
                    if ch_name is not None:
                        add_button_widget_binding('outputUserConfig', ch_name,
                                                  ('userconfig_sensor', button, row, sens_name))
                    update_userconfig_button(button,row,sens_name)


            #HV RampUp
            elif row == 6 and col == 2:
                subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                subframe.grid(row=row, column=col, sticky="nsew")
                subframe.grid_columnconfigure(0, weight=1)
                subframe.grid_rowconfigure(0, weight=1)

                button_text_up = 'Up'
                button_up = ttk.Button(subframe, text=button_text_up, command=lambda: rampup_window(sens_name))
                button_up.grid(row=0, column=0, sticky="nsew")
                row_buttons.append(button_up)

            #HV RampDown
            elif row == 7 and col == 2:
                subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                subframe.grid(row=row, column=col, sticky="nsew")
                subframe.grid_columnconfigure(0, weight=1)
                subframe.grid_rowconfigure(0, weight=1)

                button_text_down = 'Down'
                button_down = ttk.Button(subframe, text=button_text_down, command=lambda: rampdown_window(sens_name))
                button_down.grid(row=0, column=0, sticky="nsew")
                row_buttons.append(button_down)

            #LV outputVoltage
            elif row > 0 and row < 5 and col == 3:
                subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                subframe.grid(row=row, column=col, sticky="nsew")
                subframe.grid_columnconfigure(0, weight=1)
                subframe.grid_columnconfigure(1, weight=1)
                subframe.grid_rowconfigure(0, weight=1)

                label_text = gui_value(row,sens_name,'outputVoltage')
                label = tk.Label(subframe, text=label_text, bg= 'gray90')
                label.grid(row=0, column=0, sticky="nsew")
                row_labels.append(label)
                ### text_update_items.append(('sensor', label, row, sens_name, 'outputVoltage'))
                add_text_widget_binding('outputVoltage', ch_name, ('sensor', label, row, sens_name))
                update_text(label,row, sens_name, 'outputVoltage')

                button_text = "Fix"
                if row == 1:
                    button = ttk.Button(subframe, text=button_text, command=lambda: lv_fix_window(1,sens_name))
                elif row == 2:
                    button = ttk.Button(subframe, text=button_text, command=lambda: lv_fix_window(2,sens_name))
                elif row == 3:
                    button = ttk.Button(subframe, text=button_text, command=lambda: lv_fix_window(3,sens_name))
                elif row == 4:
                    button = ttk.Button(subframe, text=button_text, command=lambda: lv_fix_window(4,sens_name))
                button.grid(row=0, column=1, sticky="nsew")

            # HV Ramp Stop
            elif row > 5 and col == 3:
                merged_frame = tk.Frame(frame, borderwidth=1, relief="solid")
                merged_frame.grid(row=6, column=3, rowspan= 2, sticky="nsew")
                merged_frame.grid_columnconfigure(0, weight=1)
                merged_frame.grid_rowconfigure(0, weight=1)

                button_text = 'Stop\n(Interruption)'
                #button = ttk.Button(merged_frame, text=button_text, command=stop_task)
                button = ttk.Button(merged_frame, text=button_text, command=lambda: stop_task(sens_name))
                button.grid(row=0, column=0, sticky="nsew")
                row_buttons.append(button)

            #HV NorP
            elif row > 5 and col == 5:

                if row == 6:
                    label_text = "N(+)"
                else:
                    label_text = "P(-)"
                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray70')
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

            #LV MaxTV
            elif row != 0 and row != 5 and row != 6 and row != 7 and col == 4:
                label_text = '0'
                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray90')
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)
                ### text_update_items.append(('sensor', label, row, sens_name, 'outputSupervisionMaxTerminalVoltage'))
                ch_name = sensor_row_to_ch_name(row, sens_name)
                max_tv_labels.append(label)
                label.bind("<Button-1>", lambda event, channel=ch_name: max_terminal_voltage_window(channel))
                add_text_widget_binding('outputSupervisionMaxTerminalVoltage', ch_name, ('sensor', label, row, sens_name))
                update_text(label,row,sens_name,'outputSupervisionMaxTerminalVoltage')

            #HV current detail botton
            elif row > 5 and col == 4:
                merged_frame = tk.Frame(frame, borderwidth=1, relief="solid")
                merged_frame.grid(row=6, column=4, rowspan= 2, sticky="nsew")
                merged_frame.grid_columnconfigure(0, weight=1)
                merged_frame.grid_rowconfigure(0, weight=1)

                button_text = 'Current\nDetail'
                button = ttk.Button(merged_frame, text=button_text, command=lambda: hv_current_graph(sens_name))
                button.grid(row=0, column=0, sticky="nsew")
                row_buttons.append(button)

            else:
                # Other frames

                if row == 0:
                    bg_color = 'gray70'
                    if col == 0:
                        label_text = "Sensor"
                    elif col == 1:
                        label_text = "Name"
                    elif col == 2:
                        label_text = "Power"
                    elif col == 3:
                        label_text = "LV [V]"
                    elif col == 4:
                        label_text = "MaxTV [V]"
                    elif col == 5:
                        label_text = "SW mode"
                elif row == 5:
                    bg_color = 'gray70'
                    if col == 1:
                        label_text = "HV [V]"
                    elif col == 2:
                        label_text = "Ramp"
                    elif col == 3:
                        label_text = "RampStop"
                    elif col == 4:
                        label_text = "I mon"
                    elif col == 5:
                        label_text = "N/P"
                else:
                    bg_color = 'gray90'
                    label_text = '0'

                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg=bg_color)
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

        labels.append(row_labels)
        buttons.append(row_buttons)
    return frame, labels, buttons

def sensor_row_to_ch_name(row, sens_name):
    if row == 1:
        return str(sens_name) + '_P2.5'
    elif row == 2:
        return str(sens_name) + '_P2.3'
    elif row == 3:
        return str(sens_name) + '_N2.5'
    elif row == 4:
        return str(sens_name) + '_N2.3'
    elif row == 6:
        return str(sens_name) + '_N_HV'
    elif row == 7:
        return str(sens_name) + '_P_HV'
    return None
                                            
def create_frame_device(root,device,device_rows,columns):
    frame = tk.Frame(root)
    labels = []
    buttons = []

    gbt_row_sens = {}
    rp_row_sens = {}

    gbt_nm = 1
    rp_nm = 1

    gbt_row_ch_name = {}
    rp_row_ch_name = {}

    test = []

    for gbt_sen in gbt_sensors:
        gbt_row_sens[gbt_nm] = gbt_sen
        ch_name = 'GBT_' + gbt_sen
        gbt_row_ch_name[gbt_nm] = ch_name
        gbt_nm += 1

    for rp_sen in rp_sensors:
        rp_row_sens[rp_nm] = rp_sen
        ch_name = 'RP_' + rp_sen
        rp_row_ch_name[rp_nm] = ch_name
        rp_nm += 1

    for row in range(device_rows):
        row_labels = []
        row_buttons = []

        for col in range(columns):

            #Device initial
            if row == 0 and col != 0:

                bg_color = 'gray70'
                if col == 1:
                    label_text = "Sensor"
                elif col == 2:
                    label_text = "Power"
                elif col == 3:
                    label_text = "LV [V]"
                elif col == 4:
                    label_text = "MaxTV [V]"
                elif col == 5:
                    label_text = "SW mode"
                elif col == 6:
                    label_text = "TVmeas [V]"
                elif col == 7:
                    label_text = "Vmeas [V]"
                elif col == 8:
                    label_text = "Imeas [A]"

                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg=bg_color)
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

            elif row >= 0 and col == 0:
                if row > 0:
                    continue

                label_text = device
                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg='gray70')
                label.grid(row=row, column=col, rowspan=device_rows, sticky="nsew")
                row_labels.append(label)

            #Sensor name
            elif col == 1:
                bg_color = 'gray70'

                if device == 'GBT':
                    label_text = gbt_row_sens[row]
                else:
                    label_text = rp_row_sens[row]

                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg=bg_color)
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

            #LV Power & UserConfig
            elif col==2 or col==5:
                if col == 2 :
                    subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                    subframe.grid(row=row, column=col, sticky="nsew")
                    subframe.grid_columnconfigure(0, weight=1)
                    subframe.grid_rowconfigure(0, weight=1)

                    if device == 'GBT':
                        ch_name = gbt_row_ch_name[row]
                        button_text_onoff,button_bg_onoff = on_off_device_value(gbt_row_ch_name[row])
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda r=row: on_off_device_wd(gbt_row_ch_name[r-0],'outputSwitch'), bg=button_bg_onoff )
                    else:
                        ch_name = rp_row_ch_name[row]
                        button_text_onoff,button_bg_onoff = on_off_device_value(rp_row_ch_name[row])
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda r=row: on_off_device_wd(rp_row_ch_name[r-0],'outputSwitch'), bg=button_bg_onoff )
                    button.grid(row=0, column=0, sticky=tk.EW)
                    row_buttons.append(button)
                    ### button_update_items.append(('onoff_device', button, ch_name))
                    add_button_widget_binding('outputSwitch', ch_name,
                                              ('onoff_device', button, ch_name))
                    update_on_off_device_button(button,ch_name)

                else:
                    subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                    subframe.grid(row=row, column=col, sticky="nsew")
                    subframe.grid_columnconfigure(0, weight=1)
                    subframe.grid_rowconfigure(0, weight=1)

                    if device == 'GBT':
                        ch_name = gbt_row_ch_name[row]
                        button_text_onoff,button_bg_onoff = userconfig_device_value(gbt_row_ch_name[row])
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda r=row: on_off_device_wd(gbt_row_ch_name[r],'outputUserConfig'), bg=button_bg_onoff )
                    else:
                        ch_name = rp_row_ch_name[row]
                        button_text_onoff,button_bg_onoff = userconfig_device_value(rp_row_ch_name[row])
                        button = tk.Button(subframe, text=button_text_onoff, command=lambda r=row: on_off_device_wd(rp_row_ch_name[r],'outputUserConfig'), bg=button_bg_onoff )
                    button.grid(row=0, column=0, sticky=tk.EW)
                    row_buttons.append(button)
                    ### button_update_items.append(('userconfig_device', button, ch_name))
                    add_button_widget_binding('outputUserConfig', ch_name,
                                              ('userconfig_device', button, ch_name))
                    update_userconfig_device_button(button,ch_name)

            #LV outputVoltage
            elif col == 3:
                subframe = tk.Frame(frame, borderwidth=1, relief="solid")
                subframe.grid(row=row, column=col, sticky="nsew")
                subframe.grid_columnconfigure(0, weight=1)
                subframe.grid_columnconfigure(1, weight=1)
                subframe.grid_rowconfigure(0, weight=1)

                button_text = "Fix"

                if device == 'GBT':
                    ch_name = gbt_row_ch_name[row]
                    label_text = get_value_use_all(gbt_row_ch_name[row],'outputVoltage')
                    button = tk.Button(subframe, text=button_text, command=lambda r=row: device_lv_fix_wd(gbt_row_ch_name[r]))
                else:
                    ch_name = rp_row_ch_name[row]
                    label_text = get_value_use_all(rp_row_ch_name[row],'outputVoltage')
                    button = tk.Button(subframe, text=button_text, command=lambda r=row: device_lv_fix_wd(rp_row_ch_name[r]))

                label = tk.Label(subframe, text=label_text, bg= 'gray90')

                label.grid(row=0, column=0, sticky="nsew")
                button.grid(row=0, column=1, sticky="nsew")
                row_labels.append(label)
                row_buttons.append(button)
                ### text_update_items.append(('device', label, ch_name, 'outputVoltage'))
                add_text_widget_binding('outputVoltage', ch_name, ('device', label, ch_name))
                update_device_text(label,ch_name,'outputVoltage')

            #LV MaxTV
            elif col == 4:

                if device == 'GBT':
                    ch_name=gbt_row_ch_name[row]
                    label_text = get_value_use_all(gbt_row_ch_name[row],'outputSupervisionMaxTerminalVoltage')
                else:
                    ch_name=rp_row_ch_name[row]
                    label_text = get_value_use_all(rp_row_ch_name[row],'outputSupervisionMaxTerminalVoltage')
                label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray90')
                ### text_update_items.append(('device', label, ch_name, 'outputSupervisionMaxTerminalVoltage'))
                max_tv_labels.append(label)
                label.bind("<Button-1>", lambda event, channel=ch_name: max_terminal_voltage_window(channel))
                add_text_widget_binding('outputSupervisionMaxTerminalVoltage', ch_name,
                                        ('device', label, ch_name))
                update_device_text(label,ch_name,'outputSupervisionMaxTerminalVoltage')
                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

            else:

                if col == 6:
                    if device == 'GBT':
                        ch_name=gbt_row_ch_name[row]
                        label_text = get_value_use_all(gbt_row_ch_name[row],'outputMeasurementTerminalVoltage')
                    else:
                        ch_name=rp_row_ch_name[row]
                        label_text = get_value_use_all(rp_row_ch_name[row],'outputMeasurementTerminalVoltage')
                    label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray90')
                    ### text_update_items.append(('device', label, ch_name, 'outputMeasurementTerminalVoltage'))
                    add_text_widget_binding('outputMeasurementTerminalVoltage', ch_name,
                                            ('device', label, ch_name))
                    update_device_text(label,ch_name,'outputMeasurementTerminalVoltage')

                if col == 7:
                    if device == 'GBT':
                        ch_name=gbt_row_ch_name[row]
                        label_text = get_value_use_all(gbt_row_ch_name[row],'outputMeasurementSenseVoltage')
                    else:
                        ch_name=rp_row_ch_name[row]
                        label_text = get_value_use_all(rp_row_ch_name[row],'outputMeasurementSenseVoltage')
                    label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray90')
                    ### text_update_items.append(('device', label, ch_name, 'outputMeasurementSenseVoltage'))
                    add_text_widget_binding('outputMeasurementSenseVoltage', ch_name,
                                            ('device', label, ch_name))
                    update_device_text(label,ch_name,'outputMeasurementSenseVoltage')

                if col == 8:
                    if device == 'GBT':
                        ch_name=gbt_row_ch_name[row]
                        label_text = get_value_use_all(gbt_row_ch_name[row],'outputMeasurementCurrent')
                    else:
                        ch_name=rp_row_ch_name[row]
                        label_text = get_value_use_all(rp_row_ch_name[row],'outputMeasurementCurrent')
                    label = tk.Label(frame, borderwidth=1, relief="solid", text=label_text, bg= 'gray90')
                    ### text_update_items.append(('device', label, ch_name, 'outputMeasurementCurrent'))
                    add_text_widget_binding('outputMeasurementCurrent', ch_name,
                                            ('device', label, ch_name))
                    update_device_text(label,ch_name,'outputMeasurementCurrent')

                label.grid(row=row, column=col, sticky="nsew")
                row_labels.append(label)

        labels.append(row_labels)
        buttons.append(row_buttons)
    return frame, labels, buttons


def create_gui(root_frame):
    global gbt_s_nm
    global rp_s_nm
    global d_sens
    gbt_rows = gbt_s_nm+1
    rp_rows = rp_s_nm+1
    n_sens = 0
    frame_grid = []

    #frame_top = tk.Frame(root_frame,bg='gray90')
    #frame_top.pack(side="top", pady=10)

    #label_title = tk.Label(frame_top, text="STS Voltage Manager", font=("Helvetica", 24), bg='gray90')
    #label_title.pack(pady=5)

    #time_label = tk.Label(frame_top, text="", font=("Helvetica", 14), bg='gray90')
    #time_label.pack(padx=20)


    for i in range(display_nrow):#行row
        row_frames = []
        for j in range(display_ncol):#列columm
            if d_sens[n_sens] != 'GBT' and d_sens[n_sens] != 'RP':
                frame, _, _ = create_frame(root_frame, 8, 9, d_sens[n_sens])
                frame.grid(row=i, column=j, padx=5, pady=5)
            elif d_sens[n_sens] == 'GBT':
                frame, _, _ = create_frame_device(root_frame, 'GBT',gbt_rows, 9)
                frame.grid(row=i, column=j, padx=5, pady=5)
            else:
                frame, _, _ = create_frame_device(root_frame, 'RP', rp_rows, 9)
                frame.grid(row=i, column=j, padx=5, pady=5)

            row_frames.append(frame)
            n_sens+=1
        frame_grid.append(row_frames)


def place_window_near_mouse(window, dx=20, dy=20):
    root.update_idletasks()

    x = root.winfo_pointerx() + dx
    y = root.winfo_pointery() + dy

    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()

    win_w = window.winfo_reqwidth()
    win_h = window.winfo_reqheight()

    if x + win_w > screen_w:
        x = max(0, screen_w - win_w)
    if y + win_h > screen_h:
        y = max(0, screen_h - win_h)

    window.geometry(f"+{x}+{y}")

remote_pending = False
remote_result = {}
last_sample = {}
sample_time = 0
ramp_results = {}
lv_busy = False
lv_result = None


def remote_status():
    with snmp_data_lock:
        age = round(time.monotonic() - sample_time, 1) if sample_time else None
        valid = cache.fresh(sample_time)
        info = sample_info
        readings = {ch: {oid: last_sample.get(oid, {}).get(ch) if valid else None for oid in object_list
                         if oid != "outputUserConfig"}
                    for ch, name in number_to_name.items() if name.split("_")[0] in marked_sensors}
    return dict(window=control_window, modules=list(marked_sensors),
                hv=[s for s, mark in marked_sensors.items() if mark.get()],
                lv=[s + side for (s, side), mark in marked_lv_sides.items() if mark.get()],
                pending=remote_pending, last_request=remote_result,
                ramps=list(active_ramps), ramp_results=ramp_results,
                plots_ready=list(plot_buttons.values()),
                lv_busy=lv_busy, lv_result=lv_result, sample_age_s=age,
                sample_fresh=valid, sample_ok=valid and not info.get("errors") and not info.get("missing"),
                sample_time_unix=info.get("timestamp"), sample_duration_s=info.get("duration"),
                sample_reader=info.get("reader"),
                sample_pid=info.get("pid"), sample_errors=info.get("errors", {}),
                sample_missing=info.get("missing", {}),
                channels={number_to_name[ch]: dict(channel=ch, **values) for ch, values in readings.items()})


def control_plan(words):
    if len(words) not in (3, 4):
        raise ValueError("Expected hv/lv ACTION all or hv ACTION MODULE or lv ACTION MODULE P/N/PN")
    kind, action, module = words[:3]
    if kind not in ("hv", "lv"):
        raise ValueError("Expected hv or lv")
    if module == "all" and len(words) == 3:
        if kind == "hv":
            targets = [(s, "PN") for s, mark in marked_sensors.items() if mark.get()]
        else:
            targets = [key for key, mark in marked_lv_sides.items() if mark.get()]
    elif kind == "hv" and module in marked_sensors and len(words) == 3:
        targets = [(module, "PN")]
    elif kind == "lv" and module in marked_sensors and len(words) == 4 and words[3] in ("p", "n", "pn"):
        sides = words[3].upper()
        targets = [(module, side) for side in sides]
    else:
        raise ValueError("Invalid module, window or side")
    if not targets:
        raise ValueError("No checked targets")
    if kind == "hv" and action == "stop":
        selected = [s for s, _ in targets]
        cancel = (remote_pending and remote_result["operation"].startswith("hv")
                  and any(s in selected for s in remote_result["starts"]))
        return dict(operation="stop", targets=[s for s in selected if s in active_ramps],
                    cancel_pending=cancel)
    if lv_busy or any(s in active_ramps for s, _ in targets):
        raise ValueError("Operation in progress")
    if kind == "lv":
        if action not in ("on", "off"):
            raise ValueError("Expected on/off")
        channels = [name_to_number[f"{s}_{side}{rail}"] for s, side in targets
                    for rail in ("2.5", "2.3")]
        return dict(operation="lv " + action, targets=targets, channels=channels)
    if action not in ("on", "off", "up", "down"):
        raise ValueError("Expected up/down/on/off/stop")
    up = action in ("up", "on")
    target = float(DEFAULT_HV_RAMP_UP_TARGET) if up else 0.0
    starts = {}
    with snmp_data_lock:
        if not cache.fresh(sample_time):
            raise ValueError("No recent SNMP sample")
        for sensor, sides in targets:
            values = []
            for side in sides:
                ch = name_to_number[f"{sensor}_{side}_HV"]
                v = float(last_sample["outputVoltage"][ch])
                switch = last_sample["outputSwitch"][ch]
                if not math.isfinite(v) or v < 0 or (up and v > target):
                    raise ValueError(f"{ch}: check HV setpoint")
                if switch != ("1" if v else "0"):
                    raise ValueError(f"{ch}: check switch and setpoint in GUI")
                values.append(v)
            if len(set(values)) != 1:
                raise ValueError(f"{sensor}: unequal P/N setpoints")
            if values[0] != target:
                starts[sensor] = values[0]
    return dict(operation="hv up" if up else "hv down", targets=targets, starts=starts,
                target_V=target, step_V=5 if up else 10, interval_s=15 if up else 10)


def dispatch_control(words):
    global remote_pending, remote_result
    mode, *args = [word.lower() for word in words]
    if mode not in ("preview", "apply"):
        raise ValueError("Invalid mode")
    if args == ["status"]:
        return remote_status()
    if args[:1] == ["plot"]:
        return plot_command(args, apply=mode == "apply")
    if args[:1] == ["checks"]:
        return checkbox_command(args[1:], apply=mode == "apply")
    plan = control_plan(args)
    if mode == "preview":
        return dict(state="preview", **plan)
    if plan["operation"] == "stop":
        if plan["cancel_pending"]:
            remote_result["stop_requested"] = True
        for sensor in plan["targets"]:
            stop_task(sensor)
        return dict(state="stop_requested", **plan)
    if remote_pending or root.grab_current() is not None:
        raise ValueError("Dialog or request pending")
    if plan.get("starts") == {}:
        return dict(state="already_at_target", **plan)
    remote_pending = True
    remote_result = dict(state="queued", **plan)

    def run():
        global remote_pending
        try:
            if remote_result.get("stop_requested"):
                remote_result["state"] = "cancelled"
                return
            if control_plan(args) != plan:
                raise ValueError("Selection or setpoint changed. Request again.")
            if args[0] == "lv":
                switch_marked_lv(args[1] == "on", plan["targets"])
            else:
                for sensor, sides in plan["targets"]:
                    if sensor in plan["starts"]:
                        if not start_ramp(sensor, "RampUp" if plan["target_V"] else "RampDown",
                                          plan["interval_s"], plan["step_V"], plan["starts"][sensor],
                                          plan["target_V"]):
                            raise RuntimeError(f"{sensor}: failed to start")
            remote_result["state"] = "dispatched"
        except Exception as exc:
            remote_result.update(state="error", error=str(exc))
        finally:
            remote_pending = False

    root.after_idle(run)
    return remote_result


control_window = str(iwin) if iwin in (1, 2) else "full"


if __name__ == "__main__":
    '''root = tk.Tk()
    root.title("STS_Voltage_Manager")
    root.resizable(False, False)
    root.configure(bg="gray90")

    frame_top = tk.Frame(root,bg='gray90')
    
    frame_top.pack(side="top", pady=10)

    label_title = tk.Label(frame_top, text="STS Voltage Manager", font=("Helvetica", 24), bg='gray90')
    label_title.pack(pady=5)

    time_label = tk.Label(frame_top, text="", font=("Helvetica", 14), bg='gray90')
    time_label.pack(padx=20)
    update_time_fun()


    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    x = (screen_width // 2) - (window_width // 2)
    y = (screen_height // 2) - (window_height // 2)
    root.geometry(f"{window_width}x{window_height}+{x}+{y}")

    
    frame = tk.Frame(root, bg='gray90')
    frame.pack()


    create_gui(frame)

    root.mainloop()'''

    root = tk.Tk()
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    x = (screen_width // 2) - (window_width // 2)
    y = (screen_height // 2) - (window_height // 2)
    root.geometry(f"{window_width}x{window_height}+{x}+{y}")
    canvas = tk.Canvas(root)

    frame = tk.Frame(canvas,bg='gray90')

    root.title("STS_Voltage_Manager")
    root.resizable(False, False)
    root.configure(bg="gray90")

    scrollbar = tk.Scrollbar(canvas, orient=tk.VERTICAL, command=canvas.yview)

    try:
        default_marks = checkbox_csv.read_marks(marks_path)
    except FileNotFoundError:
        default_marks = set()
    except (OSError, ValueError, csv.Error) as exc:
        messagebox.showwarning("Checkbox defaults", f"{marks_path.name}: {exc}\nStarting with all boxes unchecked.", parent=root)

    create_gui(frame)

    worker = threading.Thread(target=snmp_walk_all_worker, daemon=True)
    worker.start()

    #update_all_widgets()

    canvas.configure(scrollregion=(0, 0, f"{window_width}", 1600))
    canvas.configure(yscrollcommand=scrollbar.set)

    selection = ttk.Frame(root)
    selection.pack(side=tk.BOTTOM, anchor=tk.E, padx=8, pady=3)
    sample_label = tk.Label(selection)
    sample_label.pack(side=tk.LEFT, padx=8)
    process_changed_widgets()
    ttk.Label(selection, text=f"checkbox ({control_window})  表示中のモジュールのみ").pack(side=tk.LEFT, padx=5)
    for action, label in (("check", "Default CSVと照合"), ("load", "Default CSVを反映"),
                          ("save", "名前を付けて保存…")):
        ttk.Button(selection, text=label, command=lambda a=action: checkbox_dialog(a)).pack(
            side=tk.LEFT, padx=5)

    marked_controls = ttk.Frame(root)
    marked_controls.pack(side=tk.BOTTOM, fill=tk.X, padx=5, pady=5)
    ttk.Button(marked_controls, text="All HV up",
               command=lambda: ramp_marked_sensors("RampUp")).pack(side=tk.LEFT, padx=4)
    ttk.Button(marked_controls, text="All HV down",
               command=lambda: ramp_marked_sensors("RampDown")).pack(side=tk.LEFT, padx=4)
    ttk.Button(marked_controls, text="All HV stop",
               command=stop_marked_ramps).pack(side=tk.LEFT, padx=4)

    for action, enabled, padding in (("ON", True, (20, 4)), ("OFF", False, 4)):
        button = ttk.Button(marked_controls, text=f"All LV {action}",
                            command=lambda value=enabled: switch_marked_lv(value))
        button.pack(side=tk.LEFT, padx=padding)
        marked_lv_buttons.append(button)

    max_tv_permission_button = tk.Button(
        marked_controls, text="MaxTV変更許可（危険）", command=toggle_max_tv_edit,
        bg="gray80", fg="black",
    )
    max_tv_permission_button.pack(side=tk.RIGHT)

    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    canvas.pack(expand=True, fill=tk.BOTH)
    canvas.create_window((0,0), window=frame, anchor="nw", width=f"{window_width}", height=1600)

    def on_mousewheel(event):
        # Ignore events from voltage dialogs and graph windows.
        if event.widget.winfo_toplevel() != root:
            return

        if event.num == 4:       # Linux: scroll up
            steps = -1
        elif event.num == 5:     # Linux: scroll down
            steps = 1
        elif event.delta:        # Windows / macOS
            steps = -1 if event.delta > 0 else 1
        else:
            return

        canvas.yview_scroll(steps * 3, "units")
        return "break"

    root.bind("<Button-4>", on_mousewheel, add="+")
    root.bind("<Button-5>", on_mousewheel, add="+")
    root.bind("<MouseWheel>", on_mousewheel, add="+")

    import sts_voltage_ctl
    try:
        sts_voltage_ctl.listen(root, control_window, dispatch_control)
    except OSError as exc:
        messagebox.showwarning("External control unavailable", str(exc), parent=root)

    root.mainloop()

