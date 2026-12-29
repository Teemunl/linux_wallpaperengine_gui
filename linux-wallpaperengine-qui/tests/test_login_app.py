import importlib
import os
import sys
import threading
import types
import unittest
from unittest.mock import MagicMock, patch


SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)


def _import_gui_module():
    """Import gui.py with minimal stubs for optional runtime dependencies if unavailable."""
    stubbed = {}

    tkinter_mod = types.ModuleType("tkinter")
    ttk_mod = types.ModuleType("tkinter.ttk")
    ttk_mod.Frame = type("Frame", (), {})
    messagebox_mod = types.ModuleType("tkinter.messagebox")
    simpledialog_mod = types.ModuleType("tkinter.simpledialog")
    tkinter_mod.ttk = ttk_mod
    tkinter_mod.messagebox = messagebox_mod
    tkinter_mod.simpledialog = simpledialog_mod

    optional_modules = {
        "tkinter": tkinter_mod,
        "tkinter.ttk": ttk_mod,
        "tkinter.messagebox": messagebox_mod,
        "tkinter.simpledialog": simpledialog_mod,
        "PIL": types.ModuleType("PIL"),
        "PIL.Image": types.ModuleType("PIL.Image"),
        "PIL.ImageTk": types.ModuleType("PIL.ImageTk"),
        "requests": types.ModuleType("requests"),
        "browser_cookie3": types.ModuleType("browser_cookie3"),
        "bs4": types.ModuleType("bs4"),
        "psutil": types.ModuleType("psutil"),
    }
    optional_modules["PIL"].Image = optional_modules["PIL.Image"]
    optional_modules["PIL"].ImageTk = optional_modules["PIL.ImageTk"]
    optional_modules["bs4"].BeautifulSoup = MagicMock()

    for name, module in optional_modules.items():
        if name not in sys.modules:
            try:
                importlib.import_module(name)
            except ImportError:
                stubbed[name] = module

    if stubbed:
        with patch.dict(sys.modules, stubbed):
            if "gui" in sys.modules:
                return importlib.reload(sys.modules["gui"])
            return importlib.import_module("gui")

    if "gui" in sys.modules:
        return sys.modules["gui"]
    return importlib.import_module("gui")


gui = _import_gui_module()


class TestLoginApp(unittest.TestCase):
    def _create_app(self):
        root = MagicMock()
        mock_manager_cls = MagicMock()
        mock_manager = mock_manager_cls.return_value
        mock_thread_cls = MagicMock()

        with (
            patch.object(gui, "tk", MagicMock()),
            patch.object(gui, "ttk", MagicMock()),
            patch.object(gui, "messagebox", MagicMock()),
            patch.object(gui, "simpledialog", MagicMock(askstring=MagicMock(return_value="testuser"))),
            patch.object(gui, "ScrollableFrame", MagicMock()),
            patch.object(gui, "WallpaperManager", mock_manager_cls),
            patch.object(gui, "kill_wallpaper_processes", MagicMock()),
            patch.object(gui, "get_displays", MagicMock(return_value=[])),
            patch.object(gui.time, "sleep", MagicMock()),
            patch.object(gui.os.path, "exists", MagicMock(return_value=False)),
            patch.object(gui.LoginApp, "save_config", MagicMock()),
            patch.object(gui.threading, "Thread", mock_thread_cls),
        ):
            threads_before = threading.active_count()
            app = gui.LoginApp(root)
            threads_after = threading.active_count()

        return app, mock_manager, mock_thread_cls, threads_before, threads_after

    def test_startup_and_cleanup_do_not_spawn_extra_worker_thread(self):
        app, mock_manager, mock_thread_cls, threads_before, threads_after = self._create_app()

        # Startup must not spawn a background worker thread
        mock_thread_cls.assert_not_called()
        self.assertEqual(threads_after, threads_before)

        # Removed dead state and methods should not exist on LoginApp
        for removed_attr in (
            "change_queue",
            "button_cooldown",
            "worker_thread",
            "start_wallpaper_worker",
            "handle_button_click",
            "change_wallpaper",
        ):
            self.assertFalse(hasattr(app, removed_attr), f"Unexpected attribute: {removed_attr}")

        # Verify __del__ performs remaining cleanup cleanly without change_queue
        app.image_cache["https://example.com/preview.png"] = object()
        mock_executor = MagicMock()
        app.executor.shutdown(wait=False)
        app.executor = mock_executor

        with patch.object(app, "cleanup_tasks", wraps=app.cleanup_tasks) as mock_cleanup:
            app.__del__()
            mock_cleanup.assert_called_once()

        mock_manager.kill_all.assert_called_once()
        mock_executor.shutdown.assert_called_once_with(wait=False)
        self.assertEqual(app.image_cache, {})

    def test_single_display_button_delegates_directly_to_wallpaper_manager(self):
        app, mock_manager, _, _, _ = self._create_app()
        app.display_vars = {"DP-1": MagicMock()}
        wallpaper = gui.WallpaperInfo(id="12345", preview_url="https://example.com/12345.png")

        created_buttons = []

        def fake_button(*args, **kwargs):
            btn = MagicMock()
            created_buttons.append(kwargs)
            return btn

        mock_ttk = MagicMock()
        mock_ttk.Button.side_effect = fake_button

        with patch.object(gui, "ttk", mock_ttk):
            app.create_display_buttons(MagicMock(), wallpaper)

        single_display_btn = next(b for b in created_buttons if b.get("text") == "DP-1")
        single_display_btn["command"]()
        mock_manager.change_wallpaper.assert_called_once_with("DP-1", "12345")


if __name__ == "__main__":
    unittest.main()
