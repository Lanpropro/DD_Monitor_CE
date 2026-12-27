"""Owned, platform-neutral controls in the tile bottom bar."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import traceback
import weakref

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QSizePolicy, QWidget
from .widget_support import TILE_BAR_HEIGHT


@dataclass
class TileControlContext:
    parent: QWidget
    room: dict
    invalidate_layout: object
    _active: bool = field(default=True, init=False, repr=False)


class TileControl:
    placement = 'center'
    timeline = None

    def __init__(self, widget, *, minimum_width=0, preferred_width=240):
        self.widget = widget
        self.minimum_width = max(0, int(minimum_width))
        self.preferred_width = max(self.minimum_width, int(preferred_width))

    def set_room(self, room):
        pass

    def interaction_active(self):
        return False

    def focus_input(self):
        """Focus this control's input for the host shortcut, if supported."""
        return False

    def shortcut_sequence(self):
        """Return an optional, single-keystroke QKeySequence for this tile."""
        return None

    def activate_shortcut(self):
        pass

    def shutdown(self):
        pass

    def repeat_message(self, event):
        """Send a structured comment using the platform's existing composer checks."""
        return False


@dataclass
class _Entry:
    owner: str
    key: str
    priority: int
    order: int
    wrapper: QWidget
    context: TileControlContext
    control: TileControl
    factory: object


class TileControls:
    def __init__(self, tile, *, on_shutdown=None, floating_parent=None):
        self._tile = weakref.ref(tile)
        self._on_shutdown = on_shutdown
        self.entries = []
        self._waiting = {}
        self._disposed = False
        self._panel = None
        self._bottom_layout_batch_depth = 0
        self._bottom_layout_pending = False
        self._floating = floating_parent is not None
        if self._floating:
            self.widget = self._make_group(floating_parent)
            self.widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            floating_parent.layout().addWidget(self.widget, 1)
            return
        self.widget = self._make_group(tile.bottom)
        self.recording_group = self._make_group(tile.bottom)
        self.spacer = QWidget(tile.bottom)
        self.spacer.setFixedWidth(0)
        self.spacer.hide()
        bar = tile.bottom.layout()
        index = bar.indexOf(tile.status_label) + 1
        bar.insertWidget(index, self.widget)
        bar.insertWidget(index + 1, self.spacer)
        bar.insertWidget(bar.indexOf(tile.save_clip_button), self.recording_group, 0, Qt.AlignVCenter)
        left, right, *other = tile.bottom.contrast_groups
        index = right.index(tile.save_clip_button)
        tile.bottom.contrast_groups = (left, right[:index] + (self.recording_group,) + right[index:], *other)

    @staticmethod
    def _make_group(parent):
        group = QWidget(parent)
        group.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        group.hide()
        layout = QHBoxLayout(group)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        return group

    def room_id(self):
        tile = self._tile()
        return str(tile.room.get('room_id') or '') if tile is not None else ''

    def can_repeat(self, event=None):
        if event and event.get('dm_type') == 1:
            return bool(event.get('emoticon_unique') and self._repeat_message_control() is not None)
        return self._repeat_editor() is not None

    def _repeat_message_control(self):
        if not self._disposed:
            for entry in self.applicable():
                if (entry.control.widget.isEnabled() and
                        type(entry.control).repeat_message is not TileControl.repeat_message):
                    return entry.control
        return None

    def repeat_message(self, event, room_id):
        if not room_id or room_id != self.room_id():
            return False
        if event.get('dm_type') == 1:
            control = self._repeat_message_control()
            return bool(event.get('emoticon_unique') and control is not None and
                        control.repeat_message(dict(event)))
        return self.repeat_text(str(event.get('text') or ''), room_id)

    def _repeat_editor(self):
        if self._disposed:
            return None
        for entry in self.applicable():
            widget = entry.control.widget
            if not widget.isEnabled() or type(entry.control).focus_input is TileControl.focus_input:
                continue
            editors = ([widget] if isinstance(widget, QLineEdit) else widget.findChildren(QLineEdit))
            editors = [editor for editor in editors if editor.window() is widget.window()
                       and editor.isEnabled() and not editor.isReadOnly() and not editor.isHidden()]
            if len(editors) == 1:
                return editors[0]
        return None

    def repeat_text(self, text, room_id):
        if not room_id or room_id != self.room_id():
            return False
        editor = self._repeat_editor()
        if editor is None or len(text) > editor.maxLength():
            return False
        editor.setText(text)
        # Match Enter in the existing composer, including its login/busy checks.
        QApplication.sendEvent(editor, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        QApplication.sendEvent(editor, QKeyEvent(QEvent.KeyRelease, Qt.Key_Return, Qt.NoModifier))
        return True

    @contextmanager
    def batch_bottom_layout(self):
        """Finish the first bar layout after all startup providers have received their room."""
        self._bottom_layout_batch_depth += 1
        try:
            yield
        finally:
            self._bottom_layout_batch_depth -= 1
            self._flush_bottom_layout()

    def _flush_bottom_layout(self):
        if self._bottom_layout_batch_depth or not self._bottom_layout_pending:
            return
        self._bottom_layout_pending = False
        tile = self._tile()
        if tile is not None and not self._disposed:
            wall = tile.parentWidget()
            if hasattr(wall, '_sync_danmaku_controls'):
                wall._sync_danmaku_controls()
            if self._panel is not None:
                self.layout_panel()
            tile._bottom_layout_signature_value = None
            tile._layout_bottom_controls()

    def _active_timeline(self):
        tile = self._tile()
        if (self._disposed or tile.width() < 320 or tile.height() < 140
                or tile.property('pictureInPicture') or tile._replay_view is not None):
            return None
        return next((e.control.timeline for e in self.entries
                     if e.control.timeline is not None and not e.control.widget.isHidden()), None)

    def timeline_height(self):
        timeline = self._active_timeline()
        return timeline.height() if timeline is not None else 0

    def layout_timeline(self):
        active = self._active_timeline()
        for entry in self.entries:
            timeline = entry.control.timeline
            if timeline is not None:
                if timeline is active:
                    timeline.setGeometry(6, 0, max(1, self._tile().bottom.width() - 12), timeline.height())
                timeline.setVisible(timeline is active)

    def invalidate(self):
        if self._floating:
            self.widget.updateGeometry()
            return
        tile = self._tile()
        if tile is not None and not self._disposed:
            self._bottom_layout_pending = True
            self._flush_bottom_layout()

    @staticmethod
    def _sync_video_properties(root, bottom):
        for widget in (root, *root.findChildren(QWidget)):
            for name in ('fullscreen', 'overVideo'):
                widget.setProperty(name, bottom.property(name) if bottom is not None else False)

    def set_panel(self, panel):
        """Move the same controls, keeping drafts and plugin ownership intact."""
        if panel is self._panel:
            return
        tile = self._tile()
        if self._panel is not None:
            self._panel.composer_bar.layout().removeWidget(self.widget)
            self._set_panel_controls_visible(False)
            self._panel._tile_controls = None
        else:
            tile.bottom.layout().removeWidget(self.widget)
        self._panel = panel
        self.widget.hide()
        self._sync_video_properties(self.widget, tile.bottom if panel is None else None)
        if panel is not None:
            self.widget.setParent(panel.composer_bar)
            panel.composer_bar.layout().addWidget(self.widget)
            panel._tile_controls = self
            self.spacer.hide()
            self.layout_panel()
        else:
            self.widget.setParent(tile.bottom)
            bar = tile.bottom.layout()
            bar.insertWidget(bar.indexOf(self.spacer), self.widget)
        if not tile.bottom.property('overVideo'):
            tile.bottom._mask_label_windows(False)
        tile._bottom_layout_signature_value = None
        tile._layout_bottom_controls()

    def _set_panel_controls_visible(self, visible):
        panel = self._panel
        update = getattr(panel, 'set_composer_controls_visible', None)
        if update is None:
            # Plugin send rows own a bar containing only these controls.
            panel.composer_bar.setVisible(visible)
        else:
            update(visible)

    def layout_panel(self):
        if self._panel is not None and not self._disposed:
            panel = self._panel
            targets = getattr(getattr(panel, 'source_picker', None), 'send_targets', None)
            width = max(0, panel.width() - 16)
            if targets is not None and not targets.isHidden():
                width -= targets.width() + panel.composer_bar.layout().spacing()
            fitted = self._allocate(width)
            self._set_panel_controls_visible(bool(fitted))
            self.spacer.hide()

    @staticmethod
    def _input_provider(tile):
        source = getattr(tile, '_plugin_controls', None)
        if source is None or source._disposed:
            return None
        return next((entry for entry in source.applicable()
                     if entry.control.placement == 'center'
                     and type(entry.control).focus_input is not TileControl.focus_input), None)

    @classmethod
    def floating_input(cls, tile, parent):
        """Only duplicate a platform's active chat input, never recording or utility controls."""
        provider = cls._input_provider(tile)
        if provider is None:
            return None
        controls = cls(tile, floating_parent=parent)
        controls.add(provider.owner, provider.key, provider.factory, provider.priority, provider.order)
        if not controls.applicable():
            controls.shutdown()
            return None
        controls.widget.show()
        return controls

    def sync_floating_input(self, room_id, target):
        tile = self._tile()
        provider = self._input_provider(tile)
        if (provider is None or provider.factory is not self.entries[0].factory
                or self.room_id() != room_id or target is not None and tile is not target):
            return False
        if target is not None and self.entries[0].context.room != tile.room:
            self.set_room(tile.room)
        self.widget.setVisible(target is not None)
        return True

    def add(self, owner, key, factory, priority, order, platform=None):
        if self._disposed or any(e.owner == owner and e.key == key for e in self.entries):
            return
        tile = self._tile()
        if platform is not None and tile.room.get('platform') != platform:
            self._waiting[owner, key] = (platform, factory, priority, order)
            return
        self._waiting.pop((owner, key), None)
        wrapper = QWidget(self.widget)
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        ref = weakref.ref(self)

        def invalidate():
            controls = ref()
            if controls is not None and ctx._active:
                controls.invalidate()

        ctx = TileControlContext(wrapper, deepcopy(tile.room), invalidate)
        try:
            control = factory(ctx)
            if not isinstance(control, TileControl) or not isinstance(control.widget, QWidget):
                raise ValueError('tile control factory must return TileControl with a QWidget')
            timeline = control.timeline
            if timeline is not None and (
                    not isinstance(timeline, QWidget) or timeline is control.widget
                    or not 0 < timeline.minimumHeight() == timeline.maximumHeight() <= TILE_BAR_HEIGHT):
                raise ValueError('timeline must be a separate QWidget with a fixed height up to one row')
            control.widget.setParent(wrapper)
            layout.addWidget(control.widget)
            control.widget.setMinimumWidth(0)
            group = self._group(control)
            wrapper.setParent(group)
            if timeline is not None:
                timeline.hide()
                timeline.setParent(control.widget)
            on_bottom = not self._floating and group.parentWidget() is tile.bottom
            self._sync_video_properties(wrapper, tile.bottom if on_bottom else None)
            if timeline is not None and not self._floating:
                timeline.setParent(tile.bottom)
                if not on_bottom:
                    self._sync_video_properties(timeline, tile.bottom)
        except Exception:
            ctx._active = False
            traceback.print_exc()
            wrapper.hide()
            wrapper.deleteLater()
            return
        entry = _Entry(owner, key, priority, order, wrapper, ctx, control, factory)
        self.entries.append(entry)
        self.entries.sort(key=lambda e: (-e.priority, e.order))
        index = 0
        for item in self.entries:
            if item is entry:
                break
            if self._group(item.control) is group:
                index += 1
        group.layout().insertWidget(index, wrapper)
        if self._bottom_layout_batch_depth and control.widget.objectName() == 'DanmakuComposer':
            from .theme import prepare_composer_style
            prepare_composer_style(control.widget)
        self._deliver(entry, tile.room)
        self.invalidate()

    def _deliver(self, entry, room):
        entry.context.room = deepcopy(room)
        try:
            entry.control.set_room(deepcopy(room))
        except Exception:
            traceback.print_exc()

    def set_room(self, room):
        for entry in tuple(self.entries):
            self._deliver(entry, room)
        # add() delivers the current room itself. Existing controls still get
        # every transition so they can clear drafts and cancel requests.
        for (owner, key), (platform, factory, priority, order) in tuple(self._waiting.items()):
            if platform == room.get('platform'):
                self.add(owner, key, factory, priority, order)
        self.invalidate()

    def applicable(self):
        return [e for e in self.entries if not e.control.widget.isHidden()]

    def _group(self, control):
        return self.recording_group if control.placement == 'before_recording' else self.widget

    def shortcut_target(self, combination):
        if self._disposed:
            return None
        for entry in self.applicable():
            if entry.wrapper.isHidden() or not entry.control.widget.isEnabled():
                continue
            try:
                shortcut = entry.control.shortcut_sequence()
                if shortcut is not None and shortcut.count() == 1 and shortcut[0] == combination:
                    return entry.control
            except Exception:
                traceback.print_exc()
        return None

    def allocate(self, width):
        """Fit prioritized minima, then preferred widths, returning group width."""
        if self._panel is not None:
            self.spacer.hide()
            return 0
        return self._allocate(width)

    def allocate_recording_group(self, width):
        return self._allocate(width, group=self.recording_group)

    def _allocate(self, width, *, group=None):
        if self._disposed:
            return 0
        group = self.widget if group is None else group
        entries = [e for e in self.entries if self._group(e.control) is group]
        width = max(0, int(width))
        remaining = width
        selected = []
        sizes = []
        for entry in entries:
            if entry.control.timeline is not None and entry.control.timeline.isHidden():
                continue
            if not entry.control.widget.isHidden() and remaining >= entry.control.minimum_width:
                selected.append(entry)
                sizes.append(entry.control.minimum_width)
                remaining -= entry.control.minimum_width
        for index, entry in enumerate(selected):
            extra = min(remaining, entry.control.preferred_width - sizes[index])
            sizes[index] += extra
            remaining -= extra
        if selected and group is self.widget:
            sizes[0] += remaining
        for entry in entries:
            entry.wrapper.setVisible(entry in selected)
        for entry, size in zip(selected, sizes):
            entry.wrapper.setFixedWidth(size)
        fitted = sum(sizes)
        group.setFixedWidth(fitted)
        group.setVisible(bool(selected))
        if group is self.widget:
            self.spacer.setVisible(bool(selected))
        group.layout().activate()
        return fitted

    def focus_input(self):
        for entry in tuple(self.entries):
            if entry.wrapper.isVisible() and entry.control.widget.isVisible() and entry.control.widget.isEnabled():
                try:
                    if entry.control.focus_input():
                        return True
                except Exception:
                    traceback.print_exc()
        return False

    def interaction_active(self):
        for entry in tuple(self.entries):
            timeline = entry.control.timeline
            if ((entry.control.widget.isVisible() and entry.control.widget.isEnabled())
                    or (timeline is not None and timeline.isVisible() and timeline.isEnabled())):
                try:
                    if entry.control.interaction_active():
                        return True
                except Exception:
                    traceback.print_exc()
        return False

    def remove_owner(self, owner=None):
        for key in tuple(self._waiting):
            if owner is None or key[0] == owner:
                del self._waiting[key]
        for entry in tuple(self.entries):
            if owner is not None and entry.owner != owner:
                continue
            self.entries.remove(entry)
            entry.context._active = False
            entry.context.invalidate_layout = lambda: None
            try:
                entry.control.shutdown()
            except Exception:
                traceback.print_exc()
            try:
                if entry.control.timeline is not None:
                    entry.control.timeline.hide()
                    entry.control.timeline.deleteLater()
                self._group(entry.control).layout().removeWidget(entry.wrapper)
                entry.wrapper.hide()
                entry.wrapper.deleteLater()
            except RuntimeError:
                pass  # Qt already disposed the tile.
        self.invalidate()

    def shutdown(self):
        if self._disposed:
            return
        self._disposed = True
        if self._panel is not None:
            try:
                self._set_panel_controls_visible(False)
                self._panel._tile_controls = None
            except RuntimeError:
                pass  # The wall can destroy the panel before its tiles.
            self._panel = None
        tile = self._tile()
        callback, self._on_shutdown = self._on_shutdown, None
        if callback is not None and tile is not None:
            # Qt deletion can precede collection of a retained Python wrapper.
            callback(tile)
        self.remove_owner()
        if self._floating:
            self.widget.hide()
            self.widget.deleteLater()
            return
        if tile is not None:
            tile.bottom.contrast_groups = tuple(tuple(w for w in group if w is not self.recording_group)
                                                for group in tile.bottom.contrast_groups)
        for widget in (self.widget, self.spacer, self.recording_group):
            try:
                widget.hide()
                parent = widget.parentWidget()
                if parent is not None and parent.layout() is not None:
                    parent.layout().removeWidget(widget)
                widget.deleteLater()
            except RuntimeError:
                pass
        if tile is not None:
            try:
                tile._bottom_layout_signature_value = None
                tile._layout_bottom_controls()
            except RuntimeError:
                pass  # The tile's destroyed signal also calls shutdown.
