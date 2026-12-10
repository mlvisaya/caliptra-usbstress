# Licensed under the Apache-2.0 license
"""Dedicated desktop launcher for the minimal EP1 interrupt reproducer."""

from pathlib import Path
import queue
import subprocess
import sys
import threading


class Application:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.root = root
        self.running = False
        self.events = queue.Queue()
        self.device = tk.StringVar(value="MCU0 - 0424:0007")
        self.status = tk.StringVar(value="Ready")
        root.title("HTG940 - Minimal EP1 interrupt loopback")
        root.geometry("850x520")
        root.protocol("WM_DELETE_WINDOW", self.close)
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Minimal interrupt firmware only: EP1 OUT 0x01 / IN 0x81, "
                  "configuration 1, interface 0, alternate 0.").pack(anchor="w")
        ttk.Label(frame, text="One byte 0x20, timeout 5000 ms. No zero-length packet, "
                  "no SET_INTERFACE, no automatic retry.").pack(anchor="w", pady=6)
        self.choice = ttk.Combobox(
            frame, textvariable=self.device, state="readonly",
            values=("MCU0 - 0424:0007", "MCU1 - 0424:0008"), width=30,
        )
        self.choice.pack(anchor="w", pady=6)
        self.run_button = ttk.Button(frame, text="Run one-byte interrupt loopback",
                                     command=self.start)
        self.run_button.pack(anchor="w", pady=6)
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=6)
        ttk.Label(frame, text="Keep your separate MCU UART monitor open to see the receive log. "
                  "This window shows host results only.").pack(anchor="w", pady=6)
        self.log = tk.Text(frame, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True)
        root.after(100, self.poll)

    def append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self) -> None:
        if self.running:
            return
        pid = "0x0007" if self.device.get() == "MCU0 - 0424:0007" else "0x0008"
        self.running = True
        self.choice.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.status.set("RUNNING - waiting for OUT completion; IN is submitted only if OUT succeeds")
        self.append(f"\n--- {self.device.get()}: sending one byte 0x20 ---\n")
        threading.Thread(target=self.worker, args=(pid,), daemon=True).start()

    def worker(self, pid: str) -> None:
        try:
            result = subprocess.run(
                [sys.executable, "-u", "-B",
                 str(Path(__file__).with_name("usb_interrupt_loopback.py")),
                 "--product-id", pid, "--byte", "0x20", "--timeout-ms", "5000"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.events.put((result.returncode, result.stdout))
        except subprocess.TimeoutExpired as error:
            output = error.stdout or b""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            self.events.put((1, output + "\nFAIL: host process exceeded 30 seconds and was terminated. "
                             "USB cleanup is not guaranteed; no retry.\n"))
        except OSError as error:
            self.events.put((1, f"FAIL: cannot launch host test: {error}\n"))

    def poll(self) -> None:
        try:
            code, output = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.append(output)
            self.status.set("PASS - one-byte echo verified" if code == 0
                            else "FAIL - see host output and separate MCU UART log")
            self.running = False
            self.choice.configure(state="readonly")
            self.run_button.configure(state="normal")
        self.root.after(100, self.poll)

    def close(self) -> None:
        if self.running:
            from tkinter import messagebox
            messagebox.showinfo("Test running", "Wait for the current test to finish before closing.")
            return
        self.root.destroy()


def main() -> None:
    import tkinter as tk
    root = tk.Tk()
    Application(root)
    root.mainloop()


if __name__ == "__main__":
    main()
