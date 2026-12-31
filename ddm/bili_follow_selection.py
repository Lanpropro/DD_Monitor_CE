"""Resolve only checked Bilibili follows after a batch denial, on the existing page."""
import math
import time

import requests
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Slot
from PySide6.QtWidgets import QLabel

from . import bili
from .ui.basics import ActionButton


class _Lookup(QThread):
    def __init__(self, owner, uid, revision):
        super().__init__(owner)
        self.uid = uid
        self.revision = revision
        self.room = None
        self.error = ""
        self.retry_until = 0

    def check(self):
        if self.isInterruptionRequested() or self.revision != bili._LOGIN_REVISION:
            raise bili.Cancelled()

    def run(self):
        try:
            with bili._FOLLOW_IMPORT:
                self.check()
                self.room = bili.single_follow_room(self.uid, check=self.check)
        except bili.Cancelled:
            self.error = "已停止识别"
        except bili.RequestPaused as error:
            self.retry_until = time.monotonic() + error.remaining
            self.error = "B 站要求网页验证，请先完成验证。" if error.verification else "单人查询也受限，请稍后继续。"
        except bili.FollowLoginRequired:
            self.error = "登录已失效，请重新登录。"
        except (bili.RoomLookupError, requests.RequestException, ValueError):
            self.error = "未能获取直播间信息，请稍后继续。"


class SelectedFollowLookup(QObject):
    INTERVAL = 2.0

    def __init__(self, page, owner, read):
        super().__init__(page)
        self.page = page
        self.owner = owner
        self.read = read
        self.worker = None
        self.discard = False
        self.paused = ""
        self.next_at = read.retry_until
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._dispatch)
        self.notice = QLabel("批量查询受限，勾选后将逐个识别。", page)
        self.notice.setObjectName("SettingsHint")
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        self.toggle = ActionButton("暂停识别", page)
        self.toggle.setAutoDefault(False)
        self.toggle.clicked.connect(self._toggle)
        self.toggle.hide()
        page.secondary_actions.addWidget(self.notice, 1)
        page.secondary_actions.addWidget(self.toggle)

    def stop(self):
        self.timer.stop()
        bili._FOLLOW_SELECTION_WAITING.clear()
        if self.worker:
            self.discard = True
            self.worker.requestInterruption()

    def _toggle(self):
        if not self.paused:
            self.stop()
            self.paused = "已暂停，可保存待识别账号。"
        else:
            self.paused = ""
        self.page._update_header()

    def _active(self):
        if self.read.revision != bili._LOGIN_REVISION:
            self.stop()
            self.page.import_button.setEnabled(False)
            self.toggle.hide()
            self.notice.setText("账号已切换，请重新读取。")
            return False
        return self.page.isVisible() and not self.owner._closing

    def sync(self, chosen):
        waiting = [row for row in chosen if not row["room_id"]]
        if not self._active():
            return
        if self.worker and not any(row["uid"] == self.worker.uid for row in waiting):
            self.stop()
        self.toggle.setVisible(bool(waiting))
        self.toggle.setText("继续识别" if self.paused else "暂停识别")
        if not waiting or self.paused:
            self.stop()
            message = self.paused or (f"已选的 {len(chosen)} 位主播可直接添加。" if chosen else
                                      "批量查询受限，勾选待识别账号即可逐个查询。")
        else:
            # Leave the first request after cooldown to the user, not avatar enrichment.
            bili._FOLLOW_SELECTION_WAITING.set()
            self.page.import_button.setText("等待识别")
            self.page.import_button.setEnabled(False)
            seconds = math.ceil(self.next_at - time.monotonic())
            if seconds > 0:
                message = f"已选 {len(waiting)} 人待识别，{seconds} 秒后自动继续。"
            else:
                message = f"正在逐个识别，还剩 {len(waiting)} 人。取消勾选即可移出队列。"
            if not self.worker and not self.timer.isActive():
                self.timer.start(200)
        if self.read.cache_error:
            message += " 缓存保存失败，本次结果仍可用。"
        self.notice.setText(message)

    @Slot()
    def _dispatch(self):
        if not self._active() or self.paused or self.worker:
            return
        remaining = self.next_at - time.monotonic()
        if remaining > 0:
            self.timer.start(math.ceil(min(1, remaining) * 1000))
            self.sync(self.page.selected())
            return
        row = next((row for row in self.page.selected() if not row["room_id"]), None)
        if not row:
            return
        self.discard = False
        worker = self.worker = _Lookup(self.owner, row["uid"], self.read.revision)
        running = self.owner._platform_info_running
        running.add(worker)
        worker.finished.connect(lambda: running.discard(worker))
        worker.finished.connect(self._finished)
        worker.finished.connect(worker.deleteLater)
        self.notice.setText("正在查询已勾选的主播，请稍候。")
        worker.start()

    @Slot()
    def _finished(self):
        worker, self.worker = self.worker, None
        self.next_at = max(time.monotonic() + self.INTERVAL, worker.retry_until)
        if not self._active():
            return
        row = next((row for row in self.page.selected() if row["uid"] == worker.uid), None)
        if not row or self.paused or self.discard:
            self.page._update_header()
            return
        if worker.error:
            self.paused = worker.error
            self.page._update_header()
            return
        cache = self.read.cache
        if worker.room is None:
            cache.pending.pop(worker.uid, None)
            updated = dict(row, no_live_room=True)
        else:
            cache.rooms[worker.uid] = [worker.room["room_id"], int(time.time())]
            updated = dict(row, **worker.room)
        try:
            cache.save()
        except (OSError, RuntimeError, ValueError):
            self.read.cache_error = True
        self.page.update_account(updated)
