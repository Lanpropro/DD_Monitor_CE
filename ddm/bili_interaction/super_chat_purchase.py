"""Room-bound Super Chat editor and explicit purchase confirmation."""
import re

from PySide6.QtCore import QRegularExpression, QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from ddm import bili, theme
from ddm.playback_controls import RefreshButton
from ddm.super_chat_avatar import SuperChatAvatar
from ddm.super_chat_widgets import SuperChatAvatarView
from ddm.ui import ActionButton, ElidedLabel
from . import super_chat_api as api
from .gift_api import format_battery
from .super_chat_draft import SuperChatDraftPreview
from .workers import Request, request_message, start_worker


def _cost_text(tier, battery_amount=None):
    return f'{format_battery(tier.cost) if battery_amount is None else battery_amount} 电池'


def _duration_text(seconds):
    if seconds % 3600 == 0:
        return f'{seconds // 3600} 小时'
    if seconds % 60 == 0:
        return f'{seconds // 60} 分钟'
    return f'{seconds} 秒'


def _scroll_content(layout):
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    content = QWidget()
    body = QVBoxLayout(content)
    body.setContentsMargins(0, 0, 4, 0)
    body.setSpacing(7)
    scroll.setWidget(content)
    layout.addWidget(scroll, 1)
    return body


class SuperChatPurchasePage(QWidget):
    backRequested = Signal()

    def __init__(self, room, session, snapshot, coordinator, parent):
        super().__init__(parent)
        self.room_id = room['room_id']
        self.session, self.snapshot, self.coordinator = session, snapshot, coordinator
        self.offer = None
        self.custom_button = None
        self.battery_icon = QIcon(theme.asset('bili-battery.png'))
        self._room_worker = self._load_worker = self._send_worker = self._review = None
        self._closed = self._locked = False
        self._token = (id(self), 0, snapshot.generation)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 8)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.back_button = ActionButton('‹ 返回礼物')
        self.back_button.clicked.connect(self.backRequested)
        header.addWidget(self.back_button)
        header.addWidget(QLabel('醒目留言（SC）'), 1, Qt.AlignCenter)
        layout.addLayout(header)
        recipient = QHBoxLayout()
        recipient.setSpacing(7)
        self.room_label = ElidedLabel()
        self.room_label.setTextFormat(Qt.PlainText)
        self.room_label.setAccessibleName('收件主播')
        self.room_avatar_image = SuperChatAvatar(self)
        self.room_avatar = SuperChatAvatarView(self, image=self.room_avatar_image, name=self.room_label)
        self.room_avatar_image.changed.connect(self.room_avatar.update)
        recipient.addWidget(QLabel('送给'))
        recipient.addWidget(self.room_avatar)
        recipient.addWidget(self.room_label, 1)
        layout.addLayout(recipient)
        self._room_name = ''
        self._set_room_profile(room)
        self.steps = QStackedWidget()
        layout.addWidget(self.steps, 1)
        self.edit_page = QWidget()
        self.steps.addWidget(self.edit_page)
        form = QVBoxLayout(self.edit_page)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(9)
        content = _scroll_content(form)
        self.preview = SuperChatDraftPreview()
        self.preview.set_profile(*session.display_profile(snapshot.generation))
        self.editor = self.preview.editor
        self.editor.textChanged.connect(self._update)
        content.addWidget(self.preview)

        content.addWidget(QLabel('选择展示档位'))
        self.tiers = QButtonGroup(self)
        self.tiers.idToggled.connect(self._update)
        self.tiers.idClicked.connect(self._focus_custom_amount)
        self.tier_panel = QWidget()
        self.tier_panel.setAccessibleName('醒目留言档位')
        self.tier_grid = QGridLayout(self.tier_panel)
        self.tier_grid.setContentsMargins(0, 0, 0, 0)
        self.tier_grid.setSpacing(7)
        for column in range(3):
            self.tier_grid.setColumnStretch(column, 1)
        self.tier_panel.hide()
        content.addWidget(self.tier_panel)

        self.custom_row = QWidget(self.tier_panel)
        custom = QHBoxLayout(self.custom_row)
        custom.setContentsMargins(0, 0, 0, 0)
        custom.setSpacing(5)
        self.custom_input = QLineEdit()
        self.custom_input.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.custom_input.setAccessibleName('自定义醒目留言金额，单位电池')
        self.custom_input.setPlaceholderText('10 的倍数')
        self.custom_input.setToolTip('输入 10 的整数倍，单位为电池')
        self.custom_input.setValidator(QRegularExpressionValidator(QRegularExpression('[0-9]{0,7}'), self.custom_input))
        self.custom_input.textChanged.connect(self._update)
        custom.addWidget(self.custom_input, 1)
        custom.addWidget(self._battery_label())
        self.custom_row.hide()
        self.eligibility = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.eligibility.hide()
        content.addWidget(self.eligibility)
        content.addStretch(1)
        self.feedback = QLabel(textFormat=Qt.PlainText, wordWrap=True)

        row = QHBoxLayout()
        row.addWidget(self.feedback, 1)
        self.refresh_button = RefreshButton(object_name='BarIcon')
        self.refresh_button.setAccessibleName('刷新醒目留言档位与余额')
        self.refresh_button.setToolTip('刷新档位与余额')
        self.refresh_button.clicked.connect(self.load)
        row.addWidget(self.refresh_button)
        form.addLayout(row)
        self.buy_button = ActionButton('购买并发送…')
        self.buy_button.setObjectName('SCPurchaseSubmit')
        self.buy_button.setMinimumHeight(42)
        self.buy_button.setAutoDefault(False)
        self.buy_button.setIconSize(QSize(14, 13))
        self.buy_button.clicked.connect(self._confirm)
        form.addWidget(self.buy_button)

        self.review_page = QWidget()
        self.steps.addWidget(self.review_page)
        review = QVBoxLayout(self.review_page)
        review.setContentsMargins(2, 4, 2, 0)
        summary = _scroll_content(review)
        summary.addWidget(QLabel('确认购买'))
        self.review_details = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        summary.addWidget(self.review_details)
        self.review_message = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.review_message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.review_message.setFocusPolicy(Qt.StrongFocus)
        self.review_message.setObjectName('SCReviewMessage')
        summary.addWidget(self.review_message)
        summary.addStretch(1)
        self.review_status = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        review.addWidget(self.review_status)
        actions = QHBoxLayout()
        self.cancel_button = ActionButton('返回修改')
        self.cancel_button.clicked.connect(self._cancel_review)
        actions.addWidget(self.cancel_button)
        self.confirm_button = ActionButton('确认购买并发送')
        self.confirm_button.setObjectName('SCPurchaseSubmit')
        self.confirm_button.setMinimumHeight(40)
        self.confirm_button.setIcon(self.battery_icon)
        self.confirm_button.setIconSize(QSize(14, 13))
        self.confirm_button.clicked.connect(self._confirmed)
        actions.addWidget(self.confirm_button, 1)
        review.addLayout(actions)
        self.setStyleSheet('''
            QPushButton#SCPurchaseTier {background: palette(alternate-base); color: palette(window-text);
                border: 1px solid palette(mid); border-radius: 9px; font-weight: 600;}
            QPushButton#SCPurchaseTier:hover {border-color: #AE8AF9;}
            QPushButton#SCPurchaseTier:checked {border: 2px solid #A984FA; background: rgba(151,100,235,0.15);}
            QPushButton#SCPurchaseTier:focus {border-color: #AE8AF9;}
            QPushButton#SCPurchaseTier:disabled {color: palette(window-text); background: palette(base);
                border-style: dashed;}
            QPushButton#SCPurchaseSubmit {background: #7540CE; color: white; border: 1px solid #976BF2;
                border-radius: 14px; font-weight: 700;}
            QPushButton#SCPurchaseSubmit:enabled:hover {background: #8350DC;}
            QPushButton#SCPurchaseSubmit:focus {border-color: white;}
            QPushButton#SCPurchaseSubmit:disabled {background: palette(alternate-base); color: palette(mid);
                border-color: palette(mid);}
            QLabel#SCReviewMessage {background: palette(alternate-base); border-radius: 8px; padding: 10px;}
        ''')

        coordinator.busyChanged.connect(self._update)
        coordinator.completed.connect(self._sent)
        self._update()

    def _set_room_profile(self, room, *, loading=True):
        name = str(room.get('uname') or '').strip()
        if name and not re.fullmatch(r'(?:(?:B\s*站)?(?:直播间|房间)\s*)?\d+', name):
            self._room_name = name
        if room.get('face'):
            self.room_avatar_image.set_url(room['face'])
        self.room_label.setText(self._room_name or ('主播资料加载中…' if loading else '主播资料暂不可用'))
        self.room_label.setToolTip(self._room_name)
        self.room_avatar.update()

    def _load_room_profile(self):
        if self._room_worker is not None or (self._room_name and self.room_avatar_image.url):
            return
        self._set_room_profile({})
        room_id = self.room_id
        worker = self._room_worker = Request(
            self._token, lambda _cookies: bili.room_info(room_id), cookies={},
            account_generation=self.snapshot.generation)
        worker.completed.connect(self._room_profile_loaded)
        worker.failed.connect(self._room_profile_failed)
        start_worker(worker)

    @Slot(object, object)
    def _room_profile_loaded(self, _token, room):
        self._room_worker = None
        if not self._closed:
            self._set_room_profile(room or {}, loading=False)

    @Slot(object, object)
    def _room_profile_failed(self, token, _error):
        self._room_profile_loaded(token, None)

    def _battery_label(self):
        label = QLabel()
        label.setPixmap(self.battery_icon.pixmap(QSize(14, 13), self.devicePixelRatioF()))
        label.setAccessibleName('电池')
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        return label

    def _show_tiers(self, tiers, custom_amount=False):
        self.custom_button = None
        self.custom_row.hide()
        self.tier_grid.removeWidget(self.custom_row)
        while self.tier_grid.count():
            button = self.tier_grid.takeAt(0).widget()
            self.tiers.removeButton(button)
            button.hide()
            button.deleteLater()
        options = (*tiers, None) if custom_amount else tiers
        for index, tier in enumerate(options):
            row, column = divmod(index, 3)
            button = QPushButton(checkable=True, autoDefault=False)
            button.setObjectName('SCPurchaseTier')
            button.setCursor(Qt.PointingHandCursor)
            button.setFixedHeight(46)
            if tier is None:
                self.custom_button = button
                button.setText('自定义')
                button.setAccessibleName('自定义醒目留言金额')
                if column == 2:
                    row, column = row + 1, 0
                self.tier_grid.addWidget(self.custom_row, row, column + 1, 1, 2 - column, Qt.AlignVCenter)
            else:
                self._decorate_tier_button(button, tier)
            self.tiers.addButton(button, index)
            self.tier_grid.addWidget(button, row, column)
        self.tier_panel.setVisible(bool(options))

    def _decorate_tier_button(self, button, tier):
        duration = _duration_text(tier.seconds)
        button.setAccessibleName(f'{_cost_text(tier)}，展示 {duration}')
        box = QVBoxLayout(button)
        box.setContentsMargins(6, 3, 6, 3)
        box.setSpacing(1)
        amount = QHBoxLayout()
        amount.setSpacing(4)
        amount.setAlignment(Qt.AlignCenter)
        amount.addWidget(self._battery_label())
        value = QLabel(format_battery(tier.cost))
        value.setStyleSheet('background: transparent; font-weight: 700;')
        value.setAttribute(Qt.WA_TransparentForMouseEvents)
        amount.addWidget(value)
        box.addLayout(amount)
        time = QLabel(f'{duration} · 不可用' if tier.disabled_reason else duration, alignment=Qt.AlignCenter)
        time.setStyleSheet('background: transparent; font-size: 12px;')
        time.setAttribute(Qt.WA_TransparentForMouseEvents)
        box.addWidget(time)
        if tier.disabled_reason:
            button.setEnabled(False)
            button.setToolTip(tier.disabled_reason)
            button.setAccessibleDescription(tier.disabled_reason)

    def _custom_selected(self):
        return self.custom_button is not None and self.custom_button.isChecked()

    def _focus_custom_amount(self, _index):
        if self._custom_selected():
            self.custom_input.setFocus()

    def _selection(self):
        if self.offer is None:
            return None, None
        if self._custom_selected():
            text = self.custom_input.text()
            if not text:
                return None, None
            amount = int(text) if text.isascii() and text.isdigit() else None
            return api.custom_tier(self.offer, amount), amount
        index = self.tiers.checkedId()
        return (self.offer.tiers[index] if index >= 0 else None), None

    def load(self):
        if self._closed or self._locked or self._load_worker is not None:
            return
        if self.coordinator.busy:
            self.feedback.setText('已有订单正在处理，完成后可刷新。')
            return
        self._load_room_profile()
        self.offer = None
        self.custom_input.clear()
        self.custom_row.hide()
        self.eligibility.hide()
        self._show_tiers(())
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
        self.session.remember_profile(self.snapshot.generation, offer.display_name, offer.avatar_url)
        self.preview.set_profile(*self.session.display_profile(self.snapshot.generation))
        self._show_tiers(offer.tiers, offer.custom_amount)
        restricted = [f'{_cost_text(tier)}档 · {tier.disabled_reason}' for tier in offer.tiers if tier.disabled_reason]
        self.eligibility.setText('\n'.join(restricted))
        self.eligibility.setVisible(bool(restricted))
        self._update()

    @Slot(object, object)
    def _load_failed(self, _token, error):
        self._load_worker = None
        if not self._closed:
            self.feedback.setText(request_message(error))
            self._update()

    def _update(self, *_args):
        reason = ''
        try:
            tier, amount = self._selection()
        except ValueError as error:
            tier, amount = None, None
            reason = str(error)
        message = self.editor.toPlainText()
        count = api.message_length(message)
        self.preview.show_tier(tier, amount)
        self.preview.length.setText(f'{count}/{tier.limit}' if tier else str(count))
        idle = not (self._closed or self._locked or self.coordinator.busy or self._send_worker or self._review)
        self.back_button.setEnabled(self._send_worker is None)
        self.refresh_button.set_refreshing(self._load_worker is not None)
        self.refresh_button.setEnabled(idle and self._load_worker is None)
        self.tier_panel.setEnabled(idle and self.offer is not None)
        self.custom_row.setVisible(self._custom_selected())
        self.custom_input.setEnabled(idle and self.offer is not None)
        self.editor.setReadOnly(not idle)
        cost = (tier.cost if amount is None else amount * 100) if tier else 0
        if tier:
            reason = tier.disabled_reason or ('电池余额不足' if cost > self.offer.wallet else '')
        self.buy_button.setEnabled(bool(idle and tier and not reason and message.strip() and count <= tier.limit))
        self.buy_button.setText(f'继续确认 · {_cost_text(tier, amount)}' if tier else '继续确认')
        self.buy_button.setIcon(self.battery_icon if tier else QIcon())
        reviewing = self._review is not None and not self._closed and self._send_worker is None
        self.cancel_button.setEnabled(reviewing)
        self.confirm_button.setEnabled(reviewing and not self.coordinator.busy)
        if idle and self.offer:
            balance = f'剩余 {format_battery(self.offer.wallet)} 电池'
            if reason:
                balance += f'\n{reason}'
            elif tier and amount is not None:
                balance += f' · 展示 {_duration_text(tier.seconds)}'
            self.feedback.setText(balance)

    def _confirm(self):
        if not self.buy_button.isEnabled():
            return
        tier, amount = self._selection()
        message = self.editor.toPlainText()
        self._review = (self.offer, tier, message, amount)
        self.review_details.setText(f'花费 {_cost_text(tier, amount)} · 展示 {_duration_text(tier.seconds)}')
        self.review_message.setText(message)
        self.review_status.clear()
        self.steps.setCurrentWidget(self.review_page)
        self._update()
        self.review_message.setFocus()

    def _cancel_review(self):
        self._review = None
        self.steps.setCurrentWidget(self.edit_page)
        self._update()

    def _confirmed(self):
        if self._closed or self._review is None or not self.confirm_button.isEnabled():
            return
        latest = self.session.snapshot()
        if not latest or latest.generation != self.snapshot.generation:
            self.backRequested.emit()
            return
        room = self.room_id
        offer, tier, message, amount = self._review
        cost = api.validate_purchase(offer, tier, message, battery_amount=amount)

        def submit(cookies):
            return api.send_super_chat(room, offer, tier, message, cookies=cookies,
                                       still_current=worker.still_current, battery_amount=amount)

        worker = Request(self._token, submit, cookies=latest.values,
                         account_generation=latest.generation, require_device=True)
        worker.deviceReady.connect(self.session.publish_device)
        worker.local_activity = dict(room_id=room, kind='sc', text=message)
        self._send_worker = worker
        self.review_status.setText('正在提交醒目留言…')
        self.coordinator.submit(worker, self._token, debit=cost)
        self._update()

    @Slot(object, object, object)
    def _sent(self, token, result, error):
        if self._closed or token != self._token:
            return
        self._send_worker = None
        self._review = None
        self.steps.setCurrentWidget(self.edit_page)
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
        self._review = None
        for worker in (self._room_worker, self._load_worker, self._send_worker):
            if worker is not None:
                worker.cancel()
