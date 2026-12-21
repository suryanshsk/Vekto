import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.browser_agent import _ensure_managed_chromium


class BrowserInstallTests(unittest.TestCase):
    def test_existing_chromium_skips_download(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            executable = Path(temp_dir) / "chrome.exe"
            executable.touch()
            playwright = SimpleNamespace(chromium=SimpleNamespace(executable_path=str(executable)))
            with patch("core.browser_agent.subprocess.run") as run:
                _ensure_managed_chromium(playwright)
            run.assert_not_called()

    def test_missing_chromium_installs_full_browser_without_headless_shell(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            executable = root / "browsers" / "chromium" / "chrome.exe"
            playwright = SimpleNamespace(chromium=SimpleNamespace(executable_path=str(executable)))
            node = root / "node.exe"
            cli = root / "cli.js"
            node.touch()
            cli.touch()

            def install(args, **kwargs):
                executable.parent.mkdir(parents=True)
                executable.touch()
                self.assertFalse(kwargs["shell"])
                self.assertEqual(args[-2:], ["--no-shell", "chromium"])
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

            with patch(
                "core.browser_agent.compute_driver_executable",
                return_value=(str(node), str(cli)),
            ), patch("core.browser_agent.subprocess.run", side_effect=install) as run:
                _ensure_managed_chromium(playwright)

            args = run.call_args.args[0]
            self.assertEqual(args, [str(node), str(cli), "install", "--no-shell", "chromium"])
            self.assertTrue(executable.is_file())

    def test_failed_browser_download_reports_actionable_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            playwright = SimpleNamespace(chromium=SimpleNamespace(executable_path=str(root / "chrome.exe")))
            args = ["node", "cli.js", "install", "--no-shell", "chromium"]
            failure = subprocess.CompletedProcess(args, 1, stdout="", stderr="network unavailable")
            with patch("core.browser_agent.compute_driver_executable", return_value=("node", "cli.js")), patch(
                "core.browser_agent.subprocess.run", return_value=failure
            ), self.assertRaisesRegex(RuntimeError, "network unavailable"):
                _ensure_managed_chromium(playwright)


if __name__ == "__main__":
    unittest.main()
