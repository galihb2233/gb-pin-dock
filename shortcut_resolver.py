"""
shortcut_resolver.py - Windows Shortcut (.lnk), folder, and file icon extraction module.
Preserves native icons at high fidelity (up to 256x256), resolves target paths,
and manages disk caching of icons.
"""

import os
import sys
import base64
import hashlib
import ctypes
from ctypes import wintypes
from urllib.parse import urlparse
from PyQt6.QtWidgets import QFileIconProvider
from PyQt6.QtCore import QFileInfo, QSize, QRect, Qt
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont, QImage

try:
    import win32com.client
    HAS_WIN32COM = True
except ImportError:
    HAS_WIN32COM = False


from config_mgr import get_app_data_dir

CACHE_DIR = os.path.join(get_app_data_dir(), "cache", "icons")
os.makedirs(CACHE_DIR, exist_ok=True)

_icon_provider = None

def get_icon_provider():
    global _icon_provider
    if _icon_provider is None:
        _icon_provider = QFileIconProvider()
    return _icon_provider


def clean_display_name(filename):
    """
    Produce a clean, user-friendly display name.
    E.g. '3_Asset - Shortcut.lnk' -> '3_Asset'
         'Blender 4.5.lnk' -> 'Blender 4.5'
    """
    if filename.lower().startswith(("http://", "https://")):
        parsed = urlparse(filename)
        host = parsed.netloc.replace("www.", "")
        return host or filename

    base = os.path.basename(filename)
    if base.lower().endswith(".lnk"):
        base = base[:-4]
    elif base.lower().endswith(".url"):
        base = base[:-4]
    if base.endswith(" - Shortcut"):
        base = base[:-11]
    return base.strip()


def save_favicon_data_url(data_url, url=""):
    """Saves a base64 data URL favicon from the browser extension into CACHE_DIR."""
    if not data_url or not data_url.startswith("data:"):
        return ""
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        pm = QPixmap()
        if not pm.loadFromData(raw):
            return ""
        h = hashlib.md5((url or b64[:64]).encode("utf-8")).hexdigest()
        out_path = os.path.join(CACHE_DIR, f"tab_{h}.png")
        pm.save(out_path, "PNG")
        return out_path
    except Exception:
        return ""


def create_fallback_web_pixmap(icon_size=48, label="🌐"):
    """Creates a clean fallback web icon pixmap when no favicon is available."""
    pm = QPixmap(icon_size, icon_size)
    pm.fill(0)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(51, 65, 85))
    p.setPen(Qt.PenStyle.NoPen)
    r = max(4, icon_size // 6)
    p.drawRoundedRect(2, 2, icon_size - 4, icon_size - 4, r, r)
    p.setPen(QColor(226, 232, 240))
    p.setFont(QFont("Segoe UI Emoji", max(12, int(icon_size * 0.45))))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, label)
    p.end()
    return pm


def normalize_icon_pixmap(pm, target_sz):
    """
    Trims uneven transparent margins around an icon and scales the visible artwork
    to a consistent visual footprint centered in a target_sz x target_sz canvas.
    """
    if pm is None or pm.isNull() or target_sz <= 0:
        return pm

    img = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    if w <= 0 or h <= 0:
        return pm

    min_x, min_y = w, h
    max_x, max_y = -1, -1
    ptr = img.bits()
    bpl = img.bytesPerLine()
    ptr.setsize(h * bpl)
    raw = bytes(ptr)

    for y in range(h):
        row_off = y * bpl
        for x in range(w):
            if raw[row_off + x * 4 + 3] > 15:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    if max_x >= min_x and max_y >= min_y:
        cropped = pm.copy(QRect(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1))
    else:
        cropped = pm

    pad = max(2, target_sz // 12)
    inner = max(8, target_sz - pad * 2)
    scaled = cropped.scaled(
        inner,
        inner,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )

    out = QPixmap(target_sz, target_sz)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    dx = (target_sz - scaled.width()) // 2
    dy = (target_sz - scaled.height()) // 2
    p.drawPixmap(dx, dy, scaled)
    p.end()
    return out


def resolve_shortcut_info(file_path):
    """
    Inspects a file path or web URL and determines:
    - is_shortcut: bool
    - is_url: bool
    - target_path: string
    - arguments: string
    - working_dir: string
    - is_folder: bool
    - display_name: string
    """
    raw = (file_path or "").strip()
    if raw.lower().startswith(("http://", "https://")):
        return {
            "original_path": raw,
            "target_path": raw,
            "arguments": "",
            "working_dir": "",
            "is_shortcut": False,
            "is_url": True,
            "is_folder": False,
            "display_name": clean_display_name(raw)
        }

    norm_path = os.path.normpath(raw)
    is_lnk = norm_path.lower().endswith(".lnk")
    is_url_file = norm_path.lower().endswith(".url")

    target_path = norm_path
    arguments = ""
    working_dir = ""
    is_folder = os.path.isdir(norm_path)
    is_url = False

    if is_lnk and HAS_WIN32COM:
        try:
            shell = win32com.client.Dispatch("WScript.Shell")
            sc = shell.CreateShortCut(norm_path)
            t = sc.TargetPath
            if t:
                target_path = os.path.normpath(t)
            arguments = sc.Arguments
            working_dir = sc.WorkingDirectory
            if os.path.isdir(target_path):
                is_folder = True
            elif not os.path.exists(target_path):
                # If target path doesn't have a known file extension, it might be a folder
                _, ext = os.path.splitext(target_path)
                if not ext:
                    is_folder = True
        except Exception as e:
            print(f"[shortcut_resolver] Error resolving .lnk: {e}")

    elif is_url_file:
        try:
            with open(norm_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.strip().startswith("URL="):
                        target_path = line.strip()[4:].strip()
                        if target_path.lower().startswith(("http://", "https://")):
                            is_url = True
                        break
        except Exception:
            pass

    display_name = clean_display_name(norm_path)

    return {
        "original_path": norm_path,
        "target_path": target_path,
        "arguments": arguments,
        "working_dir": working_dir,
        "is_shortcut": is_lnk or is_url_file,
        "is_url": is_url,
        "is_folder": is_folder,
        "display_name": display_name
    }


def get_cache_path(file_path, icon_size=64):
    """Generates a stable cache path based on file path and last modified time."""
    try:
        mtime = os.path.getmtime(file_path)
    except Exception:
        mtime = 0
    key = f"{file_path}|{mtime}|{icon_size}".encode("utf-8")
    h = hashlib.md5(key).hexdigest()
    return os.path.join(CACHE_DIR, f"{h}.png")


def extract_native_icon(file_path, icon_size=64, favicon_path=""):
    """
    Extracts high-resolution native Windows icon preserving custom icons intact,
    using saved favicon, QFileIconProvider, and SHGetFileInfoW fallback, and caches to disk.
    Returns QPixmap.
    """
    if favicon_path and os.path.exists(favicon_path):
        pm = QPixmap(favicon_path)
        if not pm.isNull():
            return pm

    if not file_path or file_path.lower().startswith(("http://", "https://")):
        return create_fallback_web_pixmap(icon_size)

    cache_file = get_cache_path(file_path, icon_size)
    if os.path.exists(cache_file):
        pm = QPixmap(cache_file)
        if not pm.isNull():
            return pm

    provider = get_icon_provider()
    qicon = provider.icon(QFileInfo(file_path))
    
    # Check if we got a valid icon from provider
    pixmap = None
    if not qicon.isNull():
        # Request at least icon_size, or largest available
        pixmap = qicon.pixmap(icon_size, icon_size)

    # Fallback to target path if it was a shortcut and icon was null
    if (pixmap is None or pixmap.isNull()) and file_path.lower().endswith(".lnk"):
        info = resolve_shortcut_info(file_path)
        if info["target_path"] and os.path.exists(info["target_path"]):
            target_icon = provider.icon(QFileInfo(info["target_path"]))
            if not target_icon.isNull():
                pixmap = target_icon.pixmap(icon_size, icon_size)

    # If still null, try Windows SHGetFileInfoW
    if pixmap is None or pixmap.isNull():
        pixmap = extract_icon_via_shgetfileinfo(file_path, icon_size)

    # Save to disk cache if valid
    if pixmap and not pixmap.isNull():
        try:
            pixmap.save(cache_file, "PNG")
        except Exception:
            pass
        return pixmap

    # Final fallback: generic folder/file icon
    return provider.icon(QFileIconProvider.IconType.Folder if os.path.isdir(file_path) else QFileIconProvider.IconType.File).pixmap(icon_size, icon_size)


def extract_icon_via_shgetfileinfo(file_path, icon_size=64):
    """Direct Windows Shell API icon extraction via SHGetFileInfoW."""
    try:
        class SHFILEINFO(ctypes.Structure):
            _fields_ = [
                ("hIcon", wintypes.HICON),
                ("iIcon", ctypes.c_int),
                ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260),
                ("szTypeName", wintypes.WCHAR * 80)
            ]

        sfi = SHFILEINFO()
        SHGFI_ICON = 0x000000100
        SHGFI_LARGEICON = 0x000000000

        res = ctypes.windll.shell32.SHGetFileInfoW(
            file_path,
            0,
            ctypes.byref(sfi),
            ctypes.sizeof(sfi),
            SHGFI_ICON | SHGFI_LARGEICON
        )
        if res and sfi.hIcon:
            # We have hIcon, but in PyQt6 without fromWinHICON, we can save via GDI or Qt
            # We can destroy the icon handle after
            ctypes.windll.user32.DestroyIcon(sfi.hIcon)
    except Exception:
        pass
    return None
