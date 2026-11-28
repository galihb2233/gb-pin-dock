"""
explorer_mgr.py - Windows Explorer interaction manager for PinDock.
Provides capabilities to:
- Detect if a folder is already opened in any Windows Explorer window/tab
- Bring that exact Explorer window to the foreground without opening a duplicate window
- Navigate an existing Explorer window if desired
- Open in new window or terminal
"""

import os
import sys
import ctypes
from ctypes import wintypes
from urllib.parse import unquote, urlparse
import subprocess

try:
    import pythoncom
    import win32com.client
    import win32gui
    import win32con
    import win32process
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


def normalize_path(path_str):
    """Normalize a filesystem path for robust case-insensitive comparison."""
    if not path_str:
        return ""
    try:
        norm = os.path.normcase(os.path.normpath(os.path.abspath(path_str)))
        return norm.rstrip("\\/")
    except Exception:
        return path_str.lower().rstrip("\\/")


def bring_window_to_foreground(hwnd):
    """
    Bulletproof Windows API technique to bring a window to the top and activate focus,
    even when Windows foreground lock restrictions are active.
    """
    if not hwnd:
        return False

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Allow any process to set foreground window
    try:
        user32.AllowSetForegroundWindow(-1)
        user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK
    except Exception:
        pass

    # If minimized, restore it
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    else:
        user32.ShowWindow(hwnd, 5)  # SW_SHOW

    fore_hwnd = user32.GetForegroundWindow()
    if fore_hwnd == hwnd:
        return True

    # Use SwitchToThisWindow (designed specifically for task-switchers)
    try:
        user32.SwitchToThisWindow(hwnd, True)
    except Exception:
        pass

    fore_thread = user32.GetWindowThreadProcessId(fore_hwnd, None)
    cur_thread = kernel32.GetCurrentThreadId()

    attached = False
    if fore_thread != cur_thread and fore_thread != 0:
        try:
            attached = user32.AttachThreadInput(cur_thread, fore_thread, True)
        except Exception:
            attached = False

    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        if attached:
            try:
                user32.AttachThreadInput(cur_thread, fore_thread, False)
            except Exception:
                pass

    return True


def find_explorer_window_by_path(target_path):
    """
    Inspects all open Windows Explorer windows/tabs via COM Shell.Application.
    Returns (matched_com_window, fallback_com_window, inspected_count).
    """
    if not HAS_WIN32:
        return None, None, 0

    target_norm = normalize_path(target_path)
    if not target_norm:
        return None, None, 0

    try:
        pythoncom.CoInitialize()
    except Exception:
        pass

    matched_window = None
    fallback_window = None
    inspected_count = 0

    try:
        shell = win32com.client.Dispatch("Shell.Application")
        windows = shell.Windows()

        for w in windows:
            try:
                inspected_count += 1
                # 1. Check LocationURL (e.g. file:///C:/path or file:///D:/Marvel%20Topics)
                loc_url = getattr(w, "LocationURL", None)
                if loc_url:
                    parsed = urlparse(loc_url)
                    if parsed.scheme == "file":
                        if parsed.netloc:
                            # UNC path: file://server/share/folder
                            url_path = f"\\\\{parsed.netloc}{unquote(parsed.path)}"
                        else:
                            url_path = unquote(parsed.path)
                            # Remove leading slash on Windows (e.g. /D:/... -> D:/...)
                            if url_path.startswith("/") and len(url_path) > 2 and url_path[2] == ":":
                                url_path = url_path[1:]

                        if normalize_path(url_path) == target_norm:
                            matched_window = w
                            break

                # 2. Check Document.Folder.Self.Path
                doc = getattr(w, "Document", None)
                if doc:
                    folder = getattr(doc, "Folder", None)
                    if folder:
                        self_item = getattr(folder, "Self", None)
                        if self_item:
                            doc_path = getattr(self_item, "Path", None)
                            if doc_path and normalize_path(doc_path) == target_norm:
                                matched_window = w
                                break

                # Save first valid explorer window as fallback for navigation reuse
                if fallback_window is None and loc_url:
                    fallback_window = w

            except Exception:
                continue

    except Exception as e:
        print(f"[explorer_mgr] Shell COM search exception: {e}")

    return matched_window, fallback_window, inspected_count


def find_cabinet_window_by_title(target_path):
    """
    Fallback: search visible CabinetWClass top-level windows matching folder name.
    """
    if not HAS_WIN32:
        return None

    target_norm = normalize_path(target_path)
    folder_name = os.path.basename(target_norm).lower()
    if not folder_name:
        return None

    found_hwnd = None

    def enum_cb(hwnd, lparam):
        nonlocal found_hwnd
        try:
            if win32gui.IsWindowVisible(hwnd):
                cls = win32gui.GetClassName(hwnd)
                if cls == "CabinetWClass":
                    title = win32gui.GetWindowText(hwnd).strip()
                    title_lower = title.lower()
                    if title_lower == folder_name or target_norm in title_lower:
                        found_hwnd = hwnd
                        return False  # Stop enumeration
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(enum_cb, 0)
    except Exception:
        pass

    return found_hwnd


def focus_or_open_folder(target_path, reuse_existing=False):
    """
    Main logic:
    1. Checks if an Explorer window currently has this folder open.
       If found, brings that window to foreground WITHOUT opening a new window!
    2. If not found by COM, checks CabinetWClass windows by title.
       If found, brings that window to foreground.
    3. If not open anywhere:
       - If reuse_existing is True and any Explorer window is open, navigates that window.
       - Otherwise opens it in Windows Explorer (os.startfile).
    Returns a status string indicating the action performed.
    """
    if not os.path.exists(target_path):
        # Even if path doesn't exist locally (e.g. offline drive), try to open via startfile
        pass

    # Step 1: COM search
    matched_w, fallback_w, inspected_count = find_explorer_window_by_path(target_path)
    if matched_w is not None:
        try:
            hwnd = getattr(matched_w, "HWND", None)
            if hwnd:
                bring_window_to_foreground(hwnd)
                return "focused_existing_com"
        except Exception as e:
            print(f"[explorer_mgr] Failed to focus COM matched window: {e}")

    # Step 2: Fallback window title search ONLY if COM saw 0 windows (avoid false leaf-name collisions)
    if inspected_count == 0:
        cabinet_hwnd = find_cabinet_window_by_title(target_path)
        if cabinet_hwnd:
            bring_window_to_foreground(cabinet_hwnd)
            return "focused_existing_title"

    # Step 3: Not open yet. Should we reuse an open Explorer window to navigate?
    if reuse_existing and fallback_w is not None:
        try:
            fallback_w.Navigate2(os.path.abspath(target_path))
            hwnd = getattr(fallback_w, "HWND", None)
            if hwnd:
                bring_window_to_foreground(hwnd)
            return "navigated_existing"
        except Exception as e:
            print(f"[explorer_mgr] Failed to navigate existing window: {e}")

    # Step 4: Open in explorer and allow it to take foreground
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass
    try:
        os.startfile(os.path.abspath(target_path))
        return "opened_new"
    except Exception as e:
        print(f"[explorer_mgr] os.startfile failed: {e}")
        try:
            subprocess.Popen(["explorer.exe", os.path.abspath(target_path)])
            return "opened_via_subprocess"
        except Exception as ex:
            return f"error: {ex}"


def open_folder_in_new_window(target_path):
    """Forces opening in a separate new Explorer window."""
    try:
        subprocess.Popen(["explorer.exe", f"/separate,{os.path.abspath(target_path)}"])
        return True
    except Exception:
        try:
            os.startfile(os.path.abspath(target_path))
            return True
        except Exception:
            return False


def open_folder_in_terminal(target_path):
    """Opens Windows Terminal or PowerShell at target directory."""
    folder = target_path if os.path.isdir(target_path) else os.path.dirname(target_path)
    try:
        # Try Windows Terminal 'wt' first
        subprocess.Popen(["wt.exe", "-d", folder])
        return True
    except Exception:
        pass

    try:
        # Fallback to powershell
        subprocess.Popen(["powershell.exe", "-NoExit", "-Command", f"Set-Location -LiteralPath '{folder}'"])
        return True
    except Exception:
        pass

    try:
        # Fallback to cmd
        subprocess.Popen(["cmd.exe", "/K", f"cd /d \"{folder}\""])
        return True
    except Exception:
        return False
