"""
config_mgr.py - Configuration and persistence manager for PinDock.
Saves and loads all docks, pinned items, window positions, layouts, and settings.
"""

import os
import sys
import json
import uuid
import copy


def get_app_data_dir():
    """Returns a persistent writable directory (handles PyInstaller --onefile temp _MEI)."""
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "PinDock")
    return os.path.dirname(os.path.abspath(__file__))


CONFIG_PATH = os.path.join(get_app_data_dir(), "data", "config.json")
PRESETS_PATH = os.path.join(get_app_data_dir(), "data", "presets.json")


DEFAULT_DOCK_CONFIG = {
    "id": "",
    "title": "PinDock",
    "orientation": "horizontal",  # 'horizontal' or 'vertical'
    "always_on_top": True,
    "auto_expand": True,
    "icon_size": 44,
    "theme": "dark_slate",
    "opacity": 0.94,
    "pos_x": 100,
    "pos_y": 100,
    "width": 320,
    "height": 110,
    "reuse_explorer": False,  # If True, navigates active Explorer window when folder isn't open yet
    "font_bold": False,
    "font_shadow": False,
    "font_color": "",  # Empty string = auto (opposite of theme)
    "items": []
}

THEMES = {
    "dark_slate": {
        "label": "Dark Slate (Default)",
        "bg": (24, 24, 30),
        "drag_bg": (35, 45, 65),
        "border": "rgba(255, 255, 255, 0.24)",
        "accent": "#3b82f6",
        "accent_rgba": "rgba(59, 130, 246, 0.35)",
        "text": "#e2e2ec",
        "muted": "#b0b0c0",
        "hover_bg": "rgba(255, 255, 255, 0.16)",
        "hover_border": "rgba(255, 255, 255, 0.30)",
        "grip": (255, 255, 255, 70),
        "scroll": "rgba(255, 255, 255, 0.28)",
        "scroll_hover": "rgba(255, 255, 255, 0.50)",
    },
    "midnight_blue": {
        "label": "Midnight Blue",
        "bg": (15, 23, 42),
        "drag_bg": (30, 58, 138),
        "border": "rgba(96, 165, 250, 0.35)",
        "accent": "#60a5fa",
        "accent_rgba": "rgba(96, 165, 250, 0.32)",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "hover_bg": "rgba(96, 165, 250, 0.20)",
        "hover_border": "rgba(96, 165, 250, 0.45)",
        "grip": (147, 197, 253, 85),
        "scroll": "rgba(147, 197, 253, 0.30)",
        "scroll_hover": "rgba(147, 197, 253, 0.55)",
    },
    "obsidian": {
        "label": "Obsidian Black",
        "bg": (8, 8, 12),
        "drag_bg": (24, 24, 36),
        "border": "rgba(255, 255, 255, 0.18)",
        "accent": "#a855f7",
        "accent_rgba": "rgba(168, 85, 247, 0.32)",
        "text": "#f4f4f5",
        "muted": "#a1a1aa",
        "hover_bg": "rgba(255, 255, 255, 0.14)",
        "hover_border": "rgba(255, 255, 255, 0.28)",
        "grip": (255, 255, 255, 65),
        "scroll": "rgba(255, 255, 255, 0.24)",
        "scroll_hover": "rgba(255, 255, 255, 0.45)",
    },
    "nord_frost": {
        "label": "Nord Frost",
        "bg": (46, 52, 64),
        "drag_bg": (59, 66, 82),
        "border": "rgba(136, 192, 208, 0.35)",
        "accent": "#88c0d0",
        "accent_rgba": "rgba(136, 192, 208, 0.30)",
        "text": "#eceff4",
        "muted": "#d8dee9",
        "hover_bg": "rgba(136, 192, 208, 0.18)",
        "hover_border": "rgba(136, 192, 208, 0.42)",
        "grip": (136, 192, 208, 85),
        "scroll": "rgba(216, 222, 233, 0.30)",
        "scroll_hover": "rgba(216, 222, 233, 0.55)",
    },
    "emerald_night": {
        "label": "Emerald Night",
        "bg": (11, 25, 20),
        "drag_bg": (16, 48, 36),
        "border": "rgba(16, 185, 129, 0.35)",
        "accent": "#10b981",
        "accent_rgba": "rgba(16, 185, 129, 0.30)",
        "text": "#ecfdf5",
        "muted": "#a7f3d0",
        "hover_bg": "rgba(16, 185, 129, 0.18)",
        "hover_border": "rgba(16, 185, 129, 0.45)",
        "grip": (110, 231, 183, 85),
        "scroll": "rgba(110, 231, 183, 0.30)",
        "scroll_hover": "rgba(110, 231, 183, 0.55)",
    },
    "warm_charcoal": {
        "label": "Warm Charcoal",
        "bg": (28, 25, 23),
        "drag_bg": (45, 38, 32),
        "border": "rgba(245, 158, 11, 0.32)",
        "accent": "#f59e0b",
        "accent_rgba": "rgba(245, 158, 11, 0.30)",
        "text": "#fafaf9",
        "muted": "#d6d3d1",
        "hover_bg": "rgba(245, 158, 11, 0.16)",
        "hover_border": "rgba(245, 158, 11, 0.40)",
        "grip": (252, 211, 77, 80),
        "scroll": "rgba(214, 211, 209, 0.28)",
        "scroll_hover": "rgba(214, 211, 209, 0.50)",
    },
    "light_glass": {
        "label": "Light Frosted",
        "bg": (244, 244, 248),
        "drag_bg": (219, 234, 254),
        "border": "rgba(15, 23, 42, 0.24)",
        "accent": "#2563eb",
        "accent_rgba": "rgba(37, 99, 235, 0.22)",
        "text": "#18181b",
        "muted": "#52525b",
        "hover_bg": "rgba(15, 23, 42, 0.10)",
        "hover_border": "rgba(15, 23, 42, 0.28)",
        "grip": (24, 24, 27, 85),
        "scroll": "rgba(24, 24, 27, 0.25)",
        "scroll_hover": "rgba(24, 24, 27, 0.45)",
    },
    "macos_glass_dark": {
        "label": "macOS Glass (Dark)",
        "bg": (18, 22, 34),
        "drag_bg": (44, 58, 86),
        "bg_alpha_scale": 0.48,
        "border": "rgba(255, 255, 255, 0.30)",
        "accent": "#60a5fa",
        "accent_rgba": "rgba(96, 165, 250, 0.32)",
        "text": "#f8fafc",
        "muted": "#cbd5e1",
        "hover_bg": "rgba(255, 255, 255, 0.20)",
        "hover_border": "rgba(255, 255, 255, 0.48)",
        "grip": (255, 255, 255, 85),
        "scroll": "rgba(255, 255, 255, 0.32)",
        "scroll_hover": "rgba(255, 255, 255, 0.55)",
        "radius": 14,
        "bevel": True,
        "glass_icons": True,
        "is_light": False,
        "spotlight": (255, 255, 255, 52),
    },
    "macos_glass_light": {
        "label": "macOS Glass (Light)",
        "bg": (220, 234, 252),
        "drag_bg": (195, 218, 252),
        "bg_alpha_scale": 0.36,
        "border": "rgba(255, 255, 255, 0.78)",
        "accent": "#007AFF",
        "accent_rgba": "rgba(0, 122, 255, 0.22)",
        "text": "#0f172a",
        "muted": "#475569",
        "hover_bg": "rgba(255, 255, 255, 0.55)",
        "hover_border": "rgba(255, 255, 255, 0.90)",
        "grip": (30, 41, 59, 85),
        "scroll": "rgba(15, 23, 42, 0.25)",
        "scroll_hover": "rgba(15, 23, 42, 0.45)",
        "radius": 14,
        "bevel": True,
        "glass_icons": True,
        "is_light": True,
        "spotlight": (255, 255, 255, 130),
    },
}

OPACITY_OPTIONS = [
    ("Solid (100%)", 1.0),
    ("Frosted (94%)", 0.94),
    ("Translucent (80%)", 0.80),
    ("Ghost (65%)", 0.65),
    ("Mist (45%)", 0.45),
    ("Sheer (25%)", 0.25),
    ("Ultra Sheer (12%)", 0.12),
    ("Clear (0%)", 0.0),
]


def get_theme(theme_key):
    """Returns theme configuration dict with fallback to dark_slate."""
    return THEMES.get(theme_key, THEMES["dark_slate"])


def get_default_font_color(theme_cfg):
    """Returns default label font color opposite to the theme brightness."""
    return "#000000" if theme_cfg.get("is_light", False) else "#ffffff"

DEFAULT_APP_CONFIG = {
    "version": "1.0",
    "theme": "dark",
    "docks": []
}


def load_config():
    """Loads configuration from JSON file or initializes defaults."""
    if not os.path.exists(CONFIG_PATH):
        cfg = copy.deepcopy(DEFAULT_APP_CONFIG)
        # Create initial default dock
        initial_dock = copy.deepcopy(DEFAULT_DOCK_CONFIG)
        initial_dock["id"] = str(uuid.uuid4())
        cfg["docks"].append(initial_dock)
        save_config(cfg)
        return cfg

    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            if not isinstance(cfg.get("docks"), list) or len(cfg["docks"]) == 0:
                initial_dock = copy.deepcopy(DEFAULT_DOCK_CONFIG)
                initial_dock["id"] = str(uuid.uuid4())
                cfg["docks"] = [initial_dock]
            return cfg
    except Exception as e:
        print(f"[config_mgr] Error reading config: {e}. Falling back to default.")
        cfg = copy.deepcopy(DEFAULT_APP_CONFIG)
        initial_dock = copy.deepcopy(DEFAULT_DOCK_CONFIG)
        initial_dock["id"] = str(uuid.uuid4())
        cfg["docks"].append(initial_dock)
        return cfg


def save_config(config_data):
    """Saves configuration safely with atomic write."""
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        temp_path = CONFIG_PATH + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(config_data, f, indent=2, ensure_ascii=False)
        if os.path.exists(CONFIG_PATH):
            os.replace(temp_path, CONFIG_PATH)
        else:
            os.rename(temp_path, CONFIG_PATH)
        return True
    except Exception as e:
        print(f"[config_mgr] Error writing config: {e}")
        return False


def load_presets():
    """Loads named dock & workspace presets from presets.json."""
    if not os.path.exists(PRESETS_PATH):
        return {"presets": []}
    try:
        with open(PRESETS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("presets"), list):
                return data
    except Exception as e:
        print(f"[config_mgr] Error reading presets: {e}")
    return {"presets": []}


def save_presets(presets_data):
    """Saves presets.json safely with atomic write."""
    try:
        os.makedirs(os.path.dirname(PRESETS_PATH), exist_ok=True)
        temp_path = PRESETS_PATH + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(presets_data, f, indent=2, ensure_ascii=False)
        if os.path.exists(PRESETS_PATH):
            os.replace(temp_path, PRESETS_PATH)
        else:
            os.rename(temp_path, PRESETS_PATH)
        return True
    except Exception as e:
        print(f"[config_mgr] Error writing presets: {e}")
        return False


def save_dock_as_preset(name, dock_config):
    """Saves a single dock's configuration & items as a reusable named preset."""
    data = load_presets()
    clean_dock = copy.deepcopy(dock_config)
    clean_dock["id"] = ""
    preset = {
        "id": str(uuid.uuid4()),
        "name": name.strip(),
        "kind": "dock",
        "docks": [clean_dock],
    }
    # Overwrite existing preset with same name (case-insensitive) if present
    presets = [p for p in data["presets"] if p.get("name", "").lower() != preset["name"].lower()]
    presets.append(preset)
    data["presets"] = presets
    save_presets(data)
    return preset


def save_workspace_as_preset(name, docks_list):
    """Saves all open docks together as a reusable workspace preset."""
    data = load_presets()
    clean_docks = []
    for d in docks_list:
        cd = copy.deepcopy(d)
        cd["id"] = ""
        clean_docks.append(cd)
    preset = {
        "id": str(uuid.uuid4()),
        "name": name.strip(),
        "kind": "workspace",
        "docks": clean_docks,
    }
    presets = [p for p in data["presets"] if p.get("name", "").lower() != preset["name"].lower()]
    presets.append(preset)
    data["presets"] = presets
    save_presets(data)
    return preset


def delete_preset_by_id(preset_id):
    """Deletes a saved preset by id."""
    data = load_presets()
    data["presets"] = [p for p in data["presets"] if p.get("id") != preset_id]
    return save_presets(data)
