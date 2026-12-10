# Licensed under the Apache-2.0 license

from pathlib import Path
import queue
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from usb_interrupt_loopback_gui import Application


class InterruptGuiTests(unittest.TestCase):
    def test_worker_launches_exact_one_byte_cli_and_preserves_failure(self):
        app = SimpleNamespace(events=queue.Queue())
        with patch("usb_interrupt_loopback_gui.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=1, stdout="OUT timed out")
            Application.worker(app, "0x0008")
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(Path(command[3]).name, "usb_interrupt_loopback.py")
        self.assertEqual(command[4:], ["--product-id", "0x0008", "--byte", "0x20",
                                       "--timeout-ms", "5000"])
        self.assertEqual(kwargs["timeout"], 30)
        self.assertEqual(app.events.get_nowait(), (1, "OUT timed out"))

    def test_worker_surfaces_launcher_and_process_timeout_errors(self):
        for error in (OSError("cannot execute"), subprocess.TimeoutExpired("test", 30,
                                                                          output=b"partial")):
            with self.subTest(error=type(error).__name__):
                app = SimpleNamespace(events=queue.Queue())
                with patch("usb_interrupt_loopback_gui.subprocess.run", side_effect=error):
                    Application.worker(app, "0x0007")
                code, output = app.events.get_nowait()
                self.assertEqual(code, 1)
                self.assertIn("FAIL:", output)
