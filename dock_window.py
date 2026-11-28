"""
dock_window.py - Main interactive Dock Window component for PinDock.
Features:
- Frameless floating tool dock with modern acrylic dark theme
- True Windows OLE Drag & Drop across every widget (folders, files, .lnk shortcuts)
- Draggable anywhere (header, background, or empty space)
- Freeform resizable via all borders and corners down to 28x28 mini size
- Left-click focuses existing open Windows Explorer window without duplicate windows
- Horizontal / Vertical layout switcher with dynamic auto-expansion
- Mouse-wheel scrolling in both orientations
- Responsive header and items that scale/collapse gracefully when resized small
"""

import os
import sys
import json
import uuid
import ctypes
from PyQt6.QtCore import (
    Qt, QPoint, QPointF, QSize, QRect, QRectF, pyqtSignal, QEvent, QMimeData, QUrl,
    QByteArray, QTimer, QElapsedTimer
)
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QMenu, QFileDialog, QInputDialog,
    QMessageBox, QApplication, QSizePolicy, QColorDialog, QGraphicsDropShadowEffect
)
from PyQt6.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QIcon, QPixmap, QPainter, QPainterPath,
    QAction, QDrag, QMouseEvent, QWheelEvent, QPen, QRadialGradient, QLinearGradient, QTransform
)

from config_mgr import load_presets, THEMES, OPACITY_OPTIONS, get_theme, get_default_font_color
from explorer_mgr import focus_or_open_folder, open_folder_in_new_window, open_folder_in_terminal
from shortcut_resolver import resolve_shortcut_info, extract_native_icon, save_favicon_data_url, normalize_icon_pixmap
from browser_bridge import BROWSER_META, find_browser_exe


PINDOCK_ITEM_MIME = "application/x-pindock-item"

# Windows UIPI message bypass to ensure drag & drop from Explorer works reliably
try:
    user32 = ctypes.windll.user32
    for msg_id in [0x0233, 0x004A, 0x0049]:  # WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA
        try:
            user32.ChangeWindowMessageFilter(msg_id, 1)  # MSGFLT_ADD = 1
        except Exception:
            pass
except Exception:
    pass


def _make_flat_pin_icon(color_str: str, filled: bool = False) -> QIcon:
    """Draws a crisp, flat monochrome pushpin icon matching the dock theme."""
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color_str)

    # Rotate 45 deg around center for a clean modern flat pin silhouette
    p.translate(16, 16)
    p.rotate(45)

    pen = QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(col if filled else Qt.BrushStyle.NoBrush)

    # Pin head + body polygon
    body = QPainterPath()
    body.moveTo(-4.5, -9.0)
    body.lineTo(4.5, -9.0)
    body.lineTo(3.2, -3.0)
    body.lineTo(6.5, 1.0)
    body.lineTo(-6.5, 1.0)
    body.lineTo(-3.2, -3.0)
    body.closeSubpath()
    p.drawPath(body)

    # Needle
    p.drawLine(QPointF(0.0, 1.0), QPointF(0.0, 9.5))
    p.end()
    return QIcon(pm)


class DockBackgroundFrame(QFrame):
    """Background frame that paints bevel glass edge, cursor spotlight glow, and resize grip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grip_color = QColor(255, 255, 255, 70)
        self.border_radius = 0
        self.bevel = False
        self.border_alpha = 0.0
        self.spotlight_color = QColor(255, 255, 255, 34)
        self._cursor_pos = None

    def set_cursor_pos(self, pos):
        self._cursor_pos = pos
        self.update()

    def set_border_alpha(self, alpha: float):
        alpha = max(0.0, min(1.0, float(alpha)))
        if abs(self.border_alpha - alpha) > 0.005:
            self.border_alpha = alpha
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = min(self.border_radius, max(0, min(w, h) // 2))

        # Clip effects cleanly to the frame's border radius
        if r > 0:
            clip_path = QPainterPath()
            clip_path.addRoundedRect(QRectF(1, 1, max(1, w - 2), max(1, h - 2)), r, r)
            painter.setClipPath(clip_path)

        # 1. Interactive cursor radial highlight on hover
        if self._cursor_pos is not None:
            cx, cy = float(self._cursor_pos.x()), float(self._cursor_pos.y())
            grad = QRadialGradient(QPointF(cx, cy), 75.0)
            grad.setColorAt(0.0, self.spotlight_color)
            grad.setColorAt(0.55, QColor(self.spotlight_color.red(), self.spotlight_color.green(), self.spotlight_color.blue(), max(0, self.spotlight_color.alpha() // 3)))
            grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(self.rect(), grad)

        # 2. Liquid-glass cut rim & inner refraction edge for beveled/glass themes (visible on hover)
        ba = self.border_alpha if self.bevel else 1.0
        if self.bevel and ba > 0.01 and w > 8 and h > 8:
            painter.save()
            painter.setOpacity(ba)
            inner_r = max(0, r - 1.5)
            # Soft inner glass-cut thickness band (cyan + white refraction near edges)
            cut_grad = QLinearGradient(0, 0, w, h)
            cut_grad.setColorAt(0.0, QColor(255, 255, 255, 95))
            cut_grad.setColorAt(0.25, QColor(175, 225, 255, 55))
            cut_grad.setColorAt(0.55, QColor(235, 200, 255, 40))
            cut_grad.setColorAt(1.0, QColor(255, 255, 255, 85))
            painter.setPen(QPen(cut_grad, 3.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(2.2, 2.2, w - 4.4, h - 4.4), inner_r, inner_r)

            # Crisp bright prismatic outer glass-cut rim
            rim_grad = QLinearGradient(0, 0, w, h)
            rim_grad.setColorAt(0.0, QColor(255, 255, 255, 220))
            rim_grad.setColorAt(0.32, QColor(165, 225, 255, 150))
            rim_grad.setColorAt(0.68, QColor(240, 195, 255, 140))
            rim_grad.setColorAt(1.0, QColor(255, 255, 255, 205))
            painter.setPen(QPen(rim_grad, 1.2))
            painter.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), max(0, r - 0.5), max(0, r - 0.5))
            painter.restore()

        # 3. Subtle bottom-right resize grip diagonal lines (fade out on idle glass too)
        if not self.bevel or ba > 0.05:
            painter.setClipping(False)
            g_alpha = int(self.grip_color.alpha() * (ba if self.bevel else 1.0))
            pen = QPen(QColor(self.grip_color.red(), self.grip_color.green(), self.grip_color.blue(), g_alpha), 1.2)
            painter.setPen(pen)
            off = 4 if r == 0 else 6
            painter.drawLine(w - 7 - off, h - off, w - off, h - 7 - off)
            painter.drawLine(w - 3 - off, h - off, w - off, h - 3 - off)
        painter.end()


class PinItemWidget(QFrame):
    """
    Individual pinned folder/shortcut/browser-tab widget displaying icon and name below it.
    """
    clicked = pyqtSignal(dict)
    remove_requested = pyqtSignal(dict)
    rename_requested = pyqtSignal(dict)
    browser_change_requested = pyqtSignal(dict, str)
    match_mode_change_requested = pyqtSignal(dict, str)
    open_new_tab_requested = pyqtSignal(dict)
    move_requested = pyqtSignal(dict, int)

    def __init__(self, item_data, icon_size=44, orientation="horizontal", theme_cfg=None, dock_id="", font_opts=None, parent=None):
        super().__init__(parent)
        self.item_data = item_data
        self.icon_size = icon_size
        self.orientation = orientation
        self.theme_cfg = theme_cfg or get_theme("dark_slate")
        self.dock_id = dock_id
        self.font_opts = font_opts or {}
        self.is_hovered = False
        self._cached_pixmap = None
        self._rendered_icon_pixmap = None
        self._drag_started = False

        # 3D glass tilt animation state
        self._tilt_x = 0.0
        self._tilt_y = 0.0
        self._scale = 1.0
        self._hover_alpha = 0.0
        self._target_tilt_x = 0.0
        self._target_tilt_y = 0.0
        self._target_scale = 1.0
        self._target_alpha = 0.0
        self._glare_nx = 0.0
        self._glare_ny = 0.0

        self._tilt_timer = QTimer(self)
        self._tilt_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tilt_timer.setInterval(12)
        self._tilt_timer.timeout.connect(self._on_tilt_tick)

        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.init_ui()

    def init_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(3, 3, 3, 3)
        self.layout.setSpacing(2)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 1. Icon Label (explicitly center-aligned horizontally)
        self.icon_label = QLabel()
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet("background: transparent;")
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.update_icon()
        self.layout.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignHCenter)

        # 2. Text Label below the icon (elided and strictly center-aligned)
        raw_name = self.item_data.get("name", "Folder")
        self.name_label = QLabel()
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        font = QFont("Segoe UI", 9)
        self.name_label.setFont(font)
        self.name_label.setFixedSize(70, 16)
        self.name_label.setWordWrap(False)
        elided = QFontMetrics(font).elidedText(raw_name, Qt.TextElideMode.ElideRight, 68)
        self.name_label.setText(elided)
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.layout.addWidget(self.name_label, 0, Qt.AlignmentFlag.AlignHCenter)

        # Tooltip with full information
        full_tip = f"<b>{self.item_data.get('name')}</b><br>"
        target = self.item_data.get("target_path") or self.item_data.get("original_path")
        if self.item_data.get("is_url"):
            bkey = self.item_data.get("browser", "default")
            blabel = BROWSER_META.get(bkey, BROWSER_META["default"])["label"]
            full_tip += f"<span style='color: #93c5fd;'>Browser: {blabel}</span><br>"
            full_tip += f"<span style='color: #999;'>URL: {target}</span><br>"
            full_tip += f"<span style='color: #4da6ff;'>Left-Click: Switch to / Open tab in {blabel}</span>"
        else:
            full_tip += f"<span style='color: #999;'>Path: {target}</span><br>"
            if self.item_data.get("is_folder", True):
                full_tip += "<span style='color: #4da6ff;'>Left-Click: Focus open window in Explorer</span>"
            else:
                full_tip += "<span style='color: #a6ff4d;'>Left-Click: Launch / Open</span>"
        self.setToolTip(full_tip)

        self.update_style()
        self.setMinimumSize(16, 16)
        self.setFixedSize(76, self.icon_size + 28)

    def update_icon(self, display_size=None):
        source_path = self.item_data.get("original_path") or self.item_data.get("target_path")
        favicon_path = self.item_data.get("favicon_path", "")
        if self._cached_pixmap is None:
            self._cached_pixmap = extract_native_icon(
                source_path,
                icon_size=max(64, self.icon_size),
                favicon_path=favicon_path
            )

        target_sz = display_size if display_size is not None else self.icon_size
        self.icon_label.setFixedSize(target_sz, target_sz)
        if self._cached_pixmap and not self._cached_pixmap.isNull():
            normalized = normalize_icon_pixmap(self._cached_pixmap, target_sz)
            if self.item_data.get("is_url"):
                normalized = self._overlay_browser_badge(normalized, self.item_data.get("browser", "default"))
            self._rendered_icon_pixmap = normalized
            if self.is_glass_3d():
                # Rendered directly in paintEvent with 3D glass card & perspective tilt
                self.icon_label.setPixmap(QPixmap())
                self.update()
            else:
                self.icon_label.setPixmap(normalized)
        else:
            self._rendered_icon_pixmap = None
            self.icon_label.setText("🌐" if self.item_data.get("is_url") else "📁")

    def is_glass_3d(self):
        return bool(self.theme_cfg.get("glass_icons", False))

    def _on_tilt_tick(self):
        lerp = 0.30
        self._tilt_x += (self._target_tilt_x - self._tilt_x) * lerp
        self._tilt_y += (self._target_tilt_y - self._tilt_y) * lerp
        self._scale += (self._target_scale - self._scale) * lerp
        self._hover_alpha += (self._target_alpha - self._hover_alpha) * lerp

        if (
            abs(self._tilt_x - self._target_tilt_x) < 0.08
            and abs(self._tilt_y - self._target_tilt_y) < 0.08
            and abs(self._scale - self._target_scale) < 0.004
            and abs(self._hover_alpha - self._target_alpha) < 0.01
        ):
            self._tilt_x = self._target_tilt_x
            self._tilt_y = self._target_tilt_y
            self._scale = self._target_scale
            self._hover_alpha = self._target_alpha
            self._tilt_timer.stop()

        self.update()

    def _update_hover_tilt(self, local_pos):
        if not self.is_glass_3d():
            return
        cx = self.width() / 2.0
        cy = self.icon_label.geometry().center().y() if self.icon_label.height() > 0 else self.height() / 2.0
        nx = max(-1.0, min(1.0, (local_pos.x() - cx) / max(10.0, self.width() / 2.0)))
        ny = max(-1.0, min(1.0, (local_pos.y() - cy) / max(10.0, self.height() / 2.0)))
        self._target_tilt_y = nx * 24.0
        self._target_tilt_x = -ny * 24.0
        self._target_scale = 1.10
        self._target_alpha = 1.0
        self._glare_nx = nx
        self._glare_ny = ny
        if not self._tilt_timer.isActive():
            self._tilt_timer.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.is_glass_3d() or self._rendered_icon_pixmap is None:
            return

        icon_rect = self.icon_label.geometry()
        sz = min(icon_rect.width(), icon_rect.height())
        if sz < 10:
            return

        cx = icon_rect.x() + icon_rect.width() / 2.0
        cy = icon_rect.y() + icon_rect.height() / 2.0
        tile_rect = QRectF(cx - sz / 2.0, cy - sz / 2.0, float(sz), float(sz))
        tile_r = max(6.0, sz * 0.25)
        is_light = bool(self.theme_cfg.get("is_light", False))
        ha = max(0.0, min(1.0, self._hover_alpha))

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # 1. Soft diffused cast shadow (only visible when hovering!)
        if ha > 0.01:
            sh_dx = -1.5 - self._tilt_y * 0.14
            sh_dy = 3.0 + self._tilt_x * 0.14
            shadow_rect = tile_rect.translated(sh_dx, sh_dy)
            painter.save()
            painter.setOpacity(ha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 25, 45, int((55 if is_light else 95) * ha)))
            painter.drawRoundedRect(shadow_rect, tile_r, tile_r)
            painter.restore()

        # 2. Apply strong 3D perspective tilt transform (distanceToPlane=110 for visible 3D depth on ~44px icons)
        xf = QTransform()
        xf.translate(cx, cy)
        xf.rotate(self._tilt_y, Qt.Axis.YAxis, 110.0)
        xf.rotate(self._tilt_x, Qt.Axis.XAxis, 110.0)
        xf.scale(self._scale, self._scale)
        xf.translate(-cx, -cy)
        painter.setTransform(xf, True)

        # 3. Clear Liquid-Glass Cut Tile (ONLY visible on hover; zero border when not hovered!)
        if ha > 0.01:
            clip = QPainterPath()
            clip.addRoundedRect(tile_rect, tile_r, tile_r)
            painter.save()
            painter.setOpacity(ha)
            painter.setClipPath(clip)

            # Clear optical center with whisper of edge luminance (modern liquid glass, not old milky fog)
            center_fill = QRadialGradient(tile_rect.center(), sz * 0.72)
            center_fill.setColorAt(0.0, QColor(255, 255, 255, 14 if is_light else 8))
            center_fill.setColorAt(0.65, QColor(220, 238, 255, 36 if is_light else 22))
            center_fill.setColorAt(1.0, QColor(255, 255, 255, 115 if is_light else 68))
            painter.fillRect(tile_rect, center_fill)

            # Thickened inner glass-cut edge glow (cyan + white + hint of violet refraction)
            cut_grad = QLinearGradient(tile_rect.topLeft(), tile_rect.bottomRight())
            cut_grad.setColorAt(0.0, QColor(255, 255, 255, 145))
            cut_grad.setColorAt(0.35, QColor(155, 220, 255, 95))
            cut_grad.setColorAt(0.7, QColor(235, 190, 255, 75))
            cut_grad.setColorAt(1.0, QColor(255, 255, 255, 130))
            painter.setPen(QPen(cut_grad, 2.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(tile_rect.adjusted(1.5, 1.5, -1.5, -1.5), max(4.0, tile_r - 1.2), max(4.0, tile_r - 1.2))
            painter.restore()

        # 4. Icon Artwork (drawn cleanly at all times; subtle 3D parallax inside glass on hover)
        pad = 2.0 + ha * max(2.0, sz * 0.07)
        px_off = self._glare_nx * 2.5 * ha
        py_off = self._glare_ny * 2.5 * ha
        art_rect = tile_rect.adjusted(pad, pad, -pad, -pad).translated(px_off, py_off)
        painter.drawPixmap(art_rect.toRect(), self._rendered_icon_pixmap)

        # 5. Dynamic cursor specular highlight + crisp prismatic glass-cut outer rim (only on hover)
        if ha > 0.01:
            clip = QPainterPath()
            clip.addRoundedRect(tile_rect, tile_r, tile_r)
            painter.save()
            painter.setOpacity(ha)
            painter.setClipPath(clip)
            gx = cx + self._glare_nx * (sz * 0.38)
            gy = cy + self._glare_ny * (sz * 0.38)
            glare = QRadialGradient(QPointF(gx, gy), sz * 0.65)
            glare.setColorAt(0.0, QColor(255, 255, 255, 120 if is_light else 90))
            glare.setColorAt(0.55, QColor(210, 240, 255, 32))
            glare.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(tile_rect, glare)
            painter.restore()

            rim_grad = QLinearGradient(tile_rect.topLeft(), tile_rect.bottomRight())
            rim_grad.setColorAt(0.0, QColor(255, 255, 255, 235))
            rim_grad.setColorAt(0.32, QColor(165, 225, 255, 185))
            rim_grad.setColorAt(0.68, QColor(242, 195, 255, 175))
            rim_grad.setColorAt(1.0, QColor(255, 255, 255, 225))
            painter.save()
            painter.setOpacity(ha)
            painter.setPen(QPen(rim_grad, 1.25))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(tile_rect.adjusted(0.6, 0.6, -0.6, -0.6), tile_r, tile_r)
            painter.restore()

        painter.end()

    def _overlay_browser_badge(self, pixmap, browser_key):
        """Draws a crisp small browser indicator badge in the bottom-right corner."""
        meta = BROWSER_META.get((browser_key or "default").lower(), BROWSER_META["default"])
        pm = QPixmap(pixmap.size())
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, pixmap)

        badge_sz = max(12, int(min(pm.width(), pm.height()) * 0.42))
        x = pm.width() - badge_sz
        y = pm.height() - badge_sz
        p.setBrush(QColor(meta["badge_color"]))
        p.setPen(QColor(24, 24, 30))
        p.drawEllipse(x, y, badge_sz - 1, badge_sz - 1)

        p.setPen(QColor(255, 255, 255))
        font = QFont("Segoe UI", max(6, int(badge_sz * 0.55)), QFont.Weight.Bold)
        p.setFont(font)
        from PyQt6.QtCore import QRect
        p.drawText(QRect(x, y, badge_sz - 1, badge_sz - 1), Qt.AlignmentFlag.AlignCenter, meta["badge_text"])
        p.end()
        return pm

    def set_theme(self, theme_cfg):
        self.theme_cfg = theme_cfg
        self.update_icon()
        self.update_style()
        self.update()

    def set_font_options(self, font_opts):
        self.font_opts = font_opts or {}
        self.update_style()

    def update_style(self):
        t = self.theme_cfg
        item_r = 8 if t.get("radius", 0) > 0 else 0

        font_bold = bool(self.font_opts.get("font_bold", False))
        font_shadow = bool(self.font_opts.get("font_shadow", False))
        raw_color = (self.font_opts.get("font_color") or "").strip()
        font_color = raw_color if raw_color else get_default_font_color(t)

        font = QFont("Segoe UI", 9, QFont.Weight.Bold if font_bold else QFont.Weight.Normal)
        self.name_label.setFont(font)
        raw_name = self.item_data.get("name", "Folder")
        elided = QFontMetrics(font).elidedText(raw_name, Qt.TextElideMode.ElideRight, 68)
        self.name_label.setText(elided)
        self.name_label.setStyleSheet(f"color: {font_color}; background: transparent;")

        if font_shadow:
            eff = QGraphicsDropShadowEffect(self.name_label)
            eff.setBlurRadius(6.0)
            eff.setOffset(0.0, 1.0)
            c = QColor(font_color)
            is_dark_text = (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) < 128
            eff.setColor(QColor(255, 255, 255, 185) if is_dark_text else QColor(0, 0, 0, 195))
            self.name_label.setGraphicsEffect(eff)
        else:
            self.name_label.setGraphicsEffect(None)

        if self.is_glass_3d():
            # Let the 3D glass tile + tilt + glare be the visual highlight without a boxy frame
            self.setStyleSheet("""
                PinItemWidget {
                    background-color: transparent;
                    border: 1px solid transparent;
                    border-radius: 8px;
                }
            """)
            return
        if self.is_hovered:
            self.setStyleSheet(f"""
                PinItemWidget {{
                    background-color: {t['hover_bg']};
                    border: 1px solid {t['hover_border']};
                    border-radius: {item_r}px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                PinItemWidget {{
                    background-color: transparent;
                    border: 1px solid transparent;
                    border-radius: {item_r}px;
                }}
            """)

    def set_morph_progress(self, progress: float):
        """Smoothly interpolates item box size & label visibility (0.0=icons-only, 1.0=expanded)."""
        self._force_icons_only = (progress < 0.99)
        show_label = (progress >= 0.55)
        self.name_label.setVisible(show_label)

        min_w = self.icon_size + 8
        min_h = self.icon_size + 8
        max_w = 76
        max_h = self.icon_size + 28

        cur_w = round(min_w + (max_w - min_w) * progress)
        cur_h = round(min_h + (max_h - min_h) * progress)
        self.setFixedSize(cur_w, cur_h)
        m = 2 if progress < 0.5 else 3
        self.layout.setContentsMargins(m, m, m, m)

    def set_icons_only(self, icons_only: bool):
        """Shows only the icon (no label) with a tight square footprint when dock is idle."""
        self.set_morph_progress(0.0 if icons_only else 1.0)

    def adapt_to_dock_size(self, dock_w, dock_h):
        """Adapts item layout & icon size when dock is resized very small."""
        if getattr(self, "_force_icons_only", False):
            return
        compact = (dock_w < 74 or dock_h < 76)
        self.name_label.setVisible(not compact)

        if compact:
            avail = max(16, min(self.icon_size, dock_w - 18, dock_h - 18))
            self.update_icon(avail)
            self.setFixedSize(avail + 8, avail + 8)
            self.layout.setContentsMargins(1, 1, 1, 1)
        else:
            self.update_icon(self.icon_size)
            self.setFixedSize(76, self.icon_size + 28)
            self.layout.setContentsMargins(3, 3, 3, 3)

    def enterEvent(self, event):
        self.is_hovered = True
        self._target_alpha = 1.0
        self._target_scale = 1.10
        if self.is_glass_3d():
            self._update_hover_tilt(self.mapFromGlobal(QCursor.pos()))
        self.update_style()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.is_hovered = False
        self._target_tilt_x = 0.0
        self._target_tilt_y = 0.0
        self._target_scale = 1.0
        self._target_alpha = 0.0
        self._glare_nx = 0.0
        self._glare_ny = 0.0
        if self.is_glass_3d():
            self._tilt_timer.start()
        self.update_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start_pos = event.pos()
            self._drag_started = False
            event.accept()
            return
        elif event.button() == Qt.MouseButton.RightButton:
            self.show_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if (
            (event.buttons() & Qt.MouseButton.LeftButton)
            and hasattr(self, "drag_start_pos")
            and not self._drag_started
            and (event.pos() - self.drag_start_pos).manhattanLength() >= 10
        ):
            self._drag_started = True
            drag = QDrag(self)
            mime = QMimeData()
            payload = json.dumps({
                "dock_id": self.dock_id,
                "item_id": self.item_data.get("id", ""),
            }).encode("utf-8")
            mime.setData(PINDOCK_ITEM_MIME, QByteArray(payload))
            drag.setMimeData(mime)

            pm = self.grab()
            preview = QPixmap(pm.size())
            preview.fill(Qt.GlobalColor.transparent)
            p = QPainter(preview)
            p.setOpacity(0.82)
            p.drawPixmap(0, 0, pm)
            p.end()
            drag.setPixmap(preview)
            drag.setHotSpot(event.pos())
            drag.exec(Qt.DropAction.MoveAction)
            self._drag_started = False
            event.accept()
            return
        self._update_hover_tilt(event.pos())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            if (
                not self._drag_started
                and hasattr(self, "drag_start_pos")
                and (event.pos() - self.drag_start_pos).manhattanLength() < 8
            ):
                self.clicked.emit(self.item_data)
            self._drag_started = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def show_context_menu(self, global_pos):
        menu = QMenu(self)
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

        target = self.item_data.get("target_path") or self.item_data.get("original_path")
        is_folder = self.item_data.get("is_folder", True)
        is_url = self.item_data.get("is_url", False)

        if is_url:
            bkey = self.item_data.get("browser", "default")
            blabel = BROWSER_META.get(bkey, BROWSER_META["default"])["label"]
            act_open = menu.addAction(f"🔍 Focus Tab / Open in {blabel}")
            font = act_open.font()
            font.setBold(True)
            act_open.setFont(font)

            act_new_tab = menu.addAction(f"🗗 Open in New Tab ({blabel})")
            menu.addSeparator()

            browser_menu = menu.addMenu("🌐 Target Browser")
            browser_actions = {}
            for key in ("edge", "chrome", "brave", "default"):
                act_b = browser_menu.addAction(BROWSER_META[key]["label"])
                act_b.setCheckable(True)
                act_b.setChecked(key == bkey)
                browser_actions[act_b] = key

            match_menu = menu.addMenu("🎯 Tab Match Mode")
            cur_mode = self.item_data.get("match_mode", "smart")
            match_actions = {}
            for mkey, mlabel in [
                ("smart", "Smart URL Match (Recommended)"),
                ("domain", "Same Domain / Web App"),
                ("exact", "Exact URL Only"),
            ]:
                act_m = match_menu.addAction(mlabel)
                act_m.setCheckable(True)
                act_m.setChecked(mkey == cur_mode)
                match_actions[act_m] = mkey

            menu.addSeparator()
            prev_lbl = "⬆️ Move Up" if self.orientation == "vertical" else "⬅️ Move Left"
            next_lbl = "⬇️ Move Down" if self.orientation == "vertical" else "➡️ Move Right"
            act_prev = menu.addAction(prev_lbl)
            act_next = menu.addAction(next_lbl)
            menu.addSeparator()
            act_copy = menu.addAction("📋 Copy URL")
            act_rename = menu.addAction("✏️ Rename Pin...")
            menu.addSeparator()
            act_remove = menu.addAction("🗑️ Unpin from Dock")

            action = menu.exec(global_pos)
            if action == act_open:
                self.clicked.emit(self.item_data)
            elif action == act_new_tab:
                self.open_new_tab_requested.emit(self.item_data)
            elif action in browser_actions:
                self.browser_change_requested.emit(self.item_data, browser_actions[action])
            elif action in match_actions:
                self.match_mode_change_requested.emit(self.item_data, match_actions[action])
            elif action == act_prev:
                self.move_requested.emit(self.item_data, -1)
            elif action == act_next:
                self.move_requested.emit(self.item_data, 1)
            elif action == act_copy:
                QApplication.clipboard().setText(target)
            elif action == act_rename:
                self.rename_requested.emit(self.item_data)
            elif action == act_remove:
                self.remove_requested.emit(self.item_data)
            return

        act_open = menu.addAction("🔍 Focus Open Window / Open" if is_folder else "▶️ Open")
        font = act_open.font()
        font.setBold(True)
        act_open.setFont(font)

        if is_folder:
            act_new_win = menu.addAction("🗗 Open in New Explorer Window")
            act_terminal = menu.addAction("💻 Open in Terminal / PowerShell")
        else:
            act_new_win = None
            act_terminal = None

        menu.addSeparator()
        prev_lbl = "⬆️ Move Up" if self.orientation == "vertical" else "⬅️ Move Left"
        next_lbl = "⬇️ Move Down" if self.orientation == "vertical" else "➡️ Move Right"
        act_prev = menu.addAction(prev_lbl)
        act_next = menu.addAction(next_lbl)
        menu.addSeparator()
        act_copy = menu.addAction("📋 Copy Path")
        act_rename = menu.addAction("✏️ Rename Pin...")
        menu.addSeparator()
        act_remove = menu.addAction("🗑️ Unpin from Dock")

        action = menu.exec(global_pos)
        if action == act_open:
            self.clicked.emit(self.item_data)
        elif action == act_new_win and is_folder:
            open_folder_in_new_window(target)
        elif action == act_terminal and is_folder:
            open_folder_in_terminal(target)
        elif action == act_prev:
            self.move_requested.emit(self.item_data, -1)
        elif action == act_next:
            self.move_requested.emit(self.item_data, 1)
        elif action == act_copy:
            QApplication.clipboard().setText(target)
        elif action == act_rename:
            self.rename_requested.emit(self.item_data)
        elif action == act_remove:
            self.remove_requested.emit(self.item_data)


class DockWindow(QWidget):
    """
    Main Floating Frameless Dock Window.
    Supports Drag & Drop, Draggability, Freeform Resizability, Always-On-Top toggle,
    Dynamic Auto-Expansion, and Layout Mode switching.
    """
    dock_changed = pyqtSignal()
    request_new_dock = pyqtSignal()
    request_close_dock = pyqtSignal(str)
    request_extension_setup = pyqtSignal()
    request_save_dock_preset = pyqtSignal(dict)
    request_save_workspace_preset = pyqtSignal()
    request_open_preset = pyqtSignal(str, bool)      # preset_id, open_all_items
    request_replace_preset = pyqtSignal(str, str)    # dock_id, preset_id
    request_delete_preset = pyqtSignal(str)          # preset_id
    request_move_item_across_docks = pyqtSignal(str, str, str, int)  # src_dock_id, item_id, target_dock_id, target_index

    # Edge margins for frameless resize hit-testing (all inside bg_frame)
    RESIZE_MARGIN = 8

    def __init__(self, dock_config, browser_bridge=None, parent=None):
        super().__init__(parent)
        self.dock_config = dock_config
        self.browser_bridge = browser_bridge
        self.is_dragging = False
        self.drag_position = QPoint()
        self.resize_mode = None
        self.is_drag_hover = False
        self._menu_open = False
        self._is_hover_expanded = True
        self._is_morphing = False
        self._morph_progress = 1.0
        self._morph_start_progress = 1.0
        self._morph_target_progress = 1.0
        self._morph_start_rect = QRect()
        self._morph_target_rect = QRect()
        self._morph_duration_ms = 190
        self._morph_elapsed = QElapsedTimer()

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(120)
        self._leave_timer.timeout.connect(self._on_leave_timeout)

        self._morph_timer = QTimer(self)
        self._morph_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._morph_timer.setInterval(8)  # ~120 FPS fluid morphing
        self._morph_timer.timeout.connect(self._on_morph_tick)

        self.setMinimumSize(28, 28)
        self.init_window_flags()
        self.init_ui()
        self.setup_events_and_dnd()
        self.apply_geometry_from_config()

    def init_window_flags(self):
        # NOTE: Must use Qt.WindowType.Tool (not SubWindow) so Windows registers OLE IDropTarget!
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self.dock_config.get("always_on_top", True):
            flags |= Qt.WindowType.WindowStaysOnTopHint

        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

    def init_ui(self):
        # Zero outer margin so every edge pixel belongs to bg_frame (no click-through dead zone)
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        # Main background container frame
        self.bg_frame = DockBackgroundFrame()
        self.bg_frame.setObjectName("DockBackground")
        self.bg_frame.setMinimumSize(28, 28)
        self.update_dock_style()
        self.root_layout.addWidget(self.bg_frame)

        # Inside frame layout: 6px inset leaves an unobstructed border ring for resizing
        self.main_layout = QVBoxLayout(self.bg_frame)
        self.main_layout.setContentsMargins(6, 6, 6, 6)
        self.main_layout.setSpacing(2)

        # 1. Responsive Header
        self.create_header()

        # 2. Scroll Area for Items
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setMinimumSize(14, 14)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:horizontal, QScrollBar:vertical {
                background: transparent;
                height: 4px;
                width: 4px;
            }
            QScrollBar::handle:horizontal, QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 0.28);
                border-radius: 2px;
            }
            QScrollBar::handle:hover {
                background: rgba(255, 255, 255, 0.50);
            }
            QScrollBar::add-line, QScrollBar::sub-line {
                width: 0px;
                height: 0px;
            }
        """)

        # Container inside scroll area
        self.items_container = QWidget()
        self.items_container.setMinimumSize(10, 10)
        self.items_container.setStyleSheet("background: transparent;")
        self.scroll_area.setWidget(self.items_container)

        # Visual insertion line indicator for drag-reordering
        self.drop_indicator = QFrame(self.items_container)
        self.drop_indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.drop_indicator.hide()

        self.main_layout.addWidget(self.scroll_area)

        # Populate items and apply active theme
        self.refresh_items_layout()
        self.apply_theme()

    def setup_events_and_dnd(self):
        """Enables drag-and-drop and mouse tracking across window and ALL child widgets."""
        widgets_to_listen = [
            self,
            self.bg_frame,
            self.header_widget,
            self.title_label,
            self.scroll_area,
            self.scroll_area.viewport(),
            self.items_container
        ]
        for w in widgets_to_listen:
            w.setAcceptDrops(True)
            w.setMouseTracking(True)
            w.installEventFilter(self)

    def eventFilter(self, watched, event):
        """Intercepts Drag & Drop, resize border hits, and window drag across child widgets."""
        etype = event.type()

        # 1. Drag & Drop forwarding
        if etype == QEvent.Type.DragEnter:
            self.handle_drag_enter(event, watched)
            return True
        elif etype == QEvent.Type.DragMove:
            self.handle_drag_move(event, watched)
            return True
        elif etype == QEvent.Type.DragLeave:
            self.handle_drag_leave(event)
            return True
        elif etype == QEvent.Type.Drop:
            self.handle_drop(event, watched)
            return True

        # 2. Resize & Drag handling across child widgets
        if watched is not self:
            if etype == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    win_pos = self.mapFromGlobal(event.globalPosition().toPoint())
                    mode = self.get_resize_mode(win_pos)
                    if mode:
                        self.start_resize(mode, event.globalPosition().toPoint())
                        return True
                    # Start window drag if clicking non-item empty space / header
                    if watched in (self.bg_frame, self.header_widget, self.title_label, self.scroll_area, self.scroll_area.viewport(), self.items_container):
                        self.is_dragging = True
                        self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                        return True
                elif event.button() == Qt.MouseButton.RightButton:
                    if watched in (self.bg_frame, self.header_widget, self.title_label, self.scroll_area, self.scroll_area.viewport(), self.items_container):
                        self.show_dock_menu(event.globalPosition().toPoint())
                        return True

            elif etype == QEvent.Type.MouseMove:
                global_pos = event.globalPosition().toPoint()
                self.bg_frame.set_cursor_pos(self.bg_frame.mapFromGlobal(global_pos))
                if self.resize_mode or self.is_dragging:
                    self.perform_drag_or_resize(global_pos)
                    return True
                win_pos = self.mapFromGlobal(global_pos)
                mode = self.get_resize_mode(win_pos)
                if mode:
                    self.apply_resize_cursor(mode, watched)
                else:
                    if isinstance(watched, PinItemWidget):
                        watched.setCursor(Qt.CursorShape.PointingHandCursor)
                        watched._update_hover_tilt(watched.mapFromGlobal(global_pos))
                    else:
                        watched.setCursor(Qt.CursorShape.ArrowCursor)
                    self.setCursor(Qt.CursorShape.ArrowCursor)

            elif etype == QEvent.Type.MouseButtonRelease:
                if self.resize_mode or self.is_dragging:
                    self.is_dragging = False
                    self.resize_mode = None
                    return True

        return super().eventFilter(watched, event)

    def _get_font_opts(self):
        return {
            "font_bold": bool(self.dock_config.get("font_bold", False)),
            "font_shadow": bool(self.dock_config.get("font_shadow", False)),
            "font_color": (self.dock_config.get("font_color") or "").strip(),
        }

    def _apply_font_opts(self):
        opts = self._get_font_opts()
        for child in self.items_container.findChildren(PinItemWidget):
            child.set_font_options(opts)
        self.dock_changed.emit()

    def update_dock_style(self):
        t = get_theme(self.dock_config.get("theme", "dark_slate"))
        opacity = float(self.dock_config.get("opacity", 0.94))
        bg_scale = float(t.get("bg_alpha_scale", 1.0))
        alpha = max(0, min(255, int(opacity * bg_scale * 255)))
        r, g, b = t["drag_bg"] if self.is_drag_hover else t["bg"]
        bg_color = f"rgba({r}, {g}, {b}, {alpha})"

        bevel_override = self.dock_config.get("beveled_edge")
        if bevel_override is None:
            radius = t.get("radius", 0)
            bevel = t.get("bevel", False)
        else:
            radius = 14 if bevel_override else 0
            bevel = bool(bevel_override)

        # On beveled/glass themes, master border is invisible when idle and fades in on hover
        is_hovered_or_drag = self._is_hover_expanded or self.is_drag_hover or self._menu_open
        if bevel and not self.is_drag_hover:
            border_alpha = self._morph_progress if self.should_auto_collapse() else (1.0 if is_hovered_or_drag else 0.0)
            border_color = t["border"] if border_alpha > 0.15 else "transparent"
        else:
            border_alpha = 1.0
            border_color = t["accent"] if self.is_drag_hover else t["border"]

        border_width = "2px" if self.is_drag_hover else "1px"

        self.bg_frame.border_radius = radius
        self.bg_frame.bevel = bevel
        self.bg_frame.border_alpha = border_alpha
        self.bg_frame.spotlight_color = QColor(*t.get("spotlight", (255, 255, 255, 34)))
        self.bg_frame.grip_color = QColor(*t["grip"])
        self.bg_frame.update()
        self.bg_frame.setStyleSheet(f"""
            DockBackgroundFrame#DockBackground {{
                background-color: {bg_color};
                border: {border_width} solid {border_color};
                border-radius: {radius}px;
            }}
        """)

    def apply_theme(self):
        """Applies current theme & opacity to dock background, header, scrollbars, and items."""
        t = get_theme(self.dock_config.get("theme", "dark_slate"))
        self.update_dock_style()

        if hasattr(self, "title_label"):
            self.title_label.setStyleSheet(f"color: {t['muted']}; background: transparent;")

        btn_style = f"""
            QPushButton {{
                background-color: transparent;
                border: none;
                border-radius: 2px;
                color: {t['muted']};
                font-size: 11px;
                padding: 1px 3px;
            }}
            QPushButton:hover {{
                background-color: {t['hover_bg']};
                color: {t['text']};
            }}
        """
        for btn_name in ("btn_orient", "btn_new", "btn_menu"):
            btn = getattr(self, btn_name, None)
            if btn is not None:
                btn.setStyleSheet(btn_style)
        if hasattr(self, "btn_top"):
            self.update_top_button_style(self.dock_config.get("always_on_top", True))

        if hasattr(self, "scroll_area"):
            self.scroll_area.setStyleSheet(f"""
                QScrollArea {{
                    background: transparent;
                    border: none;
                }}
                QScrollBar:horizontal, QScrollBar:vertical {{
                    background: transparent;
                    height: 4px;
                    width: 4px;
                }}
                QScrollBar::handle:horizontal, QScrollBar::handle:vertical {{
                    background: {t['scroll']};
                    border-radius: 2px;
                }}
                QScrollBar::handle:hover {{
                    background: {t['scroll_hover']};
                }}
                QScrollBar::add-line, QScrollBar::sub-line {{
                    width: 0px;
                    height: 0px;
                }}
            """)

        if hasattr(self, "items_container"):
            for child in self.items_container.findChildren(PinItemWidget):
                child.set_theme(t)
            for lbl in self.items_container.findChildren(QLabel):
                if lbl.objectName() == "EmptyPromptLabel":
                    lbl.setStyleSheet(f"color: {t['muted']}; font-style: italic; padding: 6px; background: transparent;")

    def set_theme(self, theme_key):
        self.dock_config["theme"] = theme_key
        self.apply_theme()
        self.dock_changed.emit()

    def set_opacity(self, opacity_val):
        self.dock_config["opacity"] = float(opacity_val)
        self.apply_theme()
        self.dock_changed.emit()

    def create_header(self):
        self.header_widget = QWidget()
        self.header_widget.setFixedHeight(22)
        self.header_widget.setMinimumSize(14, 16)
        self.header_layout = QHBoxLayout(self.header_widget)
        self.header_layout.setContentsMargins(2, 0, 2, 0)
        self.header_layout.setSpacing(2)

        # Drag handle icon & title
        self.title_label = QLabel(self.dock_config.get("title", "PinDock"))
        self.title_label.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.title_label.setStyleSheet("color: #b0b0c0; background: transparent;")
        self.title_label.setToolTip("Double-click to rename dock. Drag anywhere to move.")
        self.title_label.mouseDoubleClickEvent = lambda e: self.rename_dock()
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setMinimumWidth(0)
        self.header_layout.addWidget(self.title_label, 1)

        btn_style = """
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 3px;
                color: #a0a0b0;
                font-size: 11px;
                padding: 1px 3px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.18);
                color: #ffffff;
            }
        """

        # 1. Orientation button (Horizontal / Vertical)
        is_horiz = self.dock_config.get("orientation", "horizontal") == "horizontal"
        self.btn_orient = QPushButton("↔" if is_horiz else "↕")
        self.btn_orient.setFixedSize(20, 20)
        self.btn_orient.setStyleSheet(btn_style)
        self.btn_orient.setToolTip("Toggle Horizontal / Vertical Dock Layout")
        self.btn_orient.clicked.connect(self.toggle_orientation)
        self.header_layout.addWidget(self.btn_orient)

        # 2. Always On Top button (flat vector icon matching theme)
        is_on_top = self.dock_config.get("always_on_top", True)
        self.btn_top = QPushButton("")
        self.btn_top.setFixedSize(20, 20)
        self.btn_top.setIconSize(QSize(13, 13))
        self.update_top_button_style(is_on_top)
        self.btn_top.setToolTip("Toggle Always on Top")
        self.btn_top.clicked.connect(self.toggle_always_on_top)
        self.header_layout.addWidget(self.btn_top)

        # 3. New Dock Window button (+)
        self.btn_new = QPushButton("➕")
        self.btn_new.setFixedSize(20, 20)
        self.btn_new.setStyleSheet(btn_style)
        self.btn_new.setToolTip("Open a New Pin Window")
        self.btn_new.clicked.connect(lambda: self.request_new_dock.emit())
        self.header_layout.addWidget(self.btn_new)

        # 4. Settings / Options Menu button
        self.btn_menu = QPushButton("⋮")
        self.btn_menu.setFixedSize(20, 20)
        self.btn_menu.setStyleSheet(btn_style)
        self.btn_menu.setToolTip("Dock Options")
        self.btn_menu.clicked.connect(lambda: self.show_dock_menu())
        self.header_layout.addWidget(self.btn_menu)

        # 5. Close button
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 3px;
                color: #a0a0b0;
                font-size: 11px;
                padding: 1px 3px;
            }
            QPushButton:hover {
                background-color: #e81123;
                color: #ffffff;
            }
        """)
        self.btn_close.setToolTip("Close Dock")
        self.btn_close.clicked.connect(self.close_dock)
        self.header_layout.addWidget(self.btn_close)

        self.main_layout.addWidget(self.header_widget)

    def resizeEvent(self, event):
        """Responsive layout: collapses header buttons and scales items when dock is resized small."""
        w = self.width()
        h = self.height()

        if self._is_hover_expanded and not self._is_morphing:
            self.header_widget.setVisible(h >= 50)
            self.title_label.setVisible(w >= 170)
            self.btn_new.setVisible(w >= 135)
            self.btn_orient.setVisible(w >= 135)
            self.btn_top.setVisible(w >= 90)
            self.btn_close.setVisible(w >= 90)
            self.btn_menu.setVisible(w >= 40)

            for child in self.items_container.findChildren(PinItemWidget):
                child.adapt_to_dock_size(w, h)

        super().resizeEvent(event)

    def should_auto_collapse(self):
        return bool(self.dock_config.get("auto_collapse", True)) and len(self.dock_config.get("items", [])) > 0

    def _compute_target_size(self, expanded: bool):
        items_count = len(self.dock_config.get("items", []))
        orientation = self.dock_config.get("orientation", "horizontal")
        icon_size = self.dock_config.get("icon_size", 44)

        screen = QApplication.primaryScreen()
        screen_geo = screen.availableGeometry() if screen else None
        max_w = (screen_geo.width() - 40) if screen_geo else 1600
        max_h = (screen_geo.height() - 40) if screen_geo else 900

        if expanded:
            item_unit = 80
            if orientation == "horizontal":
                items_w = max(items_count * item_unit, 160) if items_count > 0 else 230
                return min(items_w + 20, max_w), icon_size + 58
            else:
                items_h = max(items_count * item_unit, 100) if items_count > 0 else 110
                return 92, min(36 + items_h + 16, max_h)
        else:
            box = icon_size + 8
            spacing = 4
            if orientation == "horizontal":
                w = min(items_count * box + max(0, items_count - 1) * spacing + 16, max_w)
                h = box + 16
                return max(28, w), max(28, h)
            else:
                w = box + 16
                h = min(items_count * box + max(0, items_count - 1) * spacing + 16, max_h)
                return max(28, w), max(28, h)

    def _apply_morph_frame(self, progress: float, rect: QRect):
        self._morph_progress = progress
        # Smoothly interpolate header height 0..22 so icons glide instead of jumping
        hdr_h = round(22 * progress)
        if hdr_h <= 1:
            self.header_widget.setVisible(False)
            self.header_widget.setFixedHeight(0)
        else:
            self.header_widget.setFixedHeight(hdr_h)
            self.header_widget.setVisible(True)
            if progress >= 0.45:
                w = rect.width()
                self.title_label.setVisible(w >= 170)
                self.btn_new.setVisible(w >= 135)
                self.btn_orient.setVisible(w >= 135)
                self.btn_top.setVisible(w >= 90)
                self.btn_close.setVisible(w >= 90)
                self.btn_menu.setVisible(w >= 40)

        for child in self.items_container.findChildren(PinItemWidget):
            child.set_morph_progress(progress)

        if self.bg_frame.bevel and not self.is_drag_hover:
            self.bg_frame.set_border_alpha(progress)
            if (progress <= 0.15) != (self._prev_border_hidden if hasattr(self, "_prev_border_hidden") else False):
                self._prev_border_hidden = (progress <= 0.15)
                self.update_dock_style()

        self.setGeometry(rect)

    def _on_morph_tick(self):
        elapsed = self._morph_elapsed.elapsed()
        t = min(1.0, elapsed / float(self._morph_duration_ms))
        # Smooth cubic ease-out: 1 - (1 - t)^3
        eased = 1.0 - ((1.0 - t) ** 3)

        p = self._morph_start_progress + (self._morph_target_progress - self._morph_start_progress) * eased
        sr = self._morph_start_rect
        tr = self._morph_target_rect
        cur_w = round(sr.width() + (tr.width() - sr.width()) * eased)
        cur_h = round(sr.height() + (tr.height() - sr.height()) * eased)
        cur_rect = QRect(self.x(), self.y(), cur_w, cur_h)

        self._apply_morph_frame(p, cur_rect)

        if t >= 1.0:
            self._morph_timer.stop()
            self._is_morphing = False
            self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def _set_hover_expanded(self, expanded: bool, animate: bool = True):
        if not self.should_auto_collapse():
            expanded = True

        self._is_hover_expanded = expanded
        target_p = 1.0 if expanded else 0.0
        target_w, target_h = self._compute_target_size(expanded)
        target_rect = QRect(self.x(), self.y(), target_w, target_h)

        if animate and self.isVisible():
            self._morph_timer.stop()
            self._is_morphing = True
            self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._morph_start_progress = self._morph_progress
            self._morph_target_progress = target_p
            self._morph_start_rect = self.geometry()
            self._morph_target_rect = target_rect
            self._morph_elapsed.start()
            self._morph_timer.start()
        else:
            self._morph_timer.stop()
            self._is_morphing = False
            self._apply_morph_frame(target_p, target_rect)

    def enterEvent(self, event):
        self._leave_timer.stop()
        if not self._is_hover_expanded:
            self._set_hover_expanded(True, animate=True)
        elif self.bg_frame.bevel:
            self.bg_frame.set_border_alpha(1.0)
            self.update_dock_style()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.bg_frame.set_cursor_pos(None)
        if self.should_auto_collapse() or self.bg_frame.bevel:
            self._leave_timer.start()
        super().leaveEvent(event)

    def _on_leave_timeout(self):
        if (
            self.is_dragging
            or self.resize_mode
            or self.is_drag_hover
            or self._menu_open
            or QApplication.activePopupWidget() is not None
        ):
            return
        if self.geometry().contains(QCursor.pos()):
            return
        if self.should_auto_collapse():
            self._set_hover_expanded(False, animate=True)
        elif self.bg_frame.bevel:
            self.bg_frame.set_border_alpha(0.0)
            self.update_dock_style()

    def wheelEvent(self, event: QWheelEvent):
        """Allows mouse wheel to scroll horizontally when in horizontal mode."""
        if self.dock_config.get("orientation", "horizontal") == "horizontal":
            delta = event.angleDelta().y() or event.angleDelta().x()
            bar = self.scroll_area.horizontalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
        else:
            super().wheelEvent(event)

    def update_top_button_style(self, is_on_top):
        t = get_theme(self.dock_config.get("theme", "dark_slate"))
        self.btn_top.setIcon(_make_flat_pin_icon(t['accent'] if is_on_top else t['muted'], filled=is_on_top))
        if is_on_top:
            self.btn_top.setStyleSheet(f"""
                QPushButton {{
                    background-color: {t['accent_rgba']};
                    border: 1px solid {t['accent']};
                    border-radius: 4px;
                    padding: 1px;
                }}
                QPushButton:hover {{
                    background-color: {t['hover_bg']};
                }}
            """)
        else:
            self.btn_top.setStyleSheet(f"""
                QPushButton {{
                    background-color: transparent;
                    border: none;
                    border-radius: 4px;
                    padding: 1px;
                }}
                QPushButton:hover {{
                    background-color: {t['hover_bg']};
                }}
            """)

    def refresh_items_layout(self):
        """Re-arranges items inside items_container based on current orientation."""
        old_layout = self.items_container.layout()
        if old_layout is not None:
            while old_layout.count():
                child = old_layout.takeAt(0)
                if child.widget():
                    child.widget().deleteLater()
            QWidget().setLayout(old_layout)

        items = self.dock_config.get("items", [])
        orientation = self.dock_config.get("orientation", "horizontal")
        icon_size = self.dock_config.get("icon_size", 44)

        if orientation == "horizontal":
            layout = QHBoxLayout(self.items_container)
            layout.setContentsMargins(2, 2, 2, 2)
            layout.setSpacing(4)
            layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        else:
            layout = QVBoxLayout(self.items_container)
            layout.setContentsMargins(2, 2, 2, 2)
            layout.setSpacing(4)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        t = get_theme(self.dock_config.get("theme", "dark_slate"))
        if not items:
            empty_lbl = QLabel("📥 Drop folders or desktop shortcuts here")
            empty_lbl.setObjectName("EmptyPromptLabel")
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setFont(QFont("Segoe UI", 9))
            empty_lbl.setStyleSheet(f"color: {t['muted']}; font-style: italic; padding: 6px; background: transparent;")
            empty_lbl.setWordWrap(True)
            empty_lbl.setMinimumSize(10, 10)
            empty_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            layout.addWidget(empty_lbl)
        else:
            dock_id = self.dock_config.get("id", "")
            font_opts = self._get_font_opts()
            for item in items:
                widget = PinItemWidget(item, icon_size=icon_size, orientation=orientation, theme_cfg=t, dock_id=dock_id, font_opts=font_opts)
                widget.clicked.connect(self.on_item_clicked)
                widget.remove_requested.connect(self.on_item_removed)
                widget.rename_requested.connect(self.on_item_rename)
                widget.browser_change_requested.connect(self.on_item_browser_change)
                widget.match_mode_change_requested.connect(self.on_item_match_mode_change)
                widget.open_new_tab_requested.connect(self.on_item_open_new_tab)
                widget.move_requested.connect(self.on_item_move_delta)
                widget.setAcceptDrops(True)
                widget.installEventFilter(self)
                layout.addWidget(widget)

        if self.dock_config.get("auto_expand", True):
            self.auto_fit_size()
        if not self._is_hover_expanded and self.should_auto_collapse():
            self._set_hover_expanded(False, animate=False)

    def auto_fit_size(self):
        """Dynamically expands width/height based on mode and number of items."""
        desired_w, desired_h = self._compute_target_size(expanded=True)
        self.dock_config["width"] = desired_w
        self.dock_config["height"] = desired_h
        if self._is_hover_expanded or not self.should_auto_collapse():
            self.resize(desired_w, desired_h)
        else:
            cw, ch = self._compute_target_size(expanded=False)
            self.resize(cw, ch)
        self.dock_changed.emit()

    def apply_geometry_from_config(self):
        x = self.dock_config.get("pos_x", 100)
        y = self.dock_config.get("pos_y", 100)
        w = max(28, self.dock_config.get("width", 260))
        h = max(28, self.dock_config.get("height", 102))
        self.move(x, y)
        self.resize(w, h)
        if self.should_auto_collapse() and not self.geometry().contains(QCursor.pos()):
            self._set_hover_expanded(False, animate=False)

    def toggle_always_on_top(self):
        current = self.dock_config.get("always_on_top", True)
        new_val = not current
        self.dock_config["always_on_top"] = new_val
        self.update_top_button_style(new_val)

        pos = self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, new_val)
        self.show()
        self.move(pos)
        self.dock_changed.emit()

    def toggle_orientation(self):
        current = self.dock_config.get("orientation", "horizontal")
        new_orient = "vertical" if current == "horizontal" else "horizontal"
        self.dock_config["orientation"] = new_orient
        self.btn_orient.setText("↔" if new_orient == "horizontal" else "↕")
        self.refresh_items_layout()
        self.auto_fit_size()
        self.dock_changed.emit()

    def rename_dock(self):
        cur_title = self.dock_config.get("title", "PinDock")
        new_title, ok = QInputDialog.getText(self, "Rename Dock", "Dock Name:", text=cur_title)
        if ok and new_title.strip():
            self.dock_config["title"] = new_title.strip()
            self.title_label.setText(new_title.strip())
            self.dock_changed.emit()

    def close_dock(self):
        self.request_close_dock.emit(self.dock_config.get("id"))

    def show_dock_menu(self, global_pos=None):
        menu = QMenu(self)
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

        act_add_folder = menu.addAction("➕ Pin Folder / File...")
        act_open_all = menu.addAction("🚀 Open All Items in Dock")
        menu.addSeparator()

        presets_menu = menu.addMenu("📚 Presets")
        act_save_dock_preset = presets_menu.addAction("💾 Save This Dock as Preset...")
        act_save_ws_preset = presets_menu.addAction("💾 Save All Docks as Workspace Preset...")
        presets_menu.addSeparator()
        saved_presets = load_presets().get("presets", [])
        preset_open_actions = {}
        preset_launch_actions = {}
        preset_replace_actions = {}
        preset_delete_actions = {}
        if not saved_presets:
            empty_p = presets_menu.addAction("(No presets saved yet)")
            empty_p.setEnabled(False)
        else:
            for p in saved_presets:
                pname = p.get("name", "Preset")
                pid = p.get("id", "")
                pkind = "Workspace" if p.get("kind") == "workspace" else "Dock"
                sub = presets_menu.addMenu(f"📌 {pname} ({pkind})")
                a_open = sub.addAction("📂 Open as New Window(s)")
                a_launch = sub.addAction("🚀 Open & Launch All Items")
                a_replace = sub.addAction("🔄 Load into Current Dock") if p.get("kind") != "workspace" else None
                sub.addSeparator()
                a_del = sub.addAction("🗑️ Delete Preset")
                preset_open_actions[a_open] = pid
                preset_launch_actions[a_launch] = pid
                if a_replace is not None:
                    preset_replace_actions[a_replace] = pid
                preset_delete_actions[a_del] = pid

        menu.addSeparator()

        act_toggle_mode = menu.addAction(
            "↔️ Switch to Horizontal" if self.dock_config.get("orientation") == "vertical" else "↕️ Switch to Vertical"
        )
        act_autofit = menu.addAction("📐 Auto-Fit Size to Items")

        act_on_top = menu.addAction("📌 Always on Top")
        act_on_top.setCheckable(True)
        act_on_top.setChecked(self.dock_config.get("always_on_top", True))

        act_auto_collapse = menu.addAction("✨ Auto-Hide Bar (Icons Only)")
        act_auto_collapse.setCheckable(True)
        act_auto_collapse.setChecked(self.dock_config.get("auto_collapse", True))

        menu.addSeparator()

        size_menu = menu.addMenu("🖼️ Icon Size")
        act_size_sm = size_menu.addAction("Small (32px)")
        act_size_md = size_menu.addAction("Medium (44px)")
        act_size_lg = size_menu.addAction("Large (56px)")

        font_menu = menu.addMenu("🔤 Label & Font")
        act_font_bold = font_menu.addAction("Bold Labels")
        act_font_bold.setCheckable(True)
        act_font_bold.setChecked(bool(self.dock_config.get("font_bold", False)))

        act_font_shadow = font_menu.addAction("Drop Shadow")
        act_font_shadow.setCheckable(True)
        act_font_shadow.setChecked(bool(self.dock_config.get("font_shadow", False)))

        font_menu.addSeparator()
        cur_font_color = (self.dock_config.get("font_color") or "").strip()
        act_font_auto = font_menu.addAction("Auto (Opposite of Theme)")
        act_font_auto.setCheckable(True)
        act_font_auto.setChecked(cur_font_color == "")

        font_color_actions = {}
        for cname, cval in [
            ("White (#FFFFFF)", "#ffffff"),
            ("Black (#000000)", "#000000"),
            ("Soft Silver (#E2E8F0)", "#e2e8f0"),
            ("Sky Blue (#60A5FA)", "#60a5fa"),
            ("Warm Gold (#FBBF24)", "#fbbf24"),
        ]:
            act_fc = font_menu.addAction(cname)
            act_fc.setCheckable(True)
            act_fc.setChecked(cur_font_color.lower() == cval.lower())
            font_color_actions[act_fc] = cval

        font_menu.addSeparator()
        act_font_custom = font_menu.addAction("🎨 Custom Color...")

        theme_menu = menu.addMenu("🎨 Theme & Opacity")
        cur_theme = self.dock_config.get("theme", "dark_slate")
        theme_actions = {}
        for tkey, tmeta in THEMES.items():
            act_t = theme_menu.addAction(tmeta["label"])
            act_t.setCheckable(True)
            act_t.setChecked(tkey == cur_theme)
            theme_actions[act_t] = tkey
        theme_menu.addSeparator()
        cur_bevel = self.dock_config.get("beveled_edge")
        is_beveled = (get_theme(cur_theme).get("radius", 0) > 0) if cur_bevel is None else bool(cur_bevel)
        act_bevel = theme_menu.addAction("✨ Beveled / Rounded Edges")
        act_bevel.setCheckable(True)
        act_bevel.setChecked(is_beveled)
        theme_menu.addSeparator()
        cur_op = float(self.dock_config.get("opacity", 0.94))
        opacity_actions = {}
        for olabel, oval in OPACITY_OPTIONS:
            act_o = theme_menu.addAction(olabel)
            act_o.setCheckable(True)
            act_o.setChecked(abs(cur_op - oval) < 0.03)
            opacity_actions[act_o] = oval

        reuse_menu = menu.addMenu("⚡ Explorer Behavior")
        act_reuse_focus = reuse_menu.addAction("Focus open window (No duplicates) - Default")
        act_reuse_nav = reuse_menu.addAction("Navigate active window if not open")
        act_reuse_focus.setCheckable(True)
        act_reuse_nav.setCheckable(True)
        is_reuse = self.dock_config.get("reuse_explorer", False)
        act_reuse_focus.setChecked(not is_reuse)
        act_reuse_nav.setChecked(is_reuse)

        menu.addSeparator()
        act_rename = menu.addAction("✏️ Rename Dock...")
        act_new_dock = menu.addAction("🗔 New Pin Window...")
        act_ext_setup = menu.addAction("🌐 Browser Extension Setup...")
        menu.addSeparator()
        act_close = menu.addAction("✕ Close Dock")

        self._menu_open = True
        try:
            action = menu.exec(global_pos if global_pos else QCursor.pos())
        finally:
            self._menu_open = False
            if self.should_auto_collapse() and not self.geometry().contains(QCursor.pos()):
                self._leave_timer.start()
        if action == act_add_folder:
            self.browse_and_pin_folder()
        elif action == act_open_all:
            self.open_all_items()
        elif action == act_save_dock_preset:
            self.request_save_dock_preset.emit(self.dock_config)
        elif action == act_save_ws_preset:
            self.request_save_workspace_preset.emit()
        elif action in preset_open_actions:
            self.request_open_preset.emit(preset_open_actions[action], False)
        elif action in preset_launch_actions:
            self.request_open_preset.emit(preset_launch_actions[action], True)
        elif action in preset_replace_actions:
            self.request_replace_preset.emit(self.dock_config.get("id", ""), preset_replace_actions[action])
        elif action in preset_delete_actions:
            self.request_delete_preset.emit(preset_delete_actions[action])
        elif action == act_toggle_mode:
            self.toggle_orientation()
        elif action == act_autofit:
            self.auto_fit_size()
        elif action == act_on_top:
            self.toggle_always_on_top()
        elif action == act_auto_collapse:
            new_ac = not self.dock_config.get("auto_collapse", True)
            self.dock_config["auto_collapse"] = new_ac
            self.dock_changed.emit()
            if not new_ac:
                self._set_hover_expanded(True, animate=True)
            elif not self.geometry().contains(QCursor.pos()):
                self._set_hover_expanded(False, animate=True)
        elif action == act_size_sm:
            self.change_icon_size(32)
        elif action == act_size_md:
            self.change_icon_size(44)
        elif action == act_size_lg:
            self.change_icon_size(56)
        elif action == act_font_bold:
            self.dock_config["font_bold"] = not bool(self.dock_config.get("font_bold", False))
            self._apply_font_opts()
        elif action == act_font_shadow:
            self.dock_config["font_shadow"] = not bool(self.dock_config.get("font_shadow", False))
            self._apply_font_opts()
        elif action == act_font_auto:
            self.dock_config["font_color"] = ""
            self._apply_font_opts()
        elif action in font_color_actions:
            self.dock_config["font_color"] = font_color_actions[action]
            self._apply_font_opts()
        elif action == act_font_custom:
            cur_t = get_theme(self.dock_config.get("theme", "dark_slate"))
            init_hex = (self.dock_config.get("font_color") or "").strip() or get_default_font_color(cur_t)
            picked = QColorDialog.getColor(QColor(init_hex), self, "Select Label Font Color")
            if picked.isValid():
                self.dock_config["font_color"] = picked.name()
                self._apply_font_opts()
        elif action in theme_actions:
            self.dock_config.pop("beveled_edge", None)
            self.set_theme(theme_actions[action])
        elif action == act_bevel:
            self.dock_config["beveled_edge"] = not is_beveled
            self.apply_theme()
            self.dock_changed.emit()
        elif action in opacity_actions:
            self.set_opacity(opacity_actions[action])
        elif action == act_reuse_focus:
            self.dock_config["reuse_explorer"] = False
            self.dock_changed.emit()
        elif action == act_reuse_nav:
            self.dock_config["reuse_explorer"] = True
            self.dock_changed.emit()
        elif action == act_rename:
            self.rename_dock()
        elif action == act_new_dock:
            self.request_new_dock.emit()
        elif action == act_ext_setup:
            self.request_extension_setup.emit()
        elif action == act_close:
            self.close_dock()

    def change_icon_size(self, size):
        self.dock_config["icon_size"] = size
        self.refresh_items_layout()
        self.dock_changed.emit()

    def browse_and_pin_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Pin")
        if folder:
            self.add_item_from_path(folder)

    def add_item_from_path(self, file_path, browser_override=None, title_override=None):
        """Processes a dropped or selected file/folder/URL path and pins it."""
        info = resolve_shortcut_info(file_path)
        item = {
            "id": str(uuid.uuid4()),
            "name": title_override or info["display_name"],
            "original_path": info["original_path"],
            "target_path": info["target_path"],
            "is_shortcut": info["is_shortcut"],
            "is_folder": info["is_folder"],
            "is_url": info.get("is_url", False),
            "arguments": info["arguments"],
        }
        if item["is_url"]:
            chosen = browser_override or self._pick_browser_for_dropped_url()
            if not chosen:
                return
            item["browser"] = chosen
            item["match_mode"] = "smart"

        target_norm = item["target_path"].lower() if item["is_url"] else os.path.normpath(item["target_path"]).lower()
        for existing in self.dock_config.get("items", []):
            ex_t = existing.get("target_path", "")
            existing_target = ex_t.lower() if existing.get("is_url") else os.path.normpath(ex_t).lower()
            if existing_target == target_norm and existing.get("browser") == item.get("browser"):
                return

        self.dock_config.setdefault("items", []).append(item)
        self.refresh_items_layout()
        self.dock_changed.emit()

    def add_browser_tab(self, tab_data):
        """Pins a browser tab sent by the PinDock Browser Bridge extension."""
        url = (tab_data.get("url") or "").strip()
        if not url:
            return
        browser = (tab_data.get("browser") or "chrome").lower()
        instance_id = tab_data.get("instanceId") or ""
        title = (tab_data.get("title") or url).strip()
        match_mode = tab_data.get("matchMode") or "smart"
        favicon_path = save_favicon_data_url(tab_data.get("faviconDataUrl", ""), url=url)

        for existing in self.dock_config.get("items", []):
            if (
                existing.get("is_url")
                and (existing.get("target_path") or "").lower() == url.lower()
                and existing.get("browser") == browser
            ):
                if favicon_path and not existing.get("favicon_path"):
                    existing["favicon_path"] = favicon_path
                    self.refresh_items_layout()
                    self.dock_changed.emit()
                return

        item = {
            "id": str(uuid.uuid4()),
            "name": title,
            "original_path": url,
            "target_path": url,
            "is_shortcut": False,
            "is_folder": False,
            "is_url": True,
            "browser": browser,
            "instance_id": instance_id,
            "match_mode": match_mode,
            "favicon_path": favicon_path,
            "arguments": "",
        }
        self.dock_config.setdefault("items", []).append(item)
        self.refresh_items_layout()
        self.dock_changed.emit()

    def on_item_clicked(self, item_data, force_new_tab=False, silent=False):
        target = item_data.get("target_path") or item_data.get("original_path")
        original = item_data.get("original_path")
        is_folder = item_data.get("is_folder", True)
        is_url = item_data.get("is_url", False)
        reuse_exp = self.dock_config.get("reuse_explorer", False)

        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass

        if is_url:
            browser = item_data.get("browser", "default")
            instance_id = item_data.get("instance_id")
            match_mode = item_data.get("match_mode", "smart")
            if self.browser_bridge is not None:
                status = self.browser_bridge.focus_or_open_tab(
                    target,
                    browser=browser,
                    instance_id=instance_id,
                    match_mode=match_mode,
                    force_new=force_new_tab,
                )
                print(f"[Dock] Clicked URL '{target}' ({browser}) -> {status}")
            else:
                exe = find_browser_exe(browser)
                if exe:
                    import subprocess
                    subprocess.Popen([exe, target])
                else:
                    os.startfile(target)
            return

        if is_folder:
            if target and os.path.exists(target):
                status = focus_or_open_folder(target, reuse_existing=reuse_exp)
                print(f"[Dock] Clicked folder '{target}' -> {status}")
            elif original and os.path.exists(original):
                os.startfile(original)
            elif not silent:
                QMessageBox.warning(self, "Path Not Found", f"Folder not found:\n{target or original}")
        else:
            launch_path = original if (original and os.path.exists(original)) else target
            if not launch_path or not os.path.exists(launch_path):
                if not silent:
                    QMessageBox.warning(self, "File Not Found", f"File or shortcut not found:\n{launch_path}")
                return
            try:
                os.startfile(launch_path)
            except Exception as e:
                print(f"[Dock] os.startfile failed for '{launch_path}': {e}")
                try:
                    import subprocess
                    subprocess.Popen(["cmd.exe", "/c", "start", "", launch_path], shell=False)
                except Exception as ex:
                    if not silent:
                        QMessageBox.warning(self, "Open Failed", f"Could not open:\n{launch_path}\n\n{ex}")

    def on_item_open_new_tab(self, item_data):
        self.on_item_clicked(item_data, force_new_tab=True)

    def open_all_items(self):
        """Opens/focuses every pinned folder, file, and browser tab in this dock."""
        import threading
        import time
        items = list(self.dock_config.get("items", []))
        if not items:
            return

        def worker():
            for it in items:
                try:
                    self.on_item_clicked(it, silent=True)
                    time.sleep(0.18)
                except Exception as e:
                    print(f"[Dock] open_all_items error: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def on_item_browser_change(self, item_data, new_browser):
        for it in self.dock_config.get("items", []):
            if it.get("id") == item_data.get("id"):
                it["browser"] = new_browser
                it["instance_id"] = ""
                break
        self.refresh_items_layout()
        self.dock_changed.emit()

    def on_item_match_mode_change(self, item_data, new_mode):
        for it in self.dock_config.get("items", []):
            if it.get("id") == item_data.get("id"):
                it["match_mode"] = new_mode
                break
        self.dock_changed.emit()

    def on_item_removed(self, item_data):
        items = self.dock_config.get("items", [])
        self.dock_config["items"] = [it for it in items if it.get("id") != item_data.get("id")]
        self.refresh_items_layout()
        self.dock_changed.emit()

    def on_item_rename(self, item_data):
        cur_name = item_data.get("name", "")
        new_name, ok = QInputDialog.getText(self, "Rename Pin", "New Name:", text=cur_name)
        if ok and new_name.strip():
            for it in self.dock_config.get("items", []):
                if it.get("id") == item_data.get("id"):
                    it["name"] = new_name.strip()
                    break
            self.refresh_items_layout()
            self.dock_changed.emit()

    def on_item_move_delta(self, item_data, delta):
        items = self.dock_config.get("items", [])
        idx = next((i for i, it in enumerate(items) if it.get("id") == item_data.get("id")), -1)
        if idx < 0:
            return
        new_idx = max(0, min(len(items) - 1, idx + delta))
        if new_idx == idx:
            return
        moved = items.pop(idx)
        items.insert(new_idx, moved)
        self.refresh_items_layout()
        self.dock_changed.emit()

    def reorder_item(self, item_id, target_index):
        """Moves an item within this dock to target_index (insertion index before removal)."""
        items = self.dock_config.get("items", [])
        old_idx = next((i for i, it in enumerate(items) if it.get("id") == item_id), -1)
        if old_idx < 0:
            return
        if old_idx < target_index:
            target_index -= 1
        target_index = max(0, min(len(items) - 1, target_index))
        if target_index == old_idx:
            return
        moved = items.pop(old_idx)
        items.insert(target_index, moved)
        self.refresh_items_layout()
        self.dock_changed.emit()

    def _compute_drop_index_and_line(self, container_pos):
        """Computes insertion index and visual indicator QRect in items_container coords."""
        widgets = self._ordered_item_widgets()
        if not widgets:
            return 0, None

        is_horiz = self.dock_config.get("orientation", "horizontal") == "horizontal"
        if is_horiz:
            cx = container_pos.x()
            for i, w in enumerate(widgets):
                mid = w.x() + w.width() // 2
                if cx < mid:
                    line_x = max(0, w.x() - 2)
                    return i, (line_x, 4, 2, max(20, self.items_container.height() - 8))
            last = widgets[-1]
            line_x = min(self.items_container.width() - 3, last.x() + last.width() + 1)
            return len(widgets), (line_x, 4, 2, max(20, self.items_container.height() - 8))
        else:
            cy = container_pos.y()
            for i, w in enumerate(widgets):
                mid = w.y() + w.height() // 2
                if cy < mid:
                    line_y = max(0, w.y() - 2)
                    return i, (4, line_y, max(20, self.items_container.width() - 8), 2)
            last = widgets[-1]
            line_y = min(self.items_container.height() - 3, last.y() + last.height() + 1)
            return len(widgets), (4, line_y, max(20, self.items_container.width() - 8), 2)

    def _ordered_item_widgets(self):
        layout = self.items_container.layout()
        if layout is None:
            return []
        res = []
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if isinstance(w, PinItemWidget):
                res.append(w)
        return res

    # --- Robust Drag & Drop from Windows Explorer / Desktop / Internal Reorder ---
    def is_valid_drop(self, mime_data):
        if not mime_data:
            return False
        if mime_data.hasFormat(PINDOCK_ITEM_MIME):
            return True
        if mime_data.hasUrls():
            return True
        if mime_data.hasText():
            txt = mime_data.text().strip().strip('"').strip("'")
            if txt.lower().startswith(("http://", "https://")) or os.path.exists(txt):
                return True
        for fmt in mime_data.formats():
            fl = fmt.lower()
            if "file" in fl or "uri" in fl or "drop" in fl:
                return True
        return False

    def _event_pos_in_container(self, event, source_widget):
        pt = event.position().toPoint()
        if source_widget is not None and source_widget is not self.items_container:
            return source_widget.mapTo(self.items_container, pt)
        if source_widget is None:
            return self.mapTo(self.items_container, pt)
        return pt

    def _update_drop_indicator(self, event, source_widget):
        if not event.mimeData().hasFormat(PINDOCK_ITEM_MIME):
            self.drop_indicator.hide()
            return
        cpos = self._event_pos_in_container(event, source_widget)
        _, rect_tuple = self._compute_drop_index_and_line(cpos)
        if rect_tuple:
            t = get_theme(self.dock_config.get("theme", "dark_slate"))
            self.drop_indicator.setStyleSheet(f"background-color: {t['accent']}; border: none;")
            self.drop_indicator.setGeometry(*rect_tuple)
            self.drop_indicator.show()
            self.drop_indicator.raise_()
        else:
            self.drop_indicator.hide()

    def handle_drag_enter(self, event, source_widget=None):
        if self.is_valid_drop(event.mimeData()):
            self.is_drag_hover = True
            self._leave_timer.stop()
            if not self._is_hover_expanded:
                self._set_hover_expanded(True, animate=True)
            self.update_dock_style()
            self._update_drop_indicator(event, source_widget)
            event.acceptProposedAction()
            event.accept()
        else:
            event.ignore()

    def handle_drag_move(self, event, source_widget=None):
        if self.is_valid_drop(event.mimeData()):
            self._update_drop_indicator(event, source_widget)
            event.acceptProposedAction()
            event.accept()
        else:
            event.ignore()

    def handle_drag_leave(self, event):
        self.is_drag_hover = False
        self.drop_indicator.hide()
        self.update_dock_style()
        event.accept()

    def handle_drop(self, event, source_widget=None):
        self.is_drag_hover = False
        self.drop_indicator.hide()
        self.update_dock_style()

        mime = event.mimeData()

        # 1. Internal drag-and-drop item reordering (same dock or across docks)
        if mime.hasFormat(PINDOCK_ITEM_MIME):
            try:
                payload = json.loads(bytes(mime.data(PINDOCK_ITEM_MIME)).decode("utf-8"))
                src_dock_id = payload.get("dock_id", "")
                item_id = payload.get("item_id", "")
                cpos = self._event_pos_in_container(event, source_widget)
                target_idx, _ = self._compute_drop_index_and_line(cpos)
                my_dock_id = self.dock_config.get("id", "")
                if src_dock_id == my_dock_id:
                    self.reorder_item(item_id, target_idx)
                else:
                    self.request_move_item_across_docks.emit(src_dock_id, item_id, my_dock_id, target_idx)
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return
            except Exception as e:
                print(f"[Dock] Internal reorder error: {e}")
                event.ignore()
                return

        dropped_paths = []
        dropped_urls = []
        if mime.hasUrls():
            for url in mime.urls():
                if url.scheme().lower() in ("http", "https"):
                    dropped_urls.append(url.toString())
                    continue
                loc = url.toLocalFile()
                if loc and os.path.exists(loc):
                    dropped_paths.append(os.path.normpath(loc))
                elif url.path() and os.path.exists(url.path()):
                    dropped_paths.append(os.path.normpath(url.path()))

        if not dropped_paths and not dropped_urls and mime.hasText():
            for line in mime.text().splitlines():
                clean_line = line.strip().strip('"').strip("'")
                if clean_line.lower().startswith(("http://", "https://")):
                    dropped_urls.append(clean_line)
                elif clean_line and os.path.exists(clean_line):
                    dropped_paths.append(os.path.normpath(clean_line))

        for p in dropped_paths:
            try:
                self.add_item_from_path(p)
            except Exception as e:
                print(f"[Dock] Error pinning dropped path '{p}': {e}")

        if dropped_urls:
            chosen_browser = self._pick_browser_for_dropped_url()
            if chosen_browser:
                for u in dropped_urls:
                    try:
                        self.add_item_from_path(u, browser_override=chosen_browser)
                    except Exception as e:
                        print(f"[Dock] Error pinning dropped URL '{u}': {e}")

        if dropped_paths or dropped_urls:
            event.acceptProposedAction()
            event.accept()
        else:
            event.ignore()

    def _pick_browser_for_dropped_url(self):
        """Prompts user which browser a dragged URL belongs to when multiple browsers exist."""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #1e1e24;
                color: #ffffff;
                border: 1px solid #3a3a46;
                padding: 4px;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            QMenu::item { padding: 6px 18px 6px 10px; }
            QMenu::item:selected { background-color: #3b5998; color: #ffffff; }
        """)
        header = menu.addAction("Open this URL with:")
        header.setEnabled(False)
        menu.addSeparator()
        choices = {}
        for key in ("edge", "chrome", "brave", "default"):
            if key == "default" or find_browser_exe(key):
                act = menu.addAction(BROWSER_META[key]["label"])
                choices[act] = key
        chosen = menu.exec(QCursor.pos())
        return choices.get(chosen)

    # Direct Qt drag & drop fallback methods
    def dragEnterEvent(self, event):
        self.handle_drag_enter(event)

    def dragMoveEvent(self, event):
        self.handle_drag_move(event)

    def dragLeaveEvent(self, event):
        self.handle_drag_leave(event)

    def dropEvent(self, event):
        self.handle_drop(event)

    # --- Draggable and Resizable Window Handling ---
    def start_resize(self, mode, global_pos):
        self.resize_mode = mode
        self.resize_start_pos = global_pos
        self.resize_start_geo = self.geometry()

    def perform_drag_or_resize(self, global_pos):
        if self.resize_mode:
            geo = self.resize_start_geo
            dx = global_pos.x() - self.resize_start_pos.x()
            dy = global_pos.y() - self.resize_start_pos.y()

            new_x, new_y, new_w, new_h = geo.x(), geo.y(), geo.width(), geo.height()
            min_w, min_h = 28, 28

            if "right" in self.resize_mode:
                new_w = max(min_w, geo.width() + dx)
            if "bottom" in self.resize_mode:
                new_h = max(min_h, geo.height() + dy)
            if "left" in self.resize_mode:
                proposed_w = geo.width() - dx
                if proposed_w >= min_w:
                    new_w = proposed_w
                    new_x = geo.x() + dx
                else:
                    new_w = min_w
                    new_x = geo.x() + (geo.width() - min_w)
            if "top" in self.resize_mode:
                proposed_h = geo.height() - dy
                if proposed_h >= min_h:
                    new_h = proposed_h
                    new_y = geo.y() + dy
                else:
                    new_h = min_h
                    new_y = geo.y() + (geo.height() - min_h)

            self.setGeometry(new_x, new_y, new_w, new_h)
            self.dock_config["pos_x"] = new_x
            self.dock_config["pos_y"] = new_y
            self.dock_config["width"] = new_w
            self.dock_config["height"] = new_h
            self.dock_changed.emit()
            return True

        if self.is_dragging:
            new_pos = global_pos - self.drag_position
            self.move(new_pos)
            self.dock_config["pos_x"] = new_pos.x()
            self.dock_config["pos_y"] = new_pos.y()
            self.dock_changed.emit()
            return True

        return False

    def apply_resize_cursor(self, mode, target_widget=None):
        if mode in ("left", "right"):
            cur = Qt.CursorShape.SizeHorCursor
        elif mode in ("top", "bottom"):
            cur = Qt.CursorShape.SizeVerCursor
        elif mode in ("top-left", "bottom-right"):
            cur = Qt.CursorShape.SizeFDiagCursor
        elif mode in ("top-right", "bottom-left"):
            cur = Qt.CursorShape.SizeBDiagCursor
        else:
            cur = Qt.CursorShape.ArrowCursor

        self.setCursor(cur)
        if target_widget is not None:
            target_widget.setCursor(cur)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            mode = self.get_resize_mode(event.pos())
            if mode:
                self.start_resize(mode, event.globalPosition().toPoint())
            else:
                self.is_dragging = True
                self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        elif event.button() == Qt.MouseButton.RightButton:
            self.show_dock_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        global_pos = event.globalPosition().toPoint()
        self.bg_frame.set_cursor_pos(self.bg_frame.mapFromGlobal(global_pos))
        if self.perform_drag_or_resize(global_pos):
            event.accept()
            return

        mode = self.get_resize_mode(event.pos())
        self.apply_resize_cursor(mode)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self.is_dragging = False
        self.resize_mode = None
        super().mouseReleaseEvent(event)

    def get_resize_mode(self, pos):
        """Hit test for resize handles around borders and corners."""
        m = self.RESIZE_MARGIN
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()

        left = x <= m
        right = x >= w - m
        top = y <= m
        bottom = y >= h - m

        if top and left:
            return "top-left"
        if top and right:
            return "top-right"
        if bottom and left:
            return "bottom-left"
        if bottom and right:
            return "bottom-right"
        if left:
            return "left"
        if right:
            return "right"
        if top:
            return "top"
        if bottom:
            return "bottom"
        return None
