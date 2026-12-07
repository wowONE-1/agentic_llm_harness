"""Tkinter client. HTTP and mount setup run off the UI thread."""
import json
from queue import Empty, Queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from urllib.error import HTTPError
import uuid

from client.cli import Client, mount_options
from client.mount import mounted


def launch(args):
    root = tk.Tk()
    root.title("Agent Runtime")
    root.geometry("780x540")
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(5, weight=1)
    updates = Queue()
    state = {"connection": None}
    folder = tk.StringVar()
    writable = tk.BooleanVar()
    status = tk.StringVar(value="Отключён")

    def field(row, label, value, **options):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
        entry = ttk.Entry(frame, **options)
        entry.insert(0, value or "")
        entry.grid(row=row, column=1, sticky="ew", padx=8, pady=3)
        return entry

    address = field(0, "Адрес", args.url)
    token = field(1, "Токен", args.token, show="•")
    ssh_host = field(2, "SSH-сервер", args.ssh_host)
    ttk.Label(frame, textvariable=folder, width=48).grid(row=3, column=1, sticky="w")
    ttk.Button(frame, text="Папка…",
               command=lambda: folder.set(filedialog.askdirectory() or folder.get())).grid(row=3, column=0)
    ttk.Checkbutton(frame, text="Разрешить запись", variable=writable).grid(row=3, column=2)
    ttk.Label(frame, textvariable=status).grid(row=4, column=1, sticky="w", padx=8)
    log = tk.Text(frame, state="disabled", wrap="word")
    log.grid(row=5, column=0, columnspan=3, sticky="nsew", pady=8)
    prompt = ttk.Entry(frame)
    prompt.grid(row=6, column=0, columnspan=2, sticky="ew")

    def append(line):
        log.configure(state="normal")
        log.insert("end", line + "\n")
        log.see("end")
        log.configure(state="disabled")

    def background(action, finished=lambda: None, relevant=lambda: True):
        def worker():
            try:
                action()
            except Exception as error:
                updates.put(lambda msg=str(error): status.set(msg) if relevant() else None)
            finally:
                updates.put(finished)
        threading.Thread(target=worker, daemon=True).start()

    def connect(with_mount):
        if state["connection"] is not None or connect_btn.instate(["disabled"]):
            return
        url, secret, target, path, rw = address.get(), token.get(), ssh_host.get(), folder.get(), writable.get()
        if with_mount and (not target or not path):
            status.set("Выбери папку и укажи SSH-сервер")
            return
        status.set("Подключаюсь…")
        connect_btn.state(["disabled"])
        mount_btn.state(["disabled"])
        def open_session():
            context = None
            processes = ()
            destination = url
            if with_mount:
                context = mounted(path, target, rw=rw, **mount_options(args))
                destination, *processes = context.__enter__()
            client = Client(destination, secret, args.session)
            try:
                client.connect()
            except Exception:
                if context:
                    context.__exit__(None, None, None)
                raise
            def connected():
                state["connection"] = dict(client=client, mount=context, processes=processes,
                                           run=None, pending=None, cursor=0, stopped=threading.Event())
                status.set(f"Подключён · {'RW' if rw else 'RO'}" if with_mount else "Подключён")
                send_btn.configure(text="Отправить")
                send_btn.state(["!disabled"])
                disconnect_btn.state(["!disabled"])
            updates.put(connected)
        def finished():
            if state["connection"] is None:
                connect_btn.state(["!disabled"])
                mount_btn.state(["!disabled"])
        background(open_session, finished)

    def send():
        connection = state["connection"]
        line = prompt.get().strip()
        if connection is None or send_btn.instate(["disabled"]):
            return
        client = connection["client"]
        if connection["run"] is None and connection["pending"] is None:
            if not line:
                return
            connection["pending"] = (uuid.uuid4().hex, line)
            append("Вы  " + line)
            prompt.delete(0, "end")
        status.set("Выполняется…")
        send_btn.state(["disabled"])
        def relevant():
            return state["connection"] is connection
        def watch():
            if connection["stopped"].is_set():
                return
            if connection["run"] is None:
                request_id, text = connection["pending"]
                connection["run"] = client.call("message", request_id=request_id, prompt=text)["run_id"]
                connection["pending"] = None
            def event(raw):
                item = json.loads(raw)
                connection["cursor"] = item["seq"]
                label = item["type"]
                if label == "tool_start":
                    label = item["tool"]
                if label == "result":
                    label = f"{item['status']}  {item['answer']}"
                updates.put(lambda: append(label) if relevant() else None)
            client.watch(connection["run"], after=connection["cursor"], emit=event,
                         stopped=connection["stopped"])
            connection["run"] = None
            updates.put(lambda: status.set("Подключён") if relevant() else None)
        def ended():
            if not relevant():
                return
            label = "Продолжить" if connection["run"] or connection["pending"] else "Отправить"
            send_btn.configure(text=label)
            send_btn.state(["!disabled"])
        background(watch, ended, relevant)

    def cancel():
        if connection := state["connection"]:
            background(lambda: connection["client"].call("cancel", request_timeout=5),
                       relevant=lambda: state["connection"] is connection)

    def disconnect(*, quit_after=False, lost=False):
        connection = state["connection"]
        if connection is None:
            if quit_after and not connect_btn.instate(["disabled"]):
                root.quit()
            return
        state["connection"] = None
        connection["stopped"].set()
        status.set("Связь потеряна. Закрываю старое монтирование…" if lost else "Отключаюсь…")
        send_btn.state(["disabled"])
        disconnect_btn.state(["disabled"])
        def shutdown():
            try:
                if lost:
                    return
                client = connection["client"]
                if connection["run"] or connection["pending"]:
                    client.call("cancel", request_timeout=5)
                deadline = time.monotonic() + 5
                while True:
                    try:
                        client.call("release", request_timeout=5)
                        break
                    except HTTPError as error:
                        if error.code != 409 or time.monotonic() >= deadline:
                            raise
                        error.close()
                        time.sleep(.2)
            finally:
                if connection["mount"]:
                    connection["mount"].__exit__(None, None, None)
        def disconnected():
            if quit_after:
                root.quit()
                return
            status.set("Связь потеряна. Нажми «Смонтировать» для новой сессии." if lost else "Отключён")
            connect_btn.state(["!disabled"])
            mount_btn.state(["!disabled"])
        background(shutdown, disconnected)

    def poll():
        try:
            while True:
                updates.get_nowait()()
        except Empty:
            pass
        if connection := state["connection"]:
            if any(process.poll() is not None for process in connection["processes"]):
                disconnect(lost=True)
        root.after(100, poll)

    connect_btn = ttk.Button(frame, text="Подключить", command=lambda: connect(False))
    connect_btn.grid(row=0, column=2)
    disconnect_btn = ttk.Button(frame, text="Отключить", command=disconnect, state="disabled")
    disconnect_btn.grid(row=1, column=2)
    mount_btn = ttk.Button(frame, text="Смонтировать", command=lambda: connect(True))
    mount_btn.grid(row=2, column=2)
    send_btn = ttk.Button(frame, text="Отправить", command=send, state="disabled")
    send_btn.grid(row=6, column=2)
    ttk.Button(frame, text="Отменить запуск", command=cancel).grid(row=4, column=2)
    prompt.bind("<Return>", lambda _: send())
    root.protocol("WM_DELETE_WINDOW", lambda: disconnect(quit_after=True))
    root.after(100, poll)
    root.mainloop()
    root.destroy()
