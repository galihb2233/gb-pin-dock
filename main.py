"""
main.py - PinDock Application Entry Point & Multi-Window Manager.
Manages all floating dock windows, system tray icon, and global settings.
"""

import sys
import os
import uuid
import copy
import ctypes
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtWidgets import (
    QApplication, QSystemTrayIcon, QMenu, QMessageBox,
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QInputDialog
)
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont, QAction

from config_mgr import (
    load_config, save_config, DEFAULT_DOCK_CONFIG,
    load_presets, save_dock_as_preset, save_workspace_as_preset, delete_preset_by_id,
    THEMES, OPACITY_OPTIONS
)
from dock_window import DockWindow
from browser_bridge import BrowserBridgeServer


# Allow Drag & Drop across integrity levels (UIPI) on Windows
try:
    user32 = ctypes.windll.user32
    for msg in [0x0233, 0x004A, 0x0049]:  # WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA
        try:
            user32.ChangeWindowMessageFilter(msg, 1)
        except Exception:
            pass
except Exception:
    pass


def create_tray_icon():
    """Generates a modern crisp 64x64 icon for the system tray."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Blue rounded badge
    painter.setBrush(QColor(59, 130, 246))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    # Pin / folder emoji or symbol
    painter.setPen(QColor(255, 255, 255))
    font = QFont("Segoe UI Emoji", 26)
    painter.setFont(font)
    painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "📌")
    painter.end()
    return QIcon(pm)


class DockWindowManager:
    """Manages all active DockWindow instances and persists configurations."""

    def __init__(self, app):
        self.app = app
        self.config = load_config()
        self.dock_windows = {}

        self.bridge = BrowserBridgeServer(dock_list_provider=self.get_docks_summary)
        self.bridge.pin_tab_requested.connect(self.on_pin_tab_requested)
        self.bridge.start()

        self.setup_tray()
        self.launch_docks()

    def get_docks_summary(self):
        return [
            {"id": d.get("id"), "title": d.get("title", "PinDock")}
            for d in self.config.get("docks", [])
        ]

    def on_pin_tab_requested(self, tab_data):
        dock_id = tab_data.get("dockId")
        win = self.dock_windows.get(dock_id) if dock_id else None
        if win is None and self.dock_windows:
            win = next(iter(self.dock_windows.values()))
        if win is None:
            win = self.add_new_dock()
        if win is not None:
            win.add_browser_tab(tab_data)
            win.show()
            win.raise_()

    def get_extension_dir(self):
        candidates = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser_extension"),
            os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "browser_extension"),
            os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "..", "browser_extension")),
            r"D:\Marvel Topics\PinDock\browser_extension",
        ]
        for c in candidates:
            if os.path.isdir(c):
                return c
        return candidates[-1]

    def show_extension_setup(self):
        ext_dir = self.get_extension_dir()
        connected = self.bridge.get_connected_browsers()
        connected_text = (
            ", ".join(f"{b['browser_name']}" for b in connected)
            if connected else "None connected yet"
        )

        dlg = QDialog()
        dlg.setWindowTitle("PinDock Browser Extension Setup")
        dlg.setMinimumWidth(460)
        dlg.setStyleSheet("""
            QDialog { background-color: #18181e; color: #e4e4ee; font-family: 'Segoe UI'; }
            QLabel { color: #d4d4e0; }
            QLineEdit {
                background-color: #22222c; color: #ffffff;
                border: 1px solid #3a3a46; padding: 6px;
            }
            QPushButton {
                background-color: #3b82f6; color: #ffffff;
                border: none; padding: 7px 12px; font-weight: 600;
            }
            QPushButton:hover { background-color: #2563eb; }
        """)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        lbl_status = QLabel(f"<b>Connected Browsers:</b> {connected_text}")
        lay.addWidget(lbl_status)

        lbl_steps = QLabel(
            "<b>One-time Setup (Edge / Chrome / Brave):</b><br>"
            "1. Open <code>edge://extensions</code> or <code>chrome://extensions</code><br>"
            "2. Enable <b>Developer mode</b> (top-right toggle)<br>"
            "3. Click <b>Load unpacked</b> and select this folder:"
        )
        lbl_steps.setWordWrap(True)
        lay.addWidget(lbl_steps)

        path_box = QLineEdit(ext_dir)
        path_box.setReadOnly(True)
        lay.addWidget(path_box)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton("📋 Copy Folder Path")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(ext_dir))
        btn_open = QPushButton("📂 Open Extension Folder")
        btn_open.clicked.connect(lambda: os.startfile(ext_dir) if os.path.exists(ext_dir) else None)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_copy)
        btn_row.addWidget(btn_open)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        dlg.exec()

    def launch_docks(self):
        docks_data = self.config.get("docks", [])
        if not docks_data:
            initial = copy.deepcopy(DEFAULT_DOCK_CONFIG)
            initial["id"] = str(uuid.uuid4())
            docks_data.append(initial)
            self.config["docks"] = docks_data
            save_config(self.config)

        for d_cfg in docks_data:
            self.create_dock_instance(d_cfg)

    def create_dock_instance(self, dock_config):
        dock_id = dock_config.get("id")
        if not dock_id:
            dock_id = str(uuid.uuid4())
            dock_config["id"] = dock_id

        win = DockWindow(dock_config, browser_bridge=self.bridge)
        win.dock_changed.connect(self.save_all)
        win.request_new_dock.connect(self.add_new_dock)
        win.request_close_dock.connect(self.close_dock)
        win.request_extension_setup.connect(self.show_extension_setup)
        win.request_save_dock_preset.connect(self.prompt_save_dock_preset)
        win.request_save_workspace_preset.connect(self.prompt_save_workspace_preset)
        win.request_open_preset.connect(self.open_preset)
        win.request_replace_preset.connect(self.replace_dock_with_preset)
        win.request_delete_preset.connect(self.delete_preset)
        win.request_move_item_across_docks.connect(self.move_item_across_docks)

        self.dock_windows[dock_id] = win
        win.show()
        return win

    def _clone_dock_with_fresh_ids(self, dock_cfg, stagger_idx=0):
        cloned = copy.deepcopy(dock_cfg)
        cloned["id"] = str(uuid.uuid4())
        for it in cloned.get("items", []):
            it["id"] = str(uuid.uuid4())
        if stagger_idx > 0:
            cloned["pos_x"] = cloned.get("pos_x", 100) + stagger_idx * 30
            cloned["pos_y"] = cloned.get("pos_y", 100) + stagger_idx * 30
        return cloned

    def prompt_save_dock_preset(self, dock_config):
        default_name = dock_config.get("title", "My Preset")
        name, ok = QInputDialog.getText(None, "Save Dock Preset", "Preset Name:", text=default_name)
        if ok and name.strip():
            save_dock_as_preset(name.strip(), dock_config)

    def prompt_save_workspace_preset(self):
        name, ok = QInputDialog.getText(None, "Save Workspace Preset", "Workspace Preset Name:", text="Workspace")
        if ok and name.strip():
            save_workspace_as_preset(name.strip(), self.config.get("docks", []))

    def open_preset(self, preset_id, launch_all=False):
        presets = load_presets().get("presets", [])
        target = next((p for p in presets if p.get("id") == preset_id), None)
        if not target:
            return
        for idx, d_cfg in enumerate(target.get("docks", [])):
            new_cfg = self._clone_dock_with_fresh_ids(d_cfg, stagger_idx=idx)
            self.config.setdefault("docks", []).append(new_cfg)
            win = self.create_dock_instance(new_cfg)
            if launch_all:
                win.open_all_items()
        save_config(self.config)

    def replace_dock_with_preset(self, dock_id, preset_id):
        presets = load_presets().get("presets", [])
        target = next((p for p in presets if p.get("id") == preset_id), None)
        win = self.dock_windows.get(dock_id)
        if not target or not win or not target.get("docks"):
            return
        src = copy.deepcopy(target["docks"][0])
        win.dock_config["title"] = src.get("title", win.dock_config.get("title", "PinDock"))
        win.dock_config["orientation"] = src.get("orientation", "horizontal")
        win.dock_config["icon_size"] = src.get("icon_size", 44)
        if "theme" in src:
            win.dock_config["theme"] = src["theme"]
        if "opacity" in src:
            win.dock_config["opacity"] = src["opacity"]
        win.dock_config["items"] = []
        for it in src.get("items", []):
            it_copy = copy.deepcopy(it)
            it_copy["id"] = str(uuid.uuid4())
            win.dock_config["items"].append(it_copy)
        win.title_label.setText(win.dock_config["title"])
        win.btn_orient.setText("↔" if win.dock_config["orientation"] == "horizontal" else "↕")
        win.refresh_items_layout()
        win.apply_theme()
        save_config(self.config)

    def delete_preset(self, preset_id):
        delete_preset_by_id(preset_id)

    def move_item_across_docks(self, src_dock_id, item_id, target_dock_id, target_index):
        src_win = self.dock_windows.get(src_dock_id)
        dst_win = self.dock_windows.get(target_dock_id)
        if not src_win or not dst_win:
            return
        src_items = src_win.dock_config.get("items", [])
        idx = next((i for i, it in enumerate(src_items) if it.get("id") == item_id), -1)
        if idx < 0:
            return
        moved_item = src_items.pop(idx)
        dst_items = dst_win.dock_config.setdefault("items", [])
        target_index = max(0, min(len(dst_items), target_index))
        dst_items.insert(target_index, moved_item)
        src_win.refresh_items_layout()
        dst_win.refresh_items_layout()
        save_config(self.config)

    def add_new_dock(self):
        """Creates a brand new dock window on screen with offset position."""
        new_dock = copy.deepcopy(DEFAULT_DOCK_CONFIG)
        new_dock["id"] = str(uuid.uuid4())
        
        # Stagger position
        count = len(self.dock_windows)
        new_dock["title"] = f"PinDock {count + 1}"
        new_dock["pos_x"] = 120 + (count * 40)
        new_dock["pos_y"] = 120 + (count * 40)
        new_dock["items"] = []

        self.config.setdefault("docks", []).append(new_dock)
        save_config(self.config)
        return self.create_dock_instance(new_dock)

    def close_dock(self, dock_id):
        if dock_id in self.dock_windows:
            win = self.dock_windows[dock_id]
            
            # If items exist, ask user confirmation
            items = win.dock_config.get("items", [])
            if items:
                reply = QMessageBox.question(
                    win,
                    "Close Dock",
                    f"Dock '{win.dock_config.get('title')}' contains {len(items)} pinned item(s).\nDo you want to close and remove this dock?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return

            win.close()
            win.deleteLater()
            del self.dock_windows[dock_id]

            # Remove from config
            self.config["docks"] = [d for d in self.config.get("docks", []) if d.get("id") != dock_id]
            save_config(self.config)

            # If no docks remain, open one new empty dock or notify
            if not self.dock_windows:
                self.tray_icon.showMessage(
                    "PinDock",
                    "All docks closed. Click the tray icon to open a new dock.",
                    QSystemTrayIcon.MessageIcon.Information,
                    2500
                )

    def save_all(self):
        save_config(self.config)

    def setup_tray(self):
        self.tray_icon = QSystemTrayIcon(create_tray_icon(), self.app)
        self.tray_icon.setToolTip("PinDock - Folder & Shortcut Pinner")

        menu = QMenu()
        menu.setStyleSheet("""
            QMenu {
                background-color: #1e1e24;
                color: #ffffff;
                border: 1px solid #3a3a46;
                border-radius: 6px;
                padding: 4px;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            QMenu::item {
                padding: 6px 20px 6px 10px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #3b5998;
                color: #ffffff;
            }
            QMenu::separator {
                height: 1px;
                background: #33333e;
                margin: 4px 6px;
            }
        """)

        act_new = menu.addAction("➕ New Pin Window")
        act_new.triggered.connect(self.add_new_dock)

        act_show_all = menu.addAction("👁️ Show All Pin Windows")
        act_show_all.triggered.connect(self.show_all_windows)

        self.tray_presets_menu = menu.addMenu("📚 Presets")
        self.tray_presets_menu.aboutToShow.connect(self.populate_tray_presets_menu)

        menu.addSeparator()

        act_top_all = menu.addAction("📌 Toggle Always-on-Top for All")
        act_top_all.triggered.connect(self.toggle_top_all)

        act_horiz_all = menu.addAction("↔️ Set All to Horizontal")
        act_horiz_all.triggered.connect(lambda: self.set_all_orientation("horizontal"))

        act_vert_all = menu.addAction("↕️ Set All to Vertical")
        act_vert_all.triggered.connect(lambda: self.set_all_orientation("vertical"))

        theme_all_menu = menu.addMenu("🎨 Theme for All")
        for tkey, tmeta in THEMES.items():
            act_ta = theme_all_menu.addAction(tmeta["label"])
            act_ta.triggered.connect(lambda checked=False, _k=tkey: self.set_all_theme(_k))
        theme_all_menu.addSeparator()
        for olabel, oval in OPACITY_OPTIONS:
            act_oa = theme_all_menu.addAction(olabel)
            act_oa.triggered.connect(lambda checked=False, _v=oval: self.set_all_opacity(_v))

        menu.addSeparator()

        act_ext_setup = menu.addAction("🌐 Browser Extension Setup...")
        act_ext_setup.triggered.connect(self.show_extension_setup)

        menu.addSeparator()

        act_quit = menu.addAction("❌ Exit PinDock")
        act_quit.triggered.connect(self.quit_app)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger or reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_all_windows()

    def populate_tray_presets_menu(self):
        m = self.tray_presets_menu
        m.clear()
        act_save_ws = m.addAction("💾 Save All Docks as Workspace Preset...")
        act_save_ws.triggered.connect(self.prompt_save_workspace_preset)
        m.addSeparator()

        presets = load_presets().get("presets", [])
        if not presets:
            empty = m.addAction("(No presets saved yet)")
            empty.setEnabled(False)
            return

        for p in presets:
            pid = p.get("id", "")
            pname = p.get("name", "Preset")
            pkind = "Workspace" if p.get("kind") == "workspace" else "Dock"
            sub = m.addMenu(f"📌 {pname} ({pkind})")
            a_open = sub.addAction("📂 Open as New Window(s)")
            a_open.triggered.connect(lambda checked=False, _id=pid: self.open_preset(_id, False))
            a_launch = sub.addAction("🚀 Open & Launch All Items")
            a_launch.triggered.connect(lambda checked=False, _id=pid: self.open_preset(_id, True))
            sub.addSeparator()
            a_del = sub.addAction("🗑️ Delete Preset")
            a_del.triggered.connect(lambda checked=False, _id=pid: self.delete_preset(_id))

    def show_all_windows(self):
        if not self.dock_windows:
            self.add_new_dock()
        else:
            for win in self.dock_windows.values():
                win.show()
                win.raise_()
                win.activateWindow()

    def toggle_top_all(self):
        any_top = any(win.dock_config.get("always_on_top", True) for win in self.dock_windows.values())
        new_val = not any_top
        for win in self.dock_windows.values():
            if win.dock_config.get("always_on_top") != new_val:
                win.toggle_always_on_top()

    def set_all_orientation(self, orientation):
        for win in self.dock_windows.values():
            if win.dock_config.get("orientation") != orientation:
                win.toggle_orientation()

    def set_all_theme(self, theme_key):
        self.config["theme"] = theme_key
        for win in self.dock_windows.values():
            win.dock_config.pop("beveled_edge", None)
            win.set_theme(theme_key)

    def set_all_opacity(self, opacity_val):
        for win in self.dock_windows.values():
            win.set_opacity(opacity_val)

    def quit_app(self):
        self.save_all()
        self.bridge.stop()
        self.tray_icon.hide()
        self.app.quit()


def main():
    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("PinDock")
    app.setQuitOnLastWindowClosed(False)  # Keep running in tray

    manager = DockWindowManager(app)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
