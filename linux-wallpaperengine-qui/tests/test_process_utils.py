import importlib.util
import io
import os
import signal
import sys
import unittest
from pathlib import Path
from unittest import mock

PROCESS_UTILS_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "utils" / "process_utils.py"
)
_SPEC = importlib.util.spec_from_file_location("process_utils", PROCESS_UTILS_PATH)
process_utils = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(process_utils)
WallpaperManager = process_utils.WallpaperManager


class TestWallpaperManager(unittest.TestCase):
    def _create_manager(self):
        with mock.patch.object(process_utils, "kill_wallpaper_processes") as mock_kill:
            manager = WallpaperManager()
        self.addCleanup(self._stop_manager, manager)
        return manager, mock_kill

    @staticmethod
    def _stop_manager(manager):
        manager.running = False
        manager.command_queue.put(None)
        if manager.worker_thread.is_alive():
            manager.worker_thread.join(timeout=2)

    def test_init_cleans_up_processes_once(self):
        manager, mock_kill = self._create_manager()

        mock_kill.assert_called_once_with()
        self.assertFalse(hasattr(manager, "_cleanup_old_processes"))

    def test_toggle_silent_mode(self):
        manager, _ = self._create_manager()

        self.assertTrue(manager.silent_mode)
        self.assertFalse(manager.toggle_silent_mode())
        self.assertFalse(manager.silent_mode)
        self.assertTrue(manager.toggle_silent_mode())
        self.assertTrue(manager.silent_mode)

    def test_change_wallpaper_terminates_existing_and_tracks_new_process(self):
        manager, _ = self._create_manager()
        manager.processes["DP-1"] = 1001

        new_proc = mock.Mock(pid=2002)
        new_proc.poll.return_value = None

        with (
            mock.patch.object(os, "getpgid", return_value=1001) as mock_getpgid,
            mock.patch.object(os, "killpg") as mock_killpg,
            mock.patch.object(process_utils.time, "sleep") as mock_sleep,
            mock.patch.object(manager, "run_wallpaper_engine", return_value=new_proc) as mock_run,
        ):
            manager._change_wallpaper("DP-1", "12345")

        mock_getpgid.assert_called_once_with(1001)
        mock_killpg.assert_called_once_with(1001, signal.SIGTERM)
        mock_sleep.assert_called_once_with(0.1)
        mock_run.assert_called_once_with("12345", "DP-1")
        self.assertEqual(manager.processes["DP-1"], 2002)

    def test_change_wallpaper_handles_process_lookup_error_silently(self):
        manager, _ = self._create_manager()
        manager.processes["DP-1"] = 1001

        new_proc = mock.Mock(pid=2003)
        new_proc.poll.return_value = None
        stderr_buf = io.StringIO()

        with (
            mock.patch.object(os, "getpgid", side_effect=ProcessLookupError),
            mock.patch.object(os, "killpg") as mock_killpg,
            mock.patch.object(process_utils.time, "sleep") as mock_sleep,
            mock.patch.object(manager, "run_wallpaper_engine", return_value=new_proc) as mock_run,
            mock.patch.object(sys, "stderr", stderr_buf),
        ):
            manager._change_wallpaper("DP-1", "12345")

        mock_killpg.assert_not_called()
        mock_sleep.assert_not_called()
        mock_run.assert_called_once_with("12345", "DP-1")
        self.assertEqual(manager.processes["DP-1"], 2003)
        self.assertEqual(stderr_buf.getvalue(), "")

    def test_terminate_display_process_logs_unexpected_errors_to_stderr(self):
        manager, _ = self._create_manager()
        manager.processes["DP-1"] = 1001
        stderr_buf = io.StringIO()

        with (
            mock.patch.object(os, "getpgid", side_effect=PermissionError("denied")),
            mock.patch.object(sys, "stderr", stderr_buf),
        ):
            result = manager._terminate_display_process("DP-1")

        self.assertFalse(result)
        self.assertIn("Error killing process for display DP-1: denied", stderr_buf.getvalue())

    def test_start_display_process_leaves_tracking_untouched_on_none_or_exited(self):
        manager, _ = self._create_manager()
        manager.processes["DP-1"] = 1001

        with mock.patch.object(manager, "run_wallpaper_engine", return_value=None):
            manager._start_display_process("DP-1", "111")
        self.assertEqual(manager.processes["DP-1"], 1001)

        exited_proc = mock.Mock(pid=3003)
        exited_proc.poll.return_value = 1
        with mock.patch.object(manager, "run_wallpaper_engine", return_value=exited_proc):
            manager._start_display_process("DP-1", "222")
        self.assertEqual(manager.processes["DP-1"], 1001)

        with mock.patch.object(manager, "run_wallpaper_engine", return_value=exited_proc):
            manager._start_display_process("HDMI-1", "222")
        self.assertNotIn("HDMI-1", manager.processes)

    def test_change_wallpaper_all_displays_teardown_launch_and_lookup_error(self):
        manager, _ = self._create_manager()
        manager.processes["DP-1"] = 1001
        manager.processes["HDMI-1"] = 1002

        proc_dp1 = mock.Mock(pid=4001)
        proc_dp1.poll.return_value = None
        proc_hdmi1 = mock.Mock(pid=4002)
        proc_hdmi1.poll.return_value = None

        def fake_getpgid(pid):
            if pid == 1001:
                raise ProcessLookupError
            return pid

        stderr_buf = io.StringIO()

        with (
            mock.patch.object(os, "getpgid", side_effect=fake_getpgid) as mock_getpgid,
            mock.patch.object(os, "killpg") as mock_killpg,
            mock.patch.object(process_utils.time, "sleep") as mock_sleep,
            mock.patch.object(
                manager,
                "run_wallpaper_engine",
                side_effect=[proc_dp1, proc_hdmi1],
            ) as mock_run,
            mock.patch.object(sys, "stderr", stderr_buf),
        ):
            manager.change_wallpaper_all_displays("99999", ["DP-1", "HDMI-1"])

        self.assertEqual(mock_getpgid.call_args_list, [mock.call(1001), mock.call(1002)])
        mock_killpg.assert_called_once_with(1002, signal.SIGTERM)
        self.assertEqual(
            mock_sleep.call_args_list,
            [mock.call(0.2), mock.call(0.1), mock.call(0.1)],
        )
        self.assertEqual(
            mock_run.call_args_list,
            [mock.call("99999", "DP-1"), mock.call("99999", "HDMI-1")],
        )
        self.assertEqual(manager.processes, {"DP-1": 4001, "HDMI-1": 4002})
        self.assertEqual(stderr_buf.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
