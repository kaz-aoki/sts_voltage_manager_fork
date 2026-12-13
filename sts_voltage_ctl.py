#!/usr/bin/python3
"""Local Linux client and Tk event-loop transport for the STS manager."""
import argparse
import checkbox_csv
import fcntl
import json
import os
from pathlib import Path
import socket
import sys
import tkinter as tk


def address(window):
    if window not in ("full", "1", "2"):
        raise ValueError("invalid window")
    directory = Path(f"/run/user/{os.getuid()}")
    st = directory.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise PermissionError("private runtime directory required")
    return str(directory / f"sts-voltage-{window}.sock")


def listen(root, window, dispatch):
    path = address(window)
    lock = open(path + ".lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    Path(path).unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    server.bind(path)
    os.chmod(path, 0o600)
    server.listen(8)
    server.setblocking(False)

    def accept(sock, mask, owner=lock):
        client, _ = sock.accept()
        client.setblocking(False)

        def close():
            root.tk.deletefilehandler(client)
            client.close()

        def receive(conn, mask):
            root.after_cancel(timer)
            try:
                data = conn.recv(513)
                if not data or len(data) > 512:
                    return
                try:
                    answer = dispatch(data.decode("ascii").split())
                except Exception as exc:
                    answer = {"error": str(exc)}
                conn.send(json.dumps(answer).encode())
            except OSError:
                pass
            finally:
                close()

        timer = root.after(2000, close)
        root.tk.createfilehandler(client, tk.READABLE, receive)

    root.tk.createfilehandler(server, tk.READABLE, accept)


def request(window, words):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(5)
        client.connect(address(window))
        client.send(" ".join(words).encode())
        return json.loads(client.recv(65536))


def main():
    parser = argparse.ArgumentParser(description="Preview by default. --apply executes without Yes/No on updated GUI.")
    parser.add_argument("-w", "--window", choices=["full", "1", "2"], default="full")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("command", nargs="+", help="status | plot close all/MODULE | checks check/load | checks save FILE | hv up/down/stop all | hv on/off MODULE | lv on/off all or MODULE P/N/PN")
    args = parser.parse_args()
    words = ["apply" if args.apply else "preview"] + args.command
    try:
        if [w.lower() for w in args.command[:2]] == ["checks", "save"]:
            if len(args.command) != 3:
                parser.error("checks save FILE")
            path = Path(args.command[2]).expanduser().absolute()
            result = request(args.window, ["preview", "checks", "snapshot"])
            if "error" not in result:
                result.update(path=str(path), state="preview")
                if args.apply:
                    try:
                        checkbox_csv.save(path, result["snapshot"])
                    except OSError as exc:
                        result = {"error": str(exc)}
                    else:
                        result["state"] = "saved"
        else:
            result = request(args.window, words)
    except (OSError, ValueError) as exc:
        result = {"error": str(exc), "window": args.window,
                  "hint": "Check GUI and status before retrying. Delivery unknown."}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
