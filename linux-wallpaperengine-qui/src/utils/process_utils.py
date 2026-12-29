import subprocess
import threading
from queue import Queue
import time
import os
import signal
import sys

def kill_wallpaper_processes():
    """Kill all running instances of linux-wallpaperengine and linux-wallpaper"""
    try:
        # Kill all instances of linux-wallpaperengine
        subprocess.run(
            "pkill -9 -f linux-wallpaperengine",
            shell=True,
            stderr=subprocess.DEVNULL,
            timeout=3
        )
        # Kill all instances of linux-wallpaper
        subprocess.run(
            "pkill -9 -f linux-wallpaper",
            shell=True,
            stderr=subprocess.DEVNULL,
            timeout=3
        )
        # Small delay to ensure processes are killed
        time.sleep(0.1)
    except Exception as e:
        print(f"Error killing wallpaper processes: {e}", file=sys.stderr)

def preexec_function():
    """Safely configure the child process"""
    try:
        # Create new process group
        os.setpgrp()
        # Ignore signals that might be sent to parent
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except Exception as e:
        print(f"Error in preexec_fn: {e}", file=sys.stderr)
        # Don't raise, as this would crash the child process
        pass

class WallpaperManager:
    def __init__(self):
        # Kill any existing processes first
        kill_wallpaper_processes()
        self.processes = {}
        self.command_queue = Queue()
        self.running = True
        self.lock = threading.Lock()  # Add thread lock
        self.silent_mode = True  # Add silent mode flag
        self.worker_thread = threading.Thread(target=self._process_commands, daemon=True)
        self.worker_thread.start()

    def _process_commands(self):
        while self.running:
            try:
                cmd = self.command_queue.get(timeout=1)
                if cmd is None:
                    break
                display_name, wallpaper_id = cmd
                self._change_wallpaper(display_name, wallpaper_id)
            except Exception:
                continue

    def _terminate_display_process(self, display_name):
        """Terminate the tracked wallpaper process group for a display"""
        if display_name not in self.processes:
            return False

        try:
            pgid = os.getpgid(self.processes[display_name])
            os.killpg(pgid, signal.SIGTERM)
            return True
        except ProcessLookupError:
            return False  # Process already terminated
        except Exception as e:
            print(f"Error killing process for display {display_name}: {e}", file=sys.stderr)
            return False

    def _start_display_process(self, display_name, wallpaper_id):
        """Start a wallpaper process for a display and track it if active"""
        process = self.run_wallpaper_engine(wallpaper_id, display_name)
        if process and process.poll() is None:  # Check if process started successfully
            self.processes[display_name] = process.pid
        return process

    def _change_wallpaper(self, display_name, wallpaper_id):
        with self.lock:
            try:
                # Kill previous process for this display
                if self._terminate_display_process(display_name):
                    time.sleep(0.1)  # Give process time to terminate

                # Start new process
                self._start_display_process(display_name, wallpaper_id)
            except Exception as e:
                print(f"Error in _change_wallpaper: {e}", file=sys.stderr)

    def change_wallpaper(self, display_name, wallpaper_id):
        """Queue a wallpaper change request"""
        self.command_queue.put((display_name, wallpaper_id))

    def change_wallpaper_all_displays(self, wallpaper_id, displays):
        """Change wallpaper on multiple displays"""
        with self.lock:
            # First kill all existing wallpaper processes
            for display in displays:
                self._terminate_display_process(display)

            # Small delay to ensure all processes are terminated
            time.sleep(0.2)

            # Start new processes for each display
            for display in displays:
                self._start_display_process(display, wallpaper_id)
                time.sleep(0.1)  # Small delay between starts

    def kill_all(self):
        """Kill all wallpaper processes"""
        self.running = False
        self.command_queue.put(None)  # Signal worker to stop
        
        # Kill process groups
        for pgid in self.processes.values():
            try:
                os.killpg(pgid, signal.SIGTERM)
                time.sleep(0.1)  # Give processes time to terminate gracefully
                try:
                    os.killpg(pgid, signal.SIGKILL)  # Force kill if still running
                except ProcessLookupError:
                    pass  # Process already terminated
            except Exception as e:
                print(f"Error killing process {pgid}: {e}")
        
        # Additional cleanup
        kill_wallpaper_processes()
        
        self.processes.clear()

    def run_wallpaper_engine(self, wallpaper_id, display_name):
        try:
            # Build command based on silent mode
            command = ["linux-wallpaperengine"]
            if self.silent_mode:
                command.append("--silent")
            command.extend([
                "--screen-root",
                str(display_name),
                str(wallpaper_id)
            ])
            print(f"Executing command: {' '.join(command)}")
            
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                preexec_fn=preexec_function,
                start_new_session=True
            )
            return process
        except Exception as e:
            print(f"Error running wallpaper engine: {e}", file=sys.stderr)
            return None

    def toggle_silent_mode(self):
        """Toggle silent mode flag"""
        self.silent_mode = not self.silent_mode
        print(f"Silent mode {'enabled' if self.silent_mode else 'disabled'}")
        return self.silent_mode
