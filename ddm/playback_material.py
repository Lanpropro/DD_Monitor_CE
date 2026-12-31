"""Material for the rounded playback popups."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu

from . import theme
from .continuous_corners import source_stylesheet, stylesheet
from .corner_geometry import continuous_path
from .settings_backdrop import apply_blur
from .settings_material import BASE_COLORS, normalize
from .settings_material_paint import glass_tint, sync_text_contrast, window_background_tint


def _glass_opacity(settings):
    values = normalize(settings)
    return values['settings_glass_opacity'] if values['settings_glass_enabled'] else None


def _popup_tint(opacity):
    color = theme.qcolor(BASE_COLORS[theme.is_light()]['background'])
    color.setAlphaF(.84 + .16 * opacity / 100)
    return color


def _popup_settings(popup):
    owner = popup.parentWidget()
    while owner is not None:
        settings = getattr(owner, 'settings', None)
        if isinstance(settings, dict):
            return settings
        owner = owner.parentWidget()
    return None


def paint_playback_popup(popup, painter, rect, radius):
    """Paint a rounded plugin picker using its owning window's material settings."""
    submenu = isinstance(popup.parentWidget(), QMenu)
    opacity = None if submenu else _glass_opacity(_popup_settings(popup) or {})
    color = theme.qcolor(theme.ELEVATED) if opacity is None else _popup_tint(opacity)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(color)
    painter.setPen(QPen(theme.qcolor(theme.BORDER), 1))
    if submenu:
        painter.drawPath(continuous_path(rect, theme.RADIUS_MENU - .5))
    else:
        painter.drawRoundedRect(rect, radius, radius)
    painter.restore()


def refresh_plugin_popups(owner):
    for popup in QApplication.topLevelWidgets():
        if not popup.isVisible():
            continue
        if isinstance(popup, PlaybackSettingsMenu) and popup._material_owner is owner:
            popup._refresh_material()
        elif popup.property('playbackGlassPopup') and _popup_settings(popup) is owner.settings:
            popup.update()


def sync_controls(tile, settings):
    opacity = _glass_opacity(settings)
    if tile.controls.property('playbackGlassOpacity') == opacity:
        return
    tile.controls.setProperty('playbackGlassOpacity', opacity)
    for menu in tile.findChildren(QMenu, options=Qt.FindDirectChildrenOnly):
        if hasattr(menu, '_playback_base_style'):
            style_menu(menu, opacity)


def style_menu(menu, opacity):
    if not hasattr(menu, '_playback_base_style'):
        menu._playback_base_style = source_stylesheet(menu.styleSheet())
        menu.setWindowFlag(Qt.FramelessWindowHint, True)
        menu.setAttribute(Qt.WA_TranslucentBackground)
    # A text-heavy popup needs a readable base over a changing video frame.
    _set_menu_tint(menu, menu._playback_base_style, None if opacity is None else _popup_tint(opacity))


def _set_menu_tint(menu, base_style, color):
    rule = ''
    if color is not None:
        rule = (f'\nQMenu {{ background: rgba({color.red()}, {color.green()}, '
                f'{color.blue()}, {color.alphaF():.3f}); }}')
    styled = stylesheet(base_style + rule)
    if menu.styleSheet() != styled:
        menu.setStyleSheet(styled)


class PlaybackSettingsMenu(QMenu):
    """Anchored settings menu with the host's live blur and background opacity."""

    def __init__(self, parent, *, settings_owner):
        super().__init__(parent)
        self._material_owner = settings_owner
        self._settings_base_style = None
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        theme.signals().changed.connect(self._theme_changed)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_material()

    def _theme_changed(self):
        if self.isVisible():
            self._refresh_material()

    def _refresh_material(self):
        # Submenus share the solid context menu surface, even with glass enabled.
        if isinstance(self.parentWidget(), QMenu):
            return
        if self._settings_base_style is None:
            self._settings_base_style = source_stylesheet(self.styleSheet())
        opacity = _glass_opacity(self._material_owner.settings)
        native_glass = apply_blur(self, opacity is not None)
        self.setProperty('settings_glass_enabled', native_glass)
        self.setProperty('settings_glass_opacity', opacity)
        tint = glass_tint(self, window_background_tint(self)) if native_glass else None
        if tint is not None and tint.alpha() == 0:
            # Windows passes mouse input through fully transparent layered pixels.
            tint.setAlpha(1)
        _set_menu_tint(self, self._settings_base_style, tint)
        sync_text_contrast(self)
