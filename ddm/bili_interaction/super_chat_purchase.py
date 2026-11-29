"""Room-bound Super Chat editor and explicit purchase confirmation."""
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from ddm.ui import ActionButton
from . import super_chat_api as api
from .gift_api import format_battery
from .workers import Request, request_message, start_worker


def _cost_text(tier):
    return f'{format_battery(tier.cost)} 电池'


def _duration_text(seconds):
    if seconds % 3600 == 0:
        return f'{seconds // 3600} 小时'
    if seconds % 60 == 0:
        return f'{seconds // 60} 分钟'
    return f'{seconds} 秒'


class SuperChatPurchaseDialog(QDialog):
    def __init__(self, room, session, snapshot, coordinator, parent):
        super().__init__(parent)
        self.setWindowTitle('发送醒目留言（SC）')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(440, 320)
        self.room_id = room['room_id']
        self.room_name = str(room.get('uname') or '')
        self.session, self.snapshot, self.coordinator = session, snapshot, coordinator
        self.offer = None
        self._load_worker = self._send_worker = self._confirmation = None
        self._closed = self._locked = False
        self._token = (id(self), 0, snapshot.generation)

        layout = QVBoxLayout(self)
        self.room_label = QLabel(self._room_text(self.room_id), textFormat=Qt.PlainText, wordWrap=True)
        layout.addWidget(self.room_label)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText('输入醒目留言')
        self.editor.setAccessibleName('醒目留言内容')
        self.editor.setTabChangesFocus(True)
        self.editor.textChanged.connect(self._update)
        layout.addWidget(self.editor, 1)

        row = QHBoxLayout()
        self.tiers = QComboBox()
        self.tiers.setAccessibleName('醒目留言档位')
        self.tiers.addItem('选择档位', None)
        self.tiers.currentIndexChanged.connect(self._update)
        row.addWidget(self.tiers, 1)
        self.length = QLabel()
        row.addWidget(self.length)
        layout.addLayout(row)
        self.feedback = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        layout.addWidget(self.feedback)

        row = QHBoxLayout()
        self.refresh_button = ActionButton('刷新档位与余额')
        self.refresh_button.clicked.connect(self.load)
        row.addWidget(self.refresh_button)
        row.addStretch(1)
        self.close_button = ActionButton('关闭')
        self.close_button.clicked.connect(self.reject)
        row.addWidget(self.close_button)
        self.buy_button = QPushButton('确认购买…')
        self.buy_button.setObjectName('PrimaryButton')
        self.buy_button.setAutoDefault(False)
        self.buy_button.clicked.connect(self._confirm)
        row.addWidget(self.buy_button)
        layout.addLayout(row)

        coordinator.busyChanged.connect(self._update)
        coordinator.completed.connect(self._sent)
        self._update()

    def _room_text(self, room_id):
        return f'{self.room_name}（直播间 {room_id}）' if self.room_name else f'B 站直播间 {room_id}'

    def load(self):
        if self._closed or self._locked or self._load_worker is not None or self.coordinator.busy:
            return
        self.offer = None
        self.tiers.clear()
        self.tiers.addItem('选择档位', None)
        self.feedback.setText('正在读取当前直播间的档位和电池余额…')
        room = self.room_id
        worker = self._load_worker = Request(self._token, lambda cookies: api.load_offer(room, cookies=cookies),
                                              cookies=self.snapshot.values, account_generation=self.snapshot.generation)
        worker.completed.connect(self._loaded)
        worker.failed.connect(self._load_failed)
        self._update()
        start_worker(worker)

    @Slot(object, object)
    def _loaded(self, _token, offer):
        self._load_worker = None
        if self._closed:
            return
        self.offer = offer
        self.room_label.setText(self._room_text(offer.room_id))
        for tier in offer.tiers:
            self.tiers.addItem(f'{_cost_text(tier)} · {_duration_text(tier.seconds)}', tier)
        self._update()

    @Slot(object, object)
    def _load_failed(self, _token, error):
        self._load_worker = None
        if not self._closed:
            self.feedback.setText(request_message(error))
            self._update()

    def _update(self, *_args):
        tier = self.tiers.currentData()
        message = self.editor.toPlainText()
        count = api.message_length(message)
        self.length.setText(f'{count}/{tier.limit}' if tier else '')
        idle = not (self._closed or self._locked or self.coordinator.busy or self._send_worker or self._confirmation)
        self.refresh_button.setEnabled(idle and self._load_worker is None)
        self.tiers.setEnabled(idle and self.offer is not None)
        self.editor.setReadOnly(not idle)
        self.close_button.setEnabled(self._send_worker is None)
        self.buy_button.setEnabled(bool(idle and self.offer and tier and message.strip()
                                        and count <= tier.limit and tier.cost <= self.offer.wallet))
        self.buy_button.setText(f'确认购买 {_cost_text(tier)}…' if tier else '确认购买…')
        if idle and self.offer:
            balance = f'剩余 {format_battery(self.offer.wallet)} 电池'
            if tier and tier.cost > self.offer.wallet:
                balance += '，余额不足'
            self.feedback.setText(balance)

    def _confirm(self):
        if not self.buy_button.isEnabled():
            return
        offer, tier, message = self.offer, self.tiers.currentData(), self.editor.toPlainText()
        box = self._confirmation = QMessageBox(QMessageBox.Question, '确认发送醒目留言',
            f'{self._room_text(offer.room_id)}\n花费 {_cost_text(tier)}，展示 {_duration_text(tier.seconds)}',
            QMessageBox.Cancel, self)
        box.setTextFormat(Qt.PlainText)
        box.setInformativeText(message)
        box.button(QMessageBox.Cancel).setText('取消')
        confirm = box.addButton('购买并发送', QMessageBox.AcceptRole)
        box.setDefaultButton(QMessageBox.Cancel)
        box.finished.connect(lambda _result: self._confirmed(box, confirm, offer, tier, message))
        self._update()
        box.open()

    def _confirmed(self, box, confirm, offer, tier, message):
        approved = box.clickedButton() is confirm
        self._confirmation = None
        box.deleteLater()
        self._update()
        if self._closed or not approved or not self.buy_button.isEnabled():
            return
        latest = self.session.snapshot()
        if not latest or latest.generation != self.snapshot.generation:
            self.discard()
            return
        room = self.room_id

        def submit(cookies):
            return api.send_super_chat(room, offer, tier, message, cookies=cookies, still_current=worker.still_current)

        worker = Request(self._token, submit, cookies=latest.values,
                         account_generation=latest.generation, require_device=True)
        worker.deviceReady.connect(self.session.publish_device)
        self._send_worker = worker
        self.feedback.setText('正在提交醒目留言…')
        self.coordinator.submit(worker, self._token, debit=tier.cost)
        self._update()

    @Slot(object, object, object)
    def _sent(self, token, result, error):
        if self._closed or token != self._token:
            return
        self._send_worker = None
        if result is not None:
            self._locked = True
            self.feedback.setText('订单已受理，留言展示以 B 站审核结果为准。' if result.pending
                                  else 'B 站已确认订单，留言展示以直播间为准。')
        elif error is not None:
            self._locked = bool(getattr(error, 'uncertain', False))
            self.offer = None
            self.feedback.setText(request_message(error, sending=True))
        self._update()

    def discard(self):
        self._closed = True
        if self._confirmation is not None:
            self._confirmation.reject()
        for worker in (self._load_worker, self._send_worker):
            if worker is not None:
                worker.cancel()
        super().reject()

    def done(self, result):
        if not self._closed and self._send_worker is not None:
            return
        self._closed = True
        if self._load_worker is not None:
            self._load_worker.cancel()
        super().done(result)
