"""Plugin card payloads. No QWidget or callback supplied by a plugin is used as presentation state."""
from dataclasses import dataclass
from pathlib import Path

from .plugin_icons import decode_catalog_icon, package_icon


def checked_key(key):
    if key is not None and (not isinstance(key, str) or not key.strip()):
        raise ValueError('notice key must be a non-empty string or None')
    return key


@dataclass
class NoticeCard:
    owner: object
    key: str | None
    title: str
    subtitle: str
    position: str
    duration_ms: int | None
    banner: bool
    history: bool
    max_visible: int
    background_opacity: float
    icon: bytes
    actions: tuple
    progress: int | None
    group: str | None
    merge: bool
    on_close: object
    count: int = 1

    def closed(self, reason):
        callback, self.on_close = self.on_close, None
        if callback is not None:
            callback(reason)

    def matches(self, owner, key, group):
        return (self.owner is owner and (key is None or self.key == key)
                and (group is None or self.group == group))

    @property
    def notice_key(self):
        return (self.owner, self.key) if self.key is not None else None

    def revoke(self, reason='replaced'):
        self.actions = ()
        self.closed(reason)

    def primary(self):
        if self.actions:
            self.actions[0][1]()

    def secondary(self):
        if len(self.actions) == 2:
            self.actions[1][1]()

    def fit_actions(self, widget):
        from PySide6.QtCore import Qt
        for index, (label, _) in enumerate(self.actions):
            button = widget.secondary_action if index else widget.action
            full = label.replace('&&', '&')
            width = (widget.width() - 40) // len(self.actions) - 32
            text = button.fontMetrics().elidedText(full, Qt.ElideRight, max(16, width))
            button.setText(text.replace('&', '&&'))
            button.setAccessibleName(full)

    def set_icon(self, label):
        if self.icon:
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QPixmap
            pixmap = QPixmap()
            if pixmap.loadFromData(self.icon, 'PNG'):
                ratio = label.devicePixelRatioF()
                pixmap = pixmap.scaled(label.size() * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pixmap.setDevicePixelRatio(ratio)
                label.setPixmap(pixmap)
                return True
        return False


def make_card(context, guard, *, title, subtitle, key, position, duration_ms, banner, history,
              max_visible, background_opacity, icon, actions, progress, group, merge, on_close):
    if progress is not None and (type(progress) is not int or not 0 <= progress <= 100):
        raise ValueError('Expected progress in 0..100')
    if type(merge) is not bool or (merge and key is None):
        raise ValueError('Merging requires a notice key')
    if on_close is not None and not callable(on_close):
        raise TypeError('Expected a close callback')
    if position not in ('top_left', 'top_right', 'bottom_left', 'bottom_right'):
        raise ValueError('invalid notice position')
    if duration_ms is not None and (type(duration_ms) is not int or
                                    (duration_ms != 0 and not 500 <= duration_ms <= 60000)):
        raise ValueError('notice duration_ms must be 0 or 500..60000')
    if type(max_visible) is not int or not 1 <= max_visible <= 5:
        raise ValueError('notice max_visible must be 1..5')
    if type(background_opacity) not in (int, float) or not 0.4 <= background_opacity <= 1:
        raise ValueError('notice background_opacity must be 0.4..1')
    if type(banner) is not bool or type(history) is not bool or not (banner or history):
        raise ValueError('enable the notice banner, history or both')
    buttons = []
    for item in actions:
        if not isinstance(item, (tuple, list)) or len(item) != 2 or len(buttons) == 2:
            raise ValueError('notice actions must contain at most two (label, callback) pairs')
        label, callback = item
        if not isinstance(label, str) or not label.strip() or not callable(callback):
            raise ValueError('notice action requires a label and a callable')
        buttons.append((label.strip().replace('&', '&&'), guard(callback)))
    data = b''
    if icon:
        data = decode_catalog_icon(package_icon(Path(context._manager.plugins_dir) / context.name, icon))
    return NoticeCard(context._notice_owner, checked_key(key), str(title or context._notice_name), str(subtitle),
                      position, duration_ms, banner, history, max_visible, background_opacity, data, tuple(buttons),
                      progress, checked_key(group), merge, guard(on_close) if on_close else None)
