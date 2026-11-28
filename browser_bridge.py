"""
browser_bridge.py - Local HTTP + WebSocket bridge and browser controller for PinDock.
Allows Edge, Chrome, Brave (via the PinDock Browser Bridge extension) to:
- Pin active browser tabs (with exact URL, title, favicon, and browser identity)
- Focus an already-open tab in that specific browser without opening duplicates
- Fall back to launching the specific browser executable if not open / no extension
"""

import os
import sys
import json
import time
import uuid
import base64
import struct
import socket
import hashlib
import winreg
import subprocess
import threading
from urllib.parse import urlparse

from PyQt6.QtCore import QObject, pyqtSignal

from explorer_mgr import bring_window_to_foreground

try:
    import win32gui
    import win32process
    import psutil
    HAS_WIN_PROCESS = True
except ImportError:
    HAS_WIN_PROCESS = False


BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 47821
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


BROWSER_META = {
    "edge": {
        "label": "Microsoft Edge",
        "exe_names": ["msedge.exe"],
        "badge_color": "#0078D4",
        "badge_text": "E",
    },
    "chrome": {
        "label": "Google Chrome",
        "exe_names": ["chrome.exe"],
        "badge_color": "#EA4335",
        "badge_text": "C",
    },
    "brave": {
        "label": "Brave",
        "exe_names": ["brave.exe"],
        "badge_color": "#FB542B",
        "badge_text": "B",
    },
    "default": {
        "label": "Default Browser",
        "exe_names": [],
        "badge_color": "#64748B",
        "badge_text": "W",
    },
}


def find_browser_exe(browser_key):
    """Finds the full path to the requested browser executable on Windows."""
    key = (browser_key or "default").lower()
    if key not in BROWSER_META or key == "default":
        return None

    candidates = {
        "edge": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
        "chrome": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        ],
        "brave": [
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ],
    }

    for p in candidates.get(key, []):
        if p and os.path.exists(p):
            return p

    for exe_name in BROWSER_META[key]["exe_names"]:
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val and os.path.exists(val):
                        return val
            except Exception:
                pass
    return None


def bring_browser_window_to_front(browser_key, title_hint=""):
    """
    Finds the visible window for the target browser (matching title_hint if available)
    and brings it to the foreground.
    """
    if not HAS_WIN_PROCESS:
        return False

    exe_names = [e.lower() for e in BROWSER_META.get(browser_key, {}).get("exe_names", [])]
    if not exe_names:
        return False

    hint = (title_hint or "").strip().lower()
    exact_matches = []
    browser_matches = []

    def enum_cb(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            cls = win32gui.GetClassName(hwnd)
            if not cls.startswith("Chrome_WidgetWin_"):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title:
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            try:
                proc_name = psutil.Process(pid).name().lower()
            except Exception:
                return True
            if proc_name in exe_names:
                if hint and hint in title.lower():
                    exact_matches.append(hwnd)
                else:
                    browser_matches.append(hwnd)
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(enum_cb, 0)
    except Exception:
        return False

    target_hwnd = exact_matches[0] if exact_matches else (browser_matches[0] if browser_matches else None)
    if target_hwnd:
        bring_window_to_foreground(target_hwnd)
        return True
    return False


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket closed")
        buf.extend(chunk)
    return bytes(buf)


def _ws_read_frame(sock):
    """Reads a single RFC 6455 WebSocket frame. Returns (opcode, payload_bytes)."""
    header = _recv_exact(sock, 2)
    b1, b2 = header[0], header[1]
    opcode = b1 & 0x0F
    masked = (b2 & 0x80) != 0
    length = b2 & 0x7F

    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]

    if length > 10 * 1024 * 1024:
        raise ValueError("WebSocket frame too large")

    mask_key = _recv_exact(sock, 4) if masked else None
    payload = _recv_exact(sock, length) if length > 0 else b""

    if masked and payload:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

    return opcode, payload


def _ws_build_frame(opcode, data_bytes):
    """Builds an unmasked server-to-client RFC 6455 WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(data_bytes)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + data_bytes


class BrowserClient:
    """Represents a connected browser extension WebSocket session."""

    def __init__(self, sock, browser="chrome", browser_name="Google Chrome", instance_id=""):
        self.sock = sock
        self.browser = browser
        self.browser_name = browser_name
        self.instance_id = instance_id or str(uuid.uuid4())
        self.send_lock = threading.Lock()
        self.last_seen = time.time()
        self.alive = True

    def send_json(self, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        frame = _ws_build_frame(0x1, raw)
        with self.send_lock:
            self.sock.sendall(frame)

    def send_pong(self, data=b""):
        frame = _ws_build_frame(0xA, data)
        with self.send_lock:
            self.sock.sendall(frame)


class BrowserBridgeServer(QObject):
    """
    Runs a local HTTP + WebSocket server on 127.0.0.1:47821 to communicate with
    the PinDock Browser Bridge extension installed in Edge/Chrome/Brave.
    """
    pin_tab_requested = pyqtSignal(dict)
    clients_changed = pyqtSignal()

    def __init__(self, dock_list_provider=None, parent=None):
        super().__init__(parent)
        self.dock_list_provider = dock_list_provider
        self._server_sock = None
        self._running = False
        self._thread = None
        self._clients = {}  # key: instance_id -> BrowserClient
        self._clients_lock = threading.Lock()
        self._pending_requests = {}  # request_id -> {"event": Event, "result": dict}
        self._pending_lock = threading.Lock()

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        try:
            if self._server_sock:
                self._server_sock.close()
        except Exception:
            pass
        with self._clients_lock:
            for c in list(self._clients.values()):
                try:
                    c.sock.close()
                except Exception:
                    pass
            self._clients.clear()

    def get_connected_browsers(self):
        with self._clients_lock:
            return [
                {
                    "browser": c.browser,
                    "browser_name": c.browser_name,
                    "instance_id": c.instance_id,
                }
                for c in self._clients.values()
                if c.alive
            ]

    def _serve_loop(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((BRIDGE_HOST, BRIDGE_PORT))
            sock.listen(16)
            sock.settimeout(1.0)
            self._server_sock = sock
            print(f"[browser_bridge] Listening on {BRIDGE_HOST}:{BRIDGE_PORT}")
        except Exception as e:
            print(f"[browser_bridge] Failed to bind {BRIDGE_HOST}:{BRIDGE_PORT}: {e}")
            self._running = False
            return

        while self._running:
            try:
                client_sock, _ = sock.accept()
                t = threading.Thread(target=self._handle_connection, args=(client_sock,), daemon=True)
                t.start()
            except socket.timeout:
                continue
            except Exception:
                if not self._running:
                    break

    def _read_http_request(self, sock):
        sock.settimeout(5.0)
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                return None, None, b""
            buf.extend(chunk)
            if len(buf) > 65536:
                raise ValueError("HTTP header too large")

        header_end = buf.index(b"\r\n\r\n")
        header_bytes = bytes(buf[:header_end])
        rest = bytes(buf[header_end + 4:])

        lines = header_bytes.decode("utf-8", errors="ignore").split("\r\n")
        if not lines:
            return None, None, b""
        request_line = lines[0]
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        content_len = int(headers.get("content-length", "0") or "0")
        body = bytearray(rest)
        while len(body) < content_len:
            chunk = sock.recv(min(65536, content_len - len(body)))
            if not chunk:
                break
            body.extend(chunk)

        return request_line, headers, bytes(body[:content_len]) if content_len > 0 else b""

    def _send_http_json(self, sock, status_code, status_text, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = (
            f"HTTP/1.1 {status_code} {status_text}\r\n"
            "Content-Type: application/json; charset=utf-8\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
            "Access-Control-Allow-Headers: Content-Type\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("utf-8")
        sock.sendall(headers + body)

    def _handle_connection(self, client_sock):
        ws_client = None
        try:
            req_line, headers, body = self._read_http_request(client_sock)
            if not req_line:
                client_sock.close()
                return

            parts = req_line.split(" ")
            method = parts[0].upper() if len(parts) >= 1 else "GET"
            path = parts[1].split("?")[0] if len(parts) >= 2 else "/"

            # WebSocket upgrade check
            if headers.get("upgrade", "").lower() == "websocket" and "sec-websocket-key" in headers:
                ws_key = headers["sec-websocket-key"]
                accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("utf-8")).digest()).decode("ascii")
                resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode("utf-8")
                client_sock.sendall(resp)
                client_sock.settimeout(60.0)

                ws_client = BrowserClient(client_sock)
                self._ws_loop(ws_client)
                return

            # Standard HTTP endpoints
            if method == "OPTIONS":
                self._send_http_json(client_sock, 200, "OK", {"ok": True})
            elif method == "GET" and path == "/status":
                docks = self.dock_list_provider() if self.dock_list_provider else []
                self._send_http_json(client_sock, 200, "OK", {
                    "ok": True,
                    "app": "PinDock",
                    "docks": docks,
                    "browsers": self.get_connected_browsers(),
                })
            elif method == "POST" and path == "/pin":
                data = json.loads(body.decode("utf-8") or "{}")
                if data.get("url"):
                    self.pin_tab_requested.emit(data)
                    self._send_http_json(client_sock, 200, "OK", {"ok": True})
                else:
                    self._send_http_json(client_sock, 400, "Bad Request", {"ok": False, "error": "Missing url"})
            else:
                self._send_http_json(client_sock, 404, "Not Found", {"ok": False})

            client_sock.close()
        except Exception:
            try:
                client_sock.close()
            except Exception:
                pass
        finally:
            if ws_client is not None:
                ws_client.alive = False
                with self._clients_lock:
                    existing = self._clients.get(ws_client.instance_id)
                    if existing is ws_client:
                        del self._clients[ws_client.instance_id]
                self.clients_changed.emit()

    def _ws_loop(self, client):
        while self._running and client.alive:
            try:
                opcode, payload = _ws_read_frame(client.sock)
            except socket.timeout:
                # Keep waiting unless connection dead
                continue
            except Exception:
                break

            client.last_seen = time.time()

            if opcode == 0x8:  # Close
                break
            elif opcode == 0x9:  # Ping
                client.send_pong(payload)
                continue
            elif opcode == 0xA:  # Pong
                continue
            elif opcode == 0x1:  # Text JSON message
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue

                mtype = msg.get("type")
                if mtype == "register":
                    client.browser = (msg.get("browser") or "chrome").lower()
                    client.browser_name = msg.get("browserName") or BROWSER_META.get(client.browser, {}).get("label", "Browser")
                    client.instance_id = msg.get("instanceId") or client.instance_id
                    with self._clients_lock:
                        self._clients[client.instance_id] = client
                    self.clients_changed.emit()
                    client.send_json({"type": "registered", "ok": True})

                elif mtype == "ping":
                    client.send_json({"type": "pong"})

                elif mtype == "pin_tab":
                    if msg.get("url"):
                        self.pin_tab_requested.emit(msg)
                        client.send_json({"type": "pin_ack", "ok": True, "requestId": msg.get("requestId")})

                elif mtype == "focus_result":
                    req_id = msg.get("requestId")
                    if req_id:
                        with self._pending_lock:
                            entry = self._pending_requests.get(req_id)
                            if entry:
                                entry["result"] = msg
                                entry["event"].set()

    def _select_client(self, browser_key, instance_id=None):
        key = (browser_key or "").lower()
        with self._clients_lock:
            if instance_id and instance_id in self._clients and self._clients[instance_id].alive:
                return self._clients[instance_id]
            # Find any active client matching the requested browser
            matches = [c for c in self._clients.values() if c.alive and c.browser == key]
            if matches:
                # Pick most recently active
                matches.sort(key=lambda c: c.last_seen, reverse=True)
                return matches[0]
        return None

    def focus_or_open_tab(self, url, browser="default", instance_id=None, match_mode="smart", force_new=False):
        """
        Switches to an already-open tab in the specified browser via the extension bridge,
        or opens it in that exact browser executable if the extension is not connected.
        """
        browser_key = (browser or "default").lower()
        client = self._select_client(browser_key, instance_id=instance_id)

        if client is not None:
            req_id = str(uuid.uuid4())
            wait_evt = threading.Event()
            with self._pending_lock:
                self._pending_requests[req_id] = {"event": wait_evt, "result": None}

            try:
                client.send_json({
                    "type": "focus_or_open",
                    "requestId": req_id,
                    "url": url,
                    "matchMode": match_mode,
                    "forceNew": force_new,
                })
                if wait_evt.wait(timeout=1.5):
                    with self._pending_lock:
                        result = self._pending_requests.pop(req_id, {}).get("result") or {}
                    if result.get("ok"):
                        win_title = result.get("windowTitle") or ""
                        bring_browser_window_to_front(browser_key, title_hint=win_title)
                        return f"extension_{result.get('action', 'ok')}"
            except Exception as e:
                print(f"[browser_bridge] WebSocket focus_or_open failed: {e}")
            finally:
                with self._pending_lock:
                    self._pending_requests.pop(req_id, None)

        # Fallback: launch the specific browser executable directly with the URL
        exe_path = find_browser_exe(browser_key)
        if exe_path:
            try:
                subprocess.Popen([exe_path, url])
                return f"launched_{browser_key}_exe"
            except Exception as e:
                print(f"[browser_bridge] Failed to launch {exe_path}: {e}")

        # Final fallback: system default browser
        try:
            os.startfile(url)
            return "launched_default_browser"
        except Exception as e:
            return f"error: {e}"
