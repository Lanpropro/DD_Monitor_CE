"""Offline fullscreen layout/lifetime regression, not live performance evidence."""
import os
import ctypes
from pathlib import Path
import sys
import time
from contextlib import ExitStack
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QRegion, QResizeEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DDM_NO_SAVE', '1')

from ddm import theme, window_fullscreen
from ddm.app import MainWindow
from ddm.fullscreen_presentation import FullscreenPresentation
from ddm.result_notice import show_result


class HandoffEvents(QObject):
    def __init__(self, target, peers, layer):
        super().__init__()
        self.target = target
        self.peers = peers
        self.layer = layer
        self.super_chats = [tile.video_danmaku.super_chat_overlay for tile in (target, *peers)]
        self.comments_held = []
        self.enter = []
        self.leave = []
        self.native_cover = []
        self.bar_paints = {tile.bottom: 0 for tile in (target, *peers)}
        self.leave_bars_ready = []
        target.installEventFilter(self)
        for peer in peers:
            peer.installEventFilter(self)
        for bar in self.bar_paints:
            bar.installEventFilter(self)

    @staticmethod
    def native_visible(widget):
        return bool(ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(int(widget.internalWinId()))))

    def eventFilter(self, watched, event):
        if watched in self.bar_paints and event.type() == QEvent.Paint:
            self.bar_paints[watched] += 1
        if watched in self.peers and event.type() == QEvent.Hide:
            self.native_cover.append(self.target.isWindow() and self.native_visible(self.target))
        if watched is self.target and watched.isWindow():
            if event.type() == QEvent.Show:
                self.enter.append(all(peer.isVisible() for peer in self.peers))
            elif event.type() == QEvent.Hide:
                self.leave.append(all(peer.isVisible() and self.native_visible(peer) for peer in self.peers))
                self.leave_bars_ready.append(all(self.bar_paints[peer.bottom] > 0
                    for peer in self.peers if peer.isVisible()))
            if event.type() in (QEvent.Show, QEvent.Hide):
                self.comments_held.append(all(not sc.isVisible() for sc in self.super_chats)
                    and (self.layer is None or (self.layer._presentation_changing and not self.layer.window.isVisible())))
        return False

    def detach(self):
        for widget in (self.target, *self.peers):
            widget.removeEventFilter(self)
        for bar in self.bar_paints:
            bar.removeEventFilter(self)


def check_restore_update_order():
    owner = QWidget()
    owner.setAttribute(Qt.WA_DontShowOnScreen)
    bar = QWidget(owner)
    presentation = FullscreenPresentation(owner)
    owner.show()
    try:
        presentation._hold_restore_update()
        assert not owner.updatesEnabled() and not bar.updatesEnabled()
        with patch.object(window_fullscreen, 'client_size_matches', return_value=False) as matches:
            presentation._restore_update_timer.start(0)
            QTest.qWait(40)
            matches.assert_called()
            assert not owner.updatesEnabled(), 'A delayed Resize must not release the old-size backing store'
            matches.return_value = True
            QTest.qWait(40)
        assert owner.updatesEnabled() and bar.updatesEnabled()

        owner.setUpdatesEnabled(False)
        presentation._hold_restore_update()
        presentation._finish_restore_update()
        assert not owner.updatesEnabled(), 'Leave a pre-existing update hold to its owner'
    finally:
        presentation._finish_restore_update()
        owner.close()


def wait_for_quick(ms):
    # Release the GIL for the shared scene graph's Python frameSwapped callback.
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def check_window_capture(window):
    window.setWindowFlag(Qt.WindowStaysOnBottomHint)
    window.showNormal()
    screen = window.screen()
    window.move(screen.availableGeometry().center() - window.rect().center())
    wait_for_quick(250)
    wall = window.wall
    tile = wall.tiles[0]
    player = Mock()
    user32 = ctypes.windll.user32
    user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.GetClassLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
    user32.GetClassLongW.restype = ctypes.c_uint
    user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    main_hwnd, video_hwnd = int(window.winId()), int(tile.video.winId())
    window.players[tile] = player
    try:
        with patch.dict(os.environ):
            os.environ.pop('DDM_FULLSCREEN_WINDOW_CAPTURE', None)
            for state in (Qt.WindowNoState, Qt.WindowMaximized) * 2:
                window.setWindowState(state)
                wait_for_quick(250)
                original_state = window.windowState()
                original_geometry = QRect(window.geometry())
                normal_geometry = QRect(window.normalGeometry())
                original_saved_geometry = window.current_state()['geometry']
                original_wall = QRect(wall.geometry())
                original_panes = [QRect(pane.geometry()) for pane in wall.tiles]
                original_video = QRect(tile.video.geometry())
                original_video_origin = tile.video.mapToGlobal(QPoint())
                original_bar = QRect(tile.bottom.geometry())
                sidebar = window.sidebar
                original_sidebar_size = sidebar.size()
                original_sidebar_policy = sidebar.sizePolicy()
                original_account_rect = QRect(sidebar.account_row.geometry())
                original_rail_rect = QRect(sidebar.navigation.rail.geometry())
                original_max_height = sidebar.maximumHeight()
                original_min_height = sidebar.minimumHeight()
                root = window.centralWidget()
                original_root_size = root.size()
                original_alignment = root.layout().itemAt(root.layout().indexOf(sidebar)).alignment()
                visible = wall.visible_tiles()
                panels = [panel for panel in wall.pane_danmaku.all_panels() if panel.isVisible()]
                show_result(window, '主窗口全屏提示', kind='warning', persistent=True)
                notice = window._result_notice

                enter_native = window_fullscreen.enter
                peers = [pane for pane in (*visible, *panels) if pane is not tile]
                entry_exposures, old_bar_paints, exit_exposures, restored_sizes = [], [], [], []
                restored_paints = []
                exit_bar_modes = []
                sidebar_changes = []
                exit_native = window_fullscreen.exit
                embedded = [peer for peer in visible if peer is not tile and not peer.bottom.isWindow()]

                def covered_by_video(peer):
                    center = peer.geometry().center()
                    hit = wall.childAt(center)
                    return (tile.video.geometry().contains(tile.mapFrom(wall, center))
                            and hit is not None and (hit is tile or tile.isAncestorOf(hit)))

                class RestoreEvents(QObject):
                    def eventFilter(self, watched, event):
                        if watched is tile.video and event.type() == QEvent.Resize and tile.property('fullscreen'):
                            visible_peers = [pane for pane in peers if pane.isVisible()]
                            entry_exposures.append((
                                all(peer in embedded and covered_by_video(peer) for peer in visible_peers),
                                tile.video.mask().boundingRect() == tile.video.rect(), bool(old_bar_paints)))
                        elif (watched is tile and event.type() == QEvent.Paint and tile.bottom.isHidden()
                              and tile.geometry() == original_panes[0]
                              and event.region().intersects(original_bar)):
                            old_bar_paints.append(True)
                        elif watched is window and event.type() == QEvent.Resize:
                            restored_sizes.append(event.size())
                        elif watched is window and event.type() == QEvent.Paint:
                            restored_paints.append((window_fullscreen.client_size_matches(window), root.size()))
                        elif watched is sidebar and event.type() in (QEvent.Resize, QEvent.Hide, QEvent.Show):
                            sidebar_changes.append((event.type(), sidebar.size()))
                        elif watched is tile.video and event.type() == QEvent.Resize:
                            exit_bar_modes.append((tile.bottom.isHidden(), tile.bottom.qt_composited,
                                                   tile.video.size()))
                        elif watched in peers and watched is not window.sidebar and event.type() == QEvent.Show:
                            exit_exposures.append(tile.video.geometry() == original_video or
                                                  (watched in embedded and covered_by_video(watched)))
                        return False

                def enter_with_prepared_video(widget):
                    assert tile.video.geometry() == QRect(QPoint(), widget.screen().size()), (
                        'The selected video must be ready before changing the native frame', tile.video.geometry())
                    assert wall.mapTo(root, QPoint()) == QPoint(), (
                        'The expanded video must start at the client origin before the frame changes')
                    return enter_native(widget)

                def exit_with_prepared_bar(widget, frame):
                    assert tile.bottom.isHidden() and not tile.bottom.qt_composited, (
                        'Prepare the ordinary bar before restoring the native frame')
                    assert not widget.updatesEnabled(), 'Hold main-window paints before restoring the native frame'
                    assert tile.video.geometry() == tile.rect(), 'The video should still cover the fullscreen frame'
                    root = widget.centralWidget()
                    fullscreen_size = root.size()
                    result = exit_native(widget, frame)
                    # The capture shows Win32 returning before Qt delivers the
                    # restored client height. Reproduce that size at the handoff.
                    if state == Qt.WindowMaximized:
                        root.resize(fullscreen_size)
                        def restore_parent_size():
                            root.resize(original_root_size)
                            QCoreApplication.sendEvent(window, QResizeEvent(original_root_size, screen.size()))
                        QTimer.singleShot(0, root, restore_parent_size)
                    return result

                events = RestoreEvents()
                tile.video.installEventFilter(events)
                tile.installEventFilter(events)
                sidebar.installEventFilter(events)
                try:
                    with patch.object(window_fullscreen, 'enter', side_effect=enter_with_prepared_video) as native, \
                            patch.object(user32, 'SetWindowPos', wraps=user32.SetWindowPos) as enter_frame:
                        window._on_fullscreen(tile)
                        assert native.called == (state == Qt.WindowMaximized)
                finally:
                    tile.video.removeEventFilter(events)
                    tile.removeEventFilter(events)
                assert entry_exposures and all(all(checks) for checks in entry_exposures), (
                    'First expanded frame needs full clipping, covered peers and the old bar repainted', entry_exposures)
                wait_for_quick(90)
                assert window.isFullScreen(), 'The capture target must fill the screen itself'
                assert window.geometry() == window.screen().geometry()
                assert window.current_state()['geometry'] == original_saved_geometry
                assert not tile.isWindow() and tile.parentWidget() is wall
                assert int(window.winId()) == main_hwnd and int(tile.video.winId()) == video_hwnd
                assert notice.isVisible() and notice.windowHandle().transientParent() is window.windowHandle()
                assert user32.GetAncestor(video_hwnd, 2) == main_hwnd  # GA_ROOT
                assert tile.video.geometry() == tile.rect() == window.rect(), (
                    tile.video.geometry(), tile.rect(), wall.geometry(), window.rect())
                assert tile.video.mapToGlobal(QPoint()) == window.mapToGlobal(QPoint())
                assert tile.bottom.geometry() == tile.bottom._tile_rect.translated(tile.mapToGlobal(QPoint()))
                assert tile.bottom.windowHandle().transientParent() is window.windowHandle()
                assert not user32.GetClassLongW(int(tile.bottom.winId()), -26) & 0x0800, (
                    'Fullscreen controls must not use the CS_SAVEBITS window class')
                hit = root.childAt(sidebar.geometry().center())
                assert hit is tile or tile.isAncestorOf(hit), 'The live video must cover the original sidebar'
                assert sidebar.isVisible() and sidebar.size() == original_sidebar_size and wall.visible_tiles() == [tile]
                assert all(not panel.isVisible() for panel in panels)
                assert window.players[tile] is player

                for widget in (window, tile.video, *peers):
                    widget.installEventFilter(events)
                try:
                    with patch.object(window, '_refresh_meta', wraps=window._refresh_meta) as refresh_meta, \
                            patch.object(tile.bottom, 'repaint', wraps=tile.bottom.repaint) as repaint, \
                            patch.object(user32, 'SetWindowPos', wraps=user32.SetWindowPos) as exit_frame, \
                            patch.object(window_fullscreen, 'exit', side_effect=exit_with_prepared_bar), \
                            patch.object(tile.presentation_control, 'refresh_moved_overlays',
                                         wraps=tile.presentation_control.refresh_moved_overlays) as repair:
                        tile._move_repaint_timer.start(0)
                        next(shortcut for shortcut in window._window_shortcuts
                             if shortcut.key().toString() == window.shortcuts['restore']).activated.emit()
                        assert window.contentsRect().contains(root.geometry()), (
                            'Restored controls must fit the client before the delayed resize', root.size(), window.size())
                        refresh_meta.assert_not_called()
                        repaint.assert_not_called()
                        repair.assert_called_with(queued=True)
                        wait_for_quick(90)
                        refresh_meta.assert_called()
                finally:
                    for widget in (window, tile.video, *peers):
                        widget.removeEventFilter(events)
                    sidebar.removeEventFilter(events)
                assert exit_bar_modes and all(hidden and not composited and size == original_video.size()
                    for hidden, composited, size in exit_bar_modes), (
                    'The normal video must resize directly to its original slot', state, exit_bar_modes)
                assert tile.video.mapToGlobal(QPoint()) == original_video_origin
                assert not sidebar_changes, ('The sidebar should keep its original layout during fullscreen', sidebar_changes)
                assert sidebar.account_row.geometry() == original_account_rect
                assert sidebar.navigation.rail.geometry() == original_rail_rect
                assert sidebar.maximumHeight() == original_max_height
                assert sidebar.minimumHeight() == original_min_height
                assert sidebar.sizePolicy() == original_sidebar_policy
                assert root.layout().itemAt(root.layout().indexOf(sidebar)).alignment() == original_alignment
                assert exit_exposures and all(exit_exposures), (
                    'Wall panes must stay behind the video until it returns to its slot', exit_exposures)
                assert not window.isFullScreen() and window.windowState() == original_state
                assert window.updatesEnabled()
                assert all(matches and size == original_root_size for matches, size in restored_paints), restored_paints
                assert window.geometry() == original_geometry and wall.geometry() == original_wall
                assert window.normalGeometry() == normal_geometry
                if state == Qt.WindowMaximized:
                    for frame in (enter_frame, exit_frame):
                        assert any(call.args[0] == main_hwnd and call.args[-1] & 0x0100
                                   for call in frame.call_args_list), 'Native frame change copied old client pixels'
                    normal_size = normal_geometry.size()
                    assert normal_size != original_geometry.size(), 'Fixture needs distinct normal and maximized sizes'
                    assert normal_size not in restored_sizes, f'Exit exposed the normal window size: {restored_sizes}'
                assert window.sidebar.isVisible() and wall.visible_tiles() == visible
                assert all(panel.isVisible() for panel in panels)
                assert [pane.geometry() for pane in wall.tiles] == original_panes
                assert int(window.winId()) == main_hwnd and int(tile.video.winId()) == video_hwnd
                assert user32.GetAncestor(video_hwnd, 2) == main_hwnd
                assert window.players[tile] is player and tile.bottom.isVisible() and not tile.bottom.isWindow()
                assert not player.play.called and not player.release.called
                assert notice.isVisible() and notice.windowHandle().transientParent() is window.windowHandle()
                notice.dismiss(animate=False)
            window.settings['windowed_transparent_controls'] = True
            try:
                for peer in visible:
                    peer._layout_areas()
                embedded = [peer for peer in visible if peer is not tile]
                assert embedded and all(peer.bottom.isWindow() and peer.bottom.isVisible() for peer in embedded)
                old_bar_visible = []
                layout_video = tile.presentation_control.layout_video_area

                def layout_during_handoff():
                    if tile.property('fullscreen') and tile.bottom.windowed_overlay:
                        tile.bottom.sync_windowed_visibility()
                        old_bar_visible.append(tile.bottom.isVisible())
                    return layout_video()

                with patch.object(tile.presentation_control, 'layout_video_area', side_effect=layout_during_handoff):
                    window._on_fullscreen(tile)
                assert old_bar_visible and not any(old_bar_visible), 'The old windowed bar remapped over the video'
                assert all(not peer.bottom.isVisible() for peer in embedded)
                peer = embedded[0]
                connecting = embedded[1]
                status = connecting._status_text, connecting._status_detail
                connecting.set_status('连接失败', detail='无法连接直播间' * 40)
                try:
                    connecting.set_status('连接中…')
                    assert peer.pause_overlay.isHidden()
                    with patch.object(peer.pause_overlay, 'raise_', wraps=peer.pause_overlay.raise_) as raise_hidden:
                        window._exit_fullscreen()
                        raise_hidden.assert_not_called()
                    assert connecting.spinner._presentation_scale == 1.0
                    assert connecting.spinner.x() == max(0, (connecting.video.width() - connecting.spinner.width()) // 2)
                finally:
                    connecting.set_status(status[0], detail=status[1])
                assert all(peer.bottom.controls_exposed() for peer in embedded)
                for peer in embedded:
                    assert peer.bottom.geometry() == peer.bottom._tile_rect.translated(peer.mapToGlobal(QPoint()))
            finally:
                window._exit_fullscreen()
                window.settings['windowed_transparent_controls'] = False
                for peer in visible:
                    peer._layout_areas()
    finally:
        window._exit_fullscreen()
        window.players.pop(tile, None)
    print('PASS: capture fullscreen keeps the video under one HWND and restores normal/maximized geometry')


def check_sidebar_arrangements(window):
    window.showNormal()
    wait_for_quick(90)
    root = window.centralWidget()
    sidebar = window.sidebar
    content = window._content
    tile = window.wall.tiles[0]
    original = QRect(window.geometry())
    side, collapsed, hidden = sidebar.side, sidebar.collapsed, sidebar.isHidden()
    try:
        for orientation, fold, hide in (('landscape', False, False), ('landscape', True, False),
                                        ('landscape', False, True), ('portrait', False, False)):
            window._build_arrangement(orientation)
            sidebar.set_collapsed(fold, animate=False)
            sidebar.setVisible(not hide)
            root.layout().activate()
            wait_for_quick(30)
            normal_content, normal_sidebar = QRect(content.geometry()), QRect(sidebar.geometry())
            toggle = sidebar.toggle_button
            can_focus = toggle.isVisible()
            if orientation == 'landscape' and not fold and not hide:
                assert can_focus, 'The expanded sidebar toggle must exercise keyboard traversal'
            if can_focus:
                QApplication.setActiveWindow(window)
                toggle.setFocus(Qt.OtherFocusReason)
                assert QApplication.focusWidget() is toggle
            window._on_fullscreen(tile)
            assert not sidebar.find_shortcut.isEnabled()
            assert sidebar.isHidden() == hide and sidebar.collapsed == fold
            assert sidebar.geometry() == normal_sidebar and tile.video.mapToGlobal(QPoint()) == window.mapToGlobal(QPoint())
            if not hide:
                hit = root.childAt(normal_sidebar.center())
                assert hit is tile or tile.isAncestorOf(hit)
            if can_focus:
                for modifier in (Qt.NoModifier, Qt.ShiftModifier):
                    QTest.keyClick(window.windowHandle(), Qt.Key_Tab, modifier)
                    focus = QApplication.focusWidget()
                    assert focus is not sidebar and (focus is None or not sidebar.isAncestorOf(focus))
                toggle.setFocus(Qt.TabFocusReason)
                assert QApplication.focusWidget() is tile
                QTest.keyClick(window.windowHandle(), Qt.Key_Space)
                assert sidebar.collapsed == fold
            window._exit_fullscreen()
            wait_for_quick(60)
            assert sidebar.isHidden() == hide and sidebar.geometry() == normal_sidebar
            assert sidebar.find_shortcut.isEnabled()
            if can_focus:
                QApplication.setActiveWindow(window)
                toggle.setFocus(Qt.OtherFocusReason)
                assert QApplication.focusWidget() is toggle
            assert content.geometry() == normal_content and root.layout().isEnabled()
        window._build_arrangement('landscape')
        root.layout().activate()
        width = content.width()
        window.resize(window.width() + 60, window.height())
        wait_for_quick(90)
        assert content.width() > width, 'The box layout must respond to subsequent window resizing'
    finally:
        window._exit_fullscreen()
        window.setGeometry(original)
        window._build_arrangement('portrait' if side == 'top' else 'landscape')
        sidebar.set_collapsed(collapsed, animate=False)
        sidebar.setVisible(not hidden)


def check_queued_fullscreen_key(window):
    window.showNormal()
    wait_for_quick(60)
    tile = window.wall.tiles[0]
    post_message = ctypes.windll.user32.PostMessageW
    post_message.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)

    def post_f():
        hwnd = int(window.winId())
        assert post_message(hwnd, 0x0100, 0x46, 0x00210001)
        assert post_message(hwnd, 0x0101, 0x46, 0xc0210001)

    control = window.shortcut_control
    activate = control._activate_shortcut
    received = []
    dispatched = QEventLoop()
    timeout = QTimer(dispatched)
    timeout.setSingleShot(True)
    timeout.setTimerType(Qt.PreciseTimer)
    timeout.timeout.connect(dispatched.quit)

    def observe(sequence):
        received.append((sequence, control._queued_fullscreen_toggle))
        dispatched.quit()
        return activate(sequence)

    def wait_for_dispatch(count):
        # Qt may deliver the shortcut during the toggle or after a slow repaint.
        if len(received) < count:
            timeout.start(1000)
            dispatched.exec()
            timeout.stop()
        assert len(received) >= count, f'Timed out waiting for F #{count}: {received}'

    with ExitStack() as stack:
        stack.enter_context(patch.object(window, '_tile_under_cursor', return_value=tile))
        stack.enter_context(patch.object(control, '_activate_shortcut', observe))
        # PostMessage supplies only VK_F. Qt also reads the receiving thread's
        # modifier state, which can still contain e.g. Shift on a private desktop.
        user32 = ctypes.windll.user32
        saved = (ctypes.c_ubyte * 256)()
        if not user32.GetKeyboardState(saved):
            raise ctypes.WinError()
        plain = type(saved).from_buffer_copy(saved)
        # Shift/Ctrl/Alt, Windows keys and the left/right modifier variants.
        for key in (0x10, 0x11, 0x12, 0x5B, 0x5C, *range(0xA0, 0xA6)):
            plain[key] = 0
        if not user32.SetKeyboardState(plain):
            raise ctypes.WinError()
        stack.callback(user32.SetKeyboardState, saved)

        post_f()
        assert window._handle_shortcut(window.shortcuts['focus'])
        QApplication.setActiveWindow(window)
        wait_for_dispatch(1)
        assert received == [('F', True)], received
        assert window.isFullScreen(), 'F queued during a toggle was replayed'
        QApplication.setActiveWindow(window)
        post_f()
        wait_for_dispatch(2)
        assert received == [('F', True), ('F', False)], received
        assert not window.isFullScreen(), 'A fresh native F must exit fullscreen'
        assert window._handle_shortcut(window.shortcuts['focus'])
        QApplication.setActiveWindow(tile.bottom)
        assert QApplication.activeWindow() is tile.bottom
        QTest.keyClick(tile.bottom.windowHandle(), Qt.Key_Escape)
        assert not window.isFullScreen(), 'Escape must still work while the fullscreen bar is active'
    print('PASS: stale native fullscreen keys are consumed and fresh keys and Escape remain available')


def main():
    app = QApplication(sys.argv)
    if app.platformName() != 'windows':
        print('SKIP: native promotion/teardown is checked with the Windows Qt backend; qoffscreen has no HWNDs')
        return
    check_restore_update_order()
    app.setStyleSheet(theme.qss())
    rooms = [dict(room_id=str(9800+i), uname=f'Fixture {i}', live=False) for i in range(9)]
    with ExitStack() as stack:
        for name in ('start_all', 'start_tile', 'refresh_status', 'refresh_stats',
                     'refresh_account', 'load_room_avatars', 'load_cached_avatars', 'sync_danmaku',
                     'load_cached_covers', '_check_startup_update', '_check_startup_plugins'):
            stack.enter_context(patch.object(MainWindow, name, Mock()))
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id='3x3',
                            state={'plugins_enabled': [], 'settings': {
                                'close_behavior': 'exit', 'fullscreen_auto_hide_controls': False,
                                'windowed_transparent_controls': False, 'windowed_auto_hide_controls': False,
                                'wall_seamless': False}})
        window.setGeometry(-9000, -9000, 1200, 700)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
        window._upgrade_fullscreen_quality = lambda tile: False
        # Use the real promotion, with its final rectangle kept off the user's screen.
        presentation = window._fullscreen_presentation
        enter = presentation.enter
        area = QRect(-15000, -15000, 1600, 900)
        stack.enter_context(patch.object(presentation, 'enter', side_effect=lambda tile: enter(tile, area)))
        window.show()
        app.processEvents()
        layer = window.wall.ensure_quick_danmaku_layer()
        now = int(time.time())
        for tile in (window.wall.tiles[0], window.wall.tiles[4]):
            owner = tile.video_danmaku
            owner.set_active(True)
            owner.set_enabled(True)
            assert owner.add_event({'text': 'Local handoff fixture'})
            owner.set_super_chats([dict(kind='super_chat', id='local-sc', uid='1', uname='Local SC',
                price=30, message='Local handoff SC', start_time=now, end_time=now+120)])
        wait_for_quick(180)
        assert window.wall.tiles[0].video_danmaku.super_chat_overlay.isVisible()
        if layer is not None:
            assert layer.items, 'Shared layer fixture did not receive its comments'
        try:
            tiles = list(window.wall.tiles)
            native = app.platformName() == 'windows'
            video_handles = [int(tile.video.winId()) for tile in tiles] if native else None
            handles = int(window.winId()) if native else None
            main_geometry = QRect(window.geometry())
            wall_geometry = QRect(window.wall.geometry())
            pane_geometries = [QRect(tile.geometry()) for tile in tiles]
            sidebar_geometry = QRect(window.sidebar.geometry())
            before_windows = set(QApplication.topLevelWidgets())
            players = {tile: Mock() for tile in tiles}
            window.players = dict(players)
            # Exercise the restore path with an already-created, now hidden native indicator.
            tiles[3].pause_overlay.start()
            tiles[3].pause_overlay.stop()
            for target in (tiles[4], tiles[0], tiles[1], tiles[8]):
                handoff = HandoffEvents(target, [tile for tile in tiles if tile is not target], layer)
                bar = target.bottom
                set_fullscreen = bar.set_fullscreen
                original_video_rect = QRect(target.video.geometry())
                rebuilt = []

                def rebuild_after_video(enabled, **kwargs):
                    if enabled != bar.property('fullscreen'):
                        video = target.video
                        assert video.isVisible() and handoff.native_visible(video), 'Video must be visible before rebuilding the bar'
                        assert video.geometry() == (target.rect() if enabled else original_video_rect)
                        assert bar.isHidden(), 'Previous bottom bar must stay hidden during its rebuild'
                        rebuilt.append(enabled)
                    return set_fullscreen(enabled, **kwargs)

                with patch.object(window.wall, 'relayout', wraps=window.wall.relayout) as relayout, \
                        patch.object(bar, 'set_fullscreen', side_effect=rebuild_after_video):
                    window._on_fullscreen(target)
                    assert relayout.call_count == 0, 'Independent fullscreen must not relayout the playback wall'
                assert handoff.enter and all(handoff.enter), 'Peers disappeared before the presentation was shown'
                assert handoff.native_cover and all(handoff.native_cover), 'Peers hidden before fullscreen HWND became visible'
                assert window.wall.visible_tiles() == [target]
                assert window._fullscreen_tile is target and window.sidebar.isVisible()
                assert target.isWindow() and target.geometry() == area
                assert rebuilt == [True]
                assert bar.isVisible() and bar.windowOpacity() == 1.0
                assert bar.geometry() == bar._tile_rect.translated(area.topLeft())
                user32 = ctypes.windll.user32
                user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.GetWindow.restype = ctypes.c_void_p
                assert user32.GetWindow(int(target.winId()), 4) == handles, 'Presentation must remain owned by the app'
                assert target.parentWidget() is window.wall
                assert all(shortcut.parent() is target for shortcut in window._window_shortcuts)
                wait_for_quick(80)
                assert window.geometry() == main_geometry and window.wall.geometry() == wall_geometry
                assert window.sidebar.geometry() == sidebar_geometry
                assert all(tile.geometry() == original for tile, original in zip(tiles, pane_geometries) if tile is not target)
                if app.platformName() == 'offscreen':
                    before = target.volume
                    next(shortcut for shortcut in window._window_shortcuts
                         if shortcut.key().toString() == 'Up').activated.emit()
                    assert target.volume == before + 10, 'Shortcuts must belong to the independent presentation'
                assert not [w for w in set(QApplication.topLevelWidgets())-before_windows if isinstance(w, QLabel)]
                handoff.bar_paints = dict.fromkeys(handoff.bar_paints, 0)
                target.bottom.setUpdatesEnabled(False)
                peer = tiles[3]
                peer.set_buffering(True)
                assert peer.isHidden() and not peer.spinner.isHidden()
                assert peer.pause_overlay.isHidden() and peer.pause_overlay.internalWinId()
                with patch.object(window.wall, 'relayout', wraps=window.wall.relayout) as relayout, \
                        patch.object(peer.pause_overlay, 'raise_', wraps=peer.pause_overlay.raise_) as raise_pause, \
                        patch.object(peer.spinner, 'raise_', wraps=peer.spinner.raise_) as raise_spinner, \
                        patch.object(bar, 'set_fullscreen', side_effect=rebuild_after_video):
                    window._exit_fullscreen()
                    assert relayout.call_count == 0, 'Restoring the original rectangle must not relayout the wall'
                    assert not raise_pause.called, 'Do not restack a hidden native indicator on an unchanged peer'
                    assert raise_spinner.called and peer.spinner.isVisible(), 'Show buffering that began during fullscreen'
                peer.set_buffering(False)
                assert rebuilt == [True, False] and bar.isVisible()
                assert handoff.leave and all(handoff.leave), 'Presentation disappeared before peers were restored'
                assert handoff.leave_bars_ready and all(handoff.leave_bars_ready), 'Presentation disappeared before restored bars painted'
                assert handoff.bar_paints[target.bottom] > 0, 'Restored target bar was left for a later event loop'
                assert handoff.comments_held and all(handoff.comments_held), 'Peer comments or SC leaked during presentation transfer'
                if layer is not None:
                    assert not layer._presentation_changing
                for tile in (tiles[0], tiles[4]):
                    assert [chat['id'] for chat in tile.video_danmaku.super_chats] == ['local-sc']
                handoff.detach()
                assert window.wall.visible_tiles() == tiles, 'Every pane must be visible on return, without staggered reveal'
                assert not window.wall._pending_reveal and not window.wall._defer_show
                assert not window.wall._fullscreen_layout_pending
                assert window.centralWidget().updatesEnabled()
                assert target.bottom.updatesEnabled()
                assert window.centralWidget().layout().isEnabled() and window.wall.grid.isEnabled()
                assert window.sidebar.isVisible() and window.wall.layout_id == '3x3'
                assert window.wall.tiles == tiles and window.players == players
                assert [tile.geometry() for tile in tiles] == pane_geometries
                assert not target.isWindow() and all(shortcut.parent() is window for shortcut in window._window_shortcuts)
                if native:
                    assert int(window.winId()) == handles
                    assert [int(tile.video.winId()) for tile in tiles] == video_handles
            tiles[7].hide()
            cutout = QRegion(10, 20, 100, 75)
            window.wall.set_free_overlay_region(cutout)
            window._on_fullscreen(tiles[0])
            if layer is not None:
                assert layer._child_occlusion.isEmpty()
            window._exit_fullscreen()
            if layer is not None:
                assert layer._child_occlusion == cutout
            window.wall.set_free_overlay_region(QRegion())
            assert not tiles[7].isVisible(), 'A previously hidden pane must stay hidden on return'
            tiles[7].show()
            window._on_fullscreen(tiles[0])
            window.hide()
            app.processEvents()
            assert not tiles[0].isVisible(), 'Hiding the app must hide its independent presentation'
            window.show()
            app.processEvents()
            assert tiles[0].isVisible() and window._fullscreen_tile is tiles[0]
            for player in players.values():
                assert not player.play.called and not player.release.called
            window.players.clear()
            window._exit_fullscreen()
            wall = window.wall
            wall.pane_danmaku.apply({7: tiles[1], 8: tiles[0]})
            panels = tuple(wall.pane_danmaku.panels.values())
            assert len(panels) == 2
            for panel in panels:
                assert panel.isVisible()
                panel.add_event({'kind': 'danmaku', 'uname': 'Offline', 'text': 'Chat handoff fixture'})
            app.processEvents()
            viewports = [panel.body.viewport() for panel in panels]
            panel_text = [panel.body.toPlainText() for panel in panels]
            assert all('Chat handoff fixture' in content for content in panel_text)
            window._on_fullscreen(tiles[0])
            assert not any(panel.isVisible() for panel in panels), 'Uncovered chat follows the existing handoff'
            window._exit_fullscreen()

            # Simulate fullscreen covering its owner while both windows stay off-screen.
            area.moveTopLeft(main_geometry.topLeft())

            class PanelHandoff(QObject):
                def __init__(self):
                    super().__init__()
                    self.hidden = []

                def eventFilter(self, watched, event):
                    if event.type() == QEvent.Hide:
                        self.hidden.append(watched)
                    return False

            chat_handoff = PanelHandoff()
            for widget in (*panels, *viewports):
                widget.installEventFilter(chat_handoff)
            try:
                for _ in range(2):
                    window._on_fullscreen(tiles[0])
                    assert all(viewport.isVisible() for viewport in viewports), 'Covered chat must stay visible'
                    window._exit_fullscreen()
                    assert all(viewport.isVisible() for viewport in viewports)
                    assert [panel.body.toPlainText() for panel in panels] == panel_text
                assert not chat_handoff.hidden, 'Covered chat must not be hidden during the handoff'
            finally:
                for widget in (*panels, *viewports):
                    widget.removeEventFilter(chat_handoff)
            with patch.object(presentation, 'enter', enter):
                check_window_capture(window)
                check_queued_fullscreen_key(window)
                check_sidebar_arrangements(window)
            window._on_fullscreen(tiles[0])
        finally:
            # Release stored focus while fixture buttons are still alive;
            # native Qt can otherwise deliver FocusOut during deferred deletion.
            for owner in (window, *window.wall.tiles):
                focused = owner.focusWidget()
                if focused is not None:
                    focused.clearFocus()
            window.close()
            assert window._fullscreen_presentation.tile is None and not tiles[0].isWindow()
            app.processEvents()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    print('PASS: visible wall handoff, shared comments held during transfer, no wall relayout, original panes, shortcuts and HWND/player continuity')


if __name__ == '__main__':
    main()
