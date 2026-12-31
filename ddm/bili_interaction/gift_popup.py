"""Gift browsing and quantities; HTTP and account state stay in controllers."""
from pathlib import Path
from html import escape
import time
from PySide6.QtCore import QEvent,QPoint,QRect,QRectF,QSize,Qt,QTimer,Signal
from PySide6.QtGui import QCursor,QLinearGradient,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import (QGridLayout,QHBoxLayout,QLabel,QLineEdit,
    QMessageBox,QPushButton,QScrollArea,QSizePolicy,QSpacerItem,QStackedWidget,QTabBar,QVBoxLayout,QWidget)
from ddm import config,theme
from ddm.continuous_corners import source_stylesheet
from ddm.playback_controls import RefreshButton
from .emoticons import _style_button
from .gift_api import find_gift,format_battery
from .gift_controller import GiftPanelState
from .gift_media import GiftMediaLoader,GiftImageLabel
from .popup import AnchoredPopup,picker_style

_BUILD_BUDGET_SECONDS=.004
_CARD_HEIGHT=90

def _quantity_valid(item,count,wallet):
    return (type(count) is int and 0<count<=item.max_count and
        (item.allow_custom or count in item.counts) and not item.disabled_reason and
        (item.source=='bag' and count<=item.stock and (not item.expires_at or item.expires_at>int(time.time())) or
         item.source=='gold' and type(wallet) is int and item.price*count<=wallet))

class GiftButton(QPushButton):
    def __init__(self,parent=None):
        super().__init__(parent);_style_button(self,diameter=24)
        self.setAccessibleName('选择直播间礼物');self.setToolTip('赠送礼物与背包礼物')
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(self.width()/2,self.height()/2)
        painter.scale(.875,.875)
        color=theme.TEXT2 if self.isEnabled() else theme.TEXT4
        if self.isEnabled() and (self.underMouse() or self.property('hovered') is True):
            color=theme.ACCENT if theme.is_light() else theme.BG
        painter.setPen(QPen(theme.qcolor(color),1.6))
        painter.drawRect(-7,-2,14,9);painter.drawRect(-8,-5,16,4)
        painter.drawLine(0,-5,0,7);painter.drawEllipse(-5,-9,5,4);painter.drawEllipse(0,-9,5,4)


class SuperChatGiftButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('SuperChatGiftButton')
        self.setFixedSize(32, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setToolTip('发送醒目留言（SC）')
        self.setAccessibleName('发送醒目留言')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        body = QRectF(3, 4, 26, 21)
        painter.translate(0, self.height() / 2 - body.center().y())
        bubble = QPainterPath()
        bubble.addRoundedRect(body, 7, 7)
        tail = QPainterPath()
        tail.moveTo(9, 22)
        tail.lineTo(9, 29)
        tail.lineTo(16, 22)
        tail.closeSubpath()
        fill = QLinearGradient(8, 4, 24, 29)
        fill.setColorAt(0, '#A46CF4')
        fill.setColorAt(1, '#6D35D5')
        painter.fillPath(bubble.united(tail), fill)
        font = painter.font()
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(Qt.white)
        painter.drawText(body, Qt.AlignCenter, 'SC')

class GiftCard(QPushButton):
    inspected=Signal(object)
    chosen=Signal(object)
    def __init__(self,item,parent=None):
        super().__init__(parent);self.item=item;self.setObjectName('GiftCard')
        self.setMinimumWidth(56);self.setFixedHeight(_CARD_HEIGHT);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setAccessibleName(item.name);self.setCursor(Qt.PointingHandCursor)
        row=QVBoxLayout(self);row.setContentsMargins(2,2,2,2);row.setSpacing(1)
        self.image=GiftImageLabel();self.image.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.image,0,Qt.AlignHCenter)
        self.name_label=QLabel(item.name);self.name_label.setMinimumWidth(0)
        self.name_label.setAlignment(Qt.AlignCenter);self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._price_text=item.disabled_reason or (f'库存 {item.stock}' if item.source=='bag' else f'{format_battery(item.price)} 电池')
        self.price_label=QLabel(self._price_text)
        for label in (self.name_label,self.price_label):
            label.setMinimumWidth(0);label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.setAccessibleDescription(item.disabled_reason)
        self.price_label.setAlignment(Qt.AlignCenter);self.price_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.name_label);row.addWidget(self.price_label)
        expiry=time.strftime('%Y-%m-%d %H:%M',time.localtime(item.expires_at)) if item.expires_at else '无到期时间'
        self.setToolTip(item.disabled_reason or (f'{item.name}：库存 {item.stock}，{expiry}' if item.source=='bag' else item.name))
        self.clicked.connect(lambda:self.chosen.emit(self))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'price_label'):
            for label,text in ((self.name_label,self.item.name),(self.price_label,self._price_text)):
                label.setText(label.fontMetrics().elidedText(text,Qt.ElideRight,max(0,self.width()-4)))
    def enterEvent(self,event):
        self.inspected.emit(self)
        super().enterEvent(event)

class GiftQuantityPopup(AnchoredPopup):
    sendRequested=Signal(str,int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.item=None;self.wallet=None;self.sending=False
        self.setObjectName('GiftQuantityPopup');self.setAccessibleName('礼物数量')
        self.row=QVBoxLayout(self);self.row.setContentsMargins(10,10,10,10)
        self.title=QLabel();self.row.addWidget(self.title)
        self.variants=QWidget();self.variant_grid=QGridLayout(self.variants)
        self.variant_grid.setContentsMargins(0,0,0,0);self.row.addWidget(self.variants)
        self.variant_buttons={}
        self.options=QWidget();self.option_grid=QGridLayout(self.options);self.option_grid.setContentsMargins(0,0,0,0)
        self.row.addWidget(self.options)
        self.edit=QLineEdit('1');self.edit.setAccessibleName('礼物数量');self.edit.textChanged.connect(self._validate)
        self.row.addWidget(self.edit);self.total=QLabel();self.row.addWidget(self.total)
        self.send_button=QPushButton('赠送');_style_button(self.send_button)
        self.send_button.setProperty('textActionKind', 'primary')
        self.send_button.setFixedHeight(theme.TILE_CONTROL_HEIGHT)
        self.send_button.clicked.connect(self._send);self.row.addWidget(self.send_button)
        self.setFixedWidth(168)
    def set_item(self,item,wallet,sending=False):
        self.wallet,self.sending=wallet,sending
        while self.variant_grid.count():
            child=self.variant_grid.takeAt(0).widget()
            if child:child.hide();child.deleteLater()
        self.variant_buttons={}
        self._choices=(item,*item.variants) if item.variants else ()
        for index,choice in enumerate(self._choices):
            button=QPushButton(f'{choice.name}\n{format_battery(choice.price)} 电池');_style_button(button)
            button.setAccessibleName(choice.name);button.setCheckable(True)
            button.setMinimumWidth(0);button.setFixedHeight(theme.TILE_CONTROL_HEIGHT*2)
            button.setStyleSheet(button.styleSheet()+
                'QPushButton#TileCtrl:checked {border: 1px solid palette(highlight);}')
            button.setToolTip(choice.disabled_reason or choice.name)
            button.clicked.connect(lambda checked=False,i=choice:self._select_item(i))
            self.variant_buttons[choice.key]=button;self.variant_grid.addWidget(button,index//2,index%2)
        self.variants.setVisible(bool(self._choices));self._select_item(item)
    def _select_item(self,item):
        self.item=item
        for key,button in self.variant_buttons.items():button.setChecked(key==item.key)
        self.title.setText(item.name)
        while self.option_grid.count():
            child=self.option_grid.takeAt(0).widget()
            if child:child.hide();child.deleteLater()
        for index,count in enumerate(n for n in item.counts if n!=1):
            button=QPushButton(str(count));_style_button(button)
            button.setFixedHeight(theme.TILE_CONTROL_HEIGHT)
            button.clicked.connect(lambda checked=False,n=count:self.edit.setText(str(n)))
            self.option_grid.addWidget(button,index//3,index%3)
        self.edit.setReadOnly(not item.allow_custom)
        initial=1 if item.allow_custom or 1 in item.counts else item.counts[0] if item.counts else 1
        self.edit.setText(str(initial));self._validate();self.adjustSize()
        if self.isVisible():self.place_at(self._anchor)
    def _count(self):
        text=self.edit.text()
        return int(text) if text.isascii() and text.isdigit() and len(text)<10 else 0
    def _validate(self):
        if self.item is None:return
        count=self._count();valid=_quantity_valid(self.item,count,self.wallet)
        self.send_button.setEnabled(valid and not self.sending)
        for choice in self._choices:
            self.variant_buttons[choice.key].setEnabled(not choice.disabled_reason and not self.sending and
                choice.source in ('gold','bag') and (choice.source=='bag' or self.wallet is not None))
        self.total.setText(f'共 {format_battery(self.item.price*count)} 电池' if self.item.source=='gold' else f'库存 {self.item.stock}')
    def _send(self):
        if self.send_button.isEnabled():
            self.sendRequested.emit(self.item.key,self._count());self.hide()

    def eventFilter(self,watched,event):
        # The parent picker owns outside clicks; clicking the gift again must
        # reach its second-click action before this child is dismissed.
        return False

class _GiftSlot(QSpacerItem):
    def isEmpty(self):return False

class GiftPopup(AnchoredPopup):
    sendRequested=Signal(str,int)
    superChatRequested=Signal()
    giftsShown=Signal()
    refreshRequested=Signal()
    closed=Signal()
    def __init__(self,parent=None,*,cache_dir=None):
        super().__init__(parent)
        self.setObjectName('GiftPopup');self.setAccessibleName('直播间礼物')
        self.state=GiftPanelState();self._tabs=();self._cards=[];self._selected=''
        self._armed=False;self._closed=False;self._anchor=None;self._outside_since=None
        self._quantity_card=None;self._quantity_outside=None;self._user_tab=False
        self._agreement=None
        self._generation=0;self._media_urls={};self._loaded={};self.columns=5
        self.quantity_popup=GiftQuantityPopup(self)
        self.quantity_popup.sendRequested.connect(self._request_send)
        self.media=GiftMediaLoader(cache_dir or Path(config.data_root())/'cache/bili_live/gifts',self)
        self.media.loaded.connect(self._media_loaded);self.media.failed.connect(self._media_failed)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        self._pages = QStackedWidget()
        outer.addWidget(self._pages)
        self._gift_page = QWidget()
        self._pages.addWidget(self._gift_page)
        self._sc_body = QWidget()
        self._sc_layout = QVBoxLayout(self._sc_body)
        self._sc_layout.setContentsMargins(0, 0, 0, 0)
        self._pages.addWidget(self._sc_body)
        self._sc_page = None
        row=QVBoxLayout(self._gift_page);row.setContentsMargins(0,0,0,0);row.setSpacing(5)
        header=QHBoxLayout();self.wallet_label=QLabel('剩余电池：未知');header.addWidget(self.wallet_label,1)
        self.wallet_label.setTextFormat(Qt.PlainText);self.wallet_label.setWordWrap(True)
        self.wallet_label.setMinimumWidth(0)
        self.wallet_label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.wallet_label.setMaximumHeight(theme.TILE_CONTROL_HEIGHT*3)
        self.super_chat_button = SuperChatGiftButton()
        self.super_chat_button.clicked.connect(self.superChatRequested)
        header.addWidget(self.super_chat_button, 0, Qt.AlignVCenter)
        self.refresh_button=RefreshButton(object_name='BarIcon')
        self.refresh_button.setAccessibleName('刷新直播间礼物与余额')
        self.refresh_button.clicked.connect(self.refreshRequested)
        header.addWidget(self.refresh_button, 0, Qt.AlignVCenter)
        row.addLayout(header);self.status=QLabel();self.status.setWordWrap(True);row.addWidget(self.status)
        self.tabs=QTabBar();self.tabs.setObjectName('GiftTabs');self.tabs.setExpanding(False);self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self._tab_changed);row.addWidget(self.tabs)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setFrameShape(QScrollArea.NoFrame)
        row.addWidget(self.scroll,1)
        self.body=QWidget();self.grid=QGridLayout(self.body);self.grid.setContentsMargins(0,0,0,0)
        self.grid.setSpacing(3);self.grid.setAlignment(Qt.AlignTop);self.scroll.setWidget(self.body)
        self.scroll.verticalScrollBar().valueChanged.connect(self._visible_media)
        self._pointer=QTimer(self);self._pointer.setInterval(30);self._pointer.timeout.connect(self._check_pointer)
        self._media_timer=QTimer(self);self._media_timer.setSingleShot(True)
        self._media_timer.timeout.connect(self._visible_media)
        self._build_timer=QTimer(self);self._build_timer.setSingleShot(True)
        self._build_timer.timeout.connect(self._build_batch)
        self.resize(400,340)
        self._theme()
    def _theme(self):
        picker=picker_style()
        style=picker + f'''
            QPushButton#SuperChatGiftButton {{
                background: transparent; border: 1px solid transparent; border-radius: 8px;
            }}
            QPushButton#SuperChatGiftButton:focus {{border-color: {theme.ACCENT};}}
        '''
        # Reapplying even identical QSS repolishes every loaded card and label.
        if source_stylesheet(self.styleSheet())!=style:self.setStyleSheet(style)
        if source_stylesheet(self.quantity_popup.styleSheet())!=picker:self.quantity_popup.setStyleSheet(picker)
    def set_state(self,state):
        if self._closed:return
        # Windows can retain a card as this tool window's remembered focus
        # while QApplication.focusWidget() still points at the host window.
        focused=self.focusWidget()
        if state.sending and focused is not None and self.body.isAncestorOf(focused):
            # Disabling the focused gift otherwise walks through every card;
            # QScrollArea keeps revealing each next focus target to the bottom.
            self.scroll.setFocus(Qt.OtherFocusReason)
        self.state=state
        wallet='剩余电池：'+('未知' if state.wallet is None else format_battery(state.wallet))
        feedback='正在赠送…' if state.sending else state.feedback
        self.wallet_label.setText(wallet+('　'+feedback if feedback else ''))
        self.wallet_label.setToolTip(feedback)
        self.refresh_button.set_refreshing(bool(state.loading))
        self.refresh_button.setEnabled(not state.loading)
        errors=[x for x in (state.catalog_error,state.wallet_error,state.bag_error) if x]
        self.status.setText('；'.join(errors))
        self.status.setVisible(bool(self.status.text()))
        if state.tabs!=self._tabs:
            previous=next((t for t in self._tabs if t.key==self._selected),None)
            self._tabs=state.tabs;self.tabs.blockSignals(True)
            while self.tabs.count():self.tabs.removeTab(0)
            for tab in state.tabs:self.tabs.addTab(tab.title)
            preferred=self._selected if self._user_tab else next((t.key for t in state.tabs if t.key!='bag'),'bag')
            selected=next((i for i,t in enumerate(state.tabs) if t.key==preferred),0)
            self.tabs.setCurrentIndex(selected);self.tabs.blockSignals(False)
            current=state.tabs[selected] if 0<=selected<len(state.tabs) else None
            if previous is None or current is None or (previous.key,previous.items)!=(current.key,current.items):
                self._select(selected)
        for card in self._cards:self._update_enabled(card)
        q=self.quantity_popup
        if q.item:
            q.wallet,q.sending=state.spendable_wallet,state.sending;q._validate()
        if self.isVisible():
            self.layout().activate();self.place_at(self._anchor)
        self._check_pointer()
    def _tab_changed(self,index):
        self._user_tab=True;self._select(index)

    def _update_enabled(self,card):
        item=card.item
        card.setEnabled(not item.disabled_reason and not self.state.sending and
            item.source in ('gold','bag') and (item.source=='bag' or self.state.spendable_wallet is not None))

    def _current_items(self):
        index=self.tabs.currentIndex()
        return self._tabs[index].items if 0<=index<len(self._tabs) else ()

    def _select(self,index):
        self._build_timer.stop();self._media_timer.stop()
        self.quantity_popup.hide();self.media.cancel();self._generation+=1;self._media_urls.clear()
        while self.grid.count():
            card=self.grid.takeAt(0).widget()
            if card:
                card.image.set_file('');card.hide();card.deleteLater()
        self._cards=[]
        self._selected=self._tabs[index].key if 0<=index<len(self._tabs) else ''
        self._arrange();self.scroll.verticalScrollBar().setValue(0)

    def _build_batch(self):
        if self._closed or not self.isVisible() or self._sc_page is not None:return
        deadline=time.perf_counter()+_BUILD_BUDGET_SECONDS
        items=self._current_items()
        start=len(self._cards)
        for index in range(start,len(items)):
            card=GiftCard(items[index],self.body)
            card.chosen.connect(self._choose);card.inspected.connect(self._inspect)
            self._update_enabled(card)
            self._cards.append(card)
            if index in self._slots:self.grid.removeItem(self._slots.pop(index))
            self.grid.addWidget(card,index//self.columns,index%self.columns);card.show()
            if time.perf_counter()>=deadline:break
        if len(self._cards)<len(items):self._build_timer.start(0)
        bottom=self.scroll.verticalScrollBar().value()+self.scroll.viewport().height()
        if start//self.columns*(_CARD_HEIGHT+self.grid.spacing())<bottom:self._media_timer.start(0)

    def _arrange(self):
        self.columns=max(1,min(5,(self.scroll.viewport().width()+3)//70))
        while self.grid.count():self.grid.takeAt(0)
        # QGridLayout retains row/column metadata after takeAt(). Reserve all
        # visible column slots, including empty bag slots, and clear old ones
        # when a resize reduces the column count.
        for column in range(max(self.grid.columnCount(),self.columns)):
            active=column<self.columns
            self.grid.setColumnStretch(column,1 if active else 0)
            self.grid.setColumnMinimumWidth(column,56 if active else 0)
        for row in range(self.grid.rowCount()):
            self.grid.setRowStretch(row,0);self.grid.setRowMinimumHeight(row,0)
        for index,card in enumerate(self._cards):
            self.grid.addWidget(card,index//self.columns,index%self.columns);card.show()
        count=len(self._current_items())
        rows=(count+self.columns-1)//self.columns
        # Reserve the complete range immediately, including not-yet-built rows.
        self.body.setMinimumHeight(rows*_CARD_HEIGHT+max(0,rows-1)*self.grid.spacing())
        self._slots={}
        if count:
            # Qt omits spacing around entirely empty columns. Zero-height
            # placeholders preserve the same slots as a complete first row.
            for column in range(len(self._cards),self.columns):
                slot=_GiftSlot(56,0,QSizePolicy.Minimum,QSizePolicy.Fixed)
                self._slots[column]=slot
                self.grid.addItem(slot,0,column)
        if self.isVisible() and self._sc_page is None:
            if len(self._cards)<count and not self._build_timer.isActive():self._build_batch()
            self._media_timer.start(0)
    def _choose(self,card):
        if not card.isEnabled():return
        item=card.item
        if (item.counts==(1,) and not item.allow_custom and not item.variants or
                self.quantity_popup.isVisible() and self._quantity_card is card):
            self.quantity_popup.hide()
            if _quantity_valid(item,1,self.state.spendable_wallet):self._request_send(item.key,1)
        else:self._quantity(card)

    def _request_send(self,key,count):
        state=self.state
        item=find_gift(state.tabs,key)
        if self._closed or state.sending or not item or not _quantity_valid(item,count,state.spendable_wallet):return
        if item.pay_type=='interactive_pay' and item.payment_scene=='guard_gift':
            dialog=QMessageBox(QMessageBox.Question,'确认投喂',
                f'{escape(item.name)} × {count}，共 {format_battery(item.price*count)} 电池',
                QMessageBox.Ok|QMessageBox.Cancel,self)
            dialog.setTextFormat(Qt.RichText)
            base='https://live.bilibili.com/p/html/live-app-help/index.html#/'
            dialog.setInformativeText('这是大航海开通类礼物。投喂即同意<br>'+ '、'.join(
                f'<a href="{base}{url}">《{title}》</a>' for url,title in (
                    ('service-agreement','大航海服务协议'),('live-protocol','哔哩哔哩直播服务协议'),('lp-protocol','电池用户协议'))))
            dialog.button(QMessageBox.Ok).setText('同意并投喂')
            dialog.button(QMessageBox.Cancel).setText('取消')
            dialog.setDefaultButton(QMessageBox.Cancel)
            self._agreement=dialog
            try:accepted=dialog.exec()==QMessageBox.Ok
            finally:self._agreement=None;dialog.deleteLater()
            # The nested dialog can outlive a room/account change or shutdown.
            if not accepted or self._closed or self.state is not state:return
        self.sendRequested.emit(key,count)

    def _inspect(self,card):
        if (self.quantity_popup.isVisible() and card is not self._quantity_card and
                not self._quantity_contains(QCursor.pos())):
            self.quantity_popup.hide()
    def _quantity(self,card):
        if not self.isVisible() or not card.isEnabled():return
        if card.item.counts==(1,) and not card.item.allow_custom and not card.item.variants:return
        q=self.quantity_popup
        self._quantity_card=card;self._quantity_outside=None
        q.set_item(card.item,self.state.spendable_wallet,self.state.sending)
        screen=card.screen().availableGeometry();q.setMaximumSize(screen.size())
        q.place_at(card);q.show();q.raise_();self._outside_since=None
    def _visible_media(self,*args):
        if self._closed or not self.isVisible() or self._sc_page is not None:return
        urls={};viewport=self.scroll.viewport()
        for card in self._cards:
            rect=QRect(card.mapTo(viewport,QPoint()),card.size())
            visible=viewport.rect().intersects(rect)
            card.image.set_playing(visible)
            if visible:
                url=card.item.image_url or card.item.gif_url
                if url:
                    urls.setdefault(url,[]).append(card)
                    gif=card.item.gif_url
                    self._set_card_media(card)
                    if gif and gif!=url:urls.setdefault(gif,[]).append(card)
        previous=self._media_urls
        self._media_urls=urls
        if urls.keys()!=previous.keys():
            # Static thumbnails precede larger animations in the queue.
            static=tuple(dict.fromkeys(c.item.image_url or c.item.gif_url for c in self._cards
                if c.item.image_url or c.item.gif_url))
            pending=tuple(u for u in static if u in urls and u not in self._loaded)
            animations=tuple(u for u in urls if u not in static and u not in self._loaded)
            if previous and previous.keys()<=urls.keys():
                self.media.enqueue(tuple(u for u in pending+animations if u not in previous),self._generation)
            else:self.media.request(pending+animations,self._generation)
    def _set_card_media(self,card):
        static=self._loaded.get(card.item.image_url,'')
        animation=self._loaded.get(card.item.gif_url,'')
        if animation or static:card.image.set_file(animation or static,fallback_path=static)
    def _media_loaded(self,generation,url,path):
        if generation!=self._generation or not self.isVisible():return
        self._loaded[url]=path
        for card in self._media_urls.get(url,()):self._set_card_media(card)
    def _media_failed(self,generation,url):
        if generation!=self._generation or not self.isVisible():return
        fallbacks=[]
        for card in self._media_urls.get(url,()):
            fallback=card.item.image_url
            if fallback and fallback!=url:
                self._media_urls.setdefault(fallback,[]).append(card);fallbacks.append(fallback)
        if fallbacks:self.media.enqueue(fallbacks,generation)
    def open_at(self,button):
        if self._closed:return
        if self.isVisible():self.hide();return
        self._anchor=button;self._armed=False;self._outside_since=None;self._owner_dragging=False;self._theme()
        screen=button.screen().availableGeometry();self.resize(min(400,screen.width()),min(340,screen.height()))
        self._user_tab=False
        selected=next((i for i,t in enumerate(self._tabs) if t.key!='bag'),0)
        if selected!=self.tabs.currentIndex():
            self.tabs.blockSignals(True);self.tabs.setCurrentIndex(selected);self.tabs.blockSignals(False)
            self._select(selected)
        self.place_at(button);self.show();self.raise_();self._arrange();self._pointer.start()

    def show_super_chat(self, page):
        self.quantity_popup.hide()
        self._build_timer.stop()
        self._pointer.stop()
        self._media_timer.stop()
        self.media.cancel()
        self._media_urls.clear()
        for card in self._cards:
            card.image.set_playing(False)
        self._sc_page = page
        page.backRequested.connect(self._return_to_gifts)
        self._sc_layout.addWidget(page)
        self._pages.setCurrentWidget(self._sc_body)
        self.setAccessibleName('直播间礼物 · 醒目留言')
        self._upward_size = QSize(430, 590)
        self.layout().activate()
        self.place_at(self._anchor)
        page.editor.setFocus()

    def _discard_super_chat(self):
        page, self._sc_page = self._sc_page, None
        self._upward_size = None
        if page is not None:
            page.discard()
            self._sc_layout.removeWidget(page)
            page.hide()
            page.deleteLater()
            self._pages.setCurrentWidget(self._gift_page)
            self.setAccessibleName('直播间礼物')

    def _return_to_gifts(self):
        self._discard_super_chat()
        self._armed = False
        screen = self._anchor.screen().availableGeometry()
        self.resize(min(400, screen.width()), min(340, screen.height()))
        self.layout().activate()
        self.place_at(self._anchor)
        self._arrange()
        self._pointer.start()
        self.super_chat_button.setFocus()
        self.giftsShown.emit()
    def mark_sent(self,result):
        if not self.isVisible() or self._closed:return
        self._armed=True;self._outside_since=None
        if not self.state.sending and not self._inside(QCursor.pos()):self.hide()
    def _inside(self,point):
        return (self.geometry().contains(point) or
            self._agreement is not None and self._agreement.geometry().contains(point) or
            self.quantity_popup.isVisible() and self._quantity_contains(point))
    def _check_pointer(self):
        if self._agreement is not None or self._sc_page is not None:return
        if self._owner_dragging:
            self._outside_since=self._quantity_outside=None;return
        self._check_quantity_pointer()
        if not self.isVisible() or not self._armed or self.state.sending:
            self._outside_since=None;return
        if self._inside(QCursor.pos()):self._outside_since=None;return
        now=time.monotonic()
        if self._outside_since is None:self._outside_since=now
        elif now-self._outside_since>=.15:self.hide()

    def _quantity_contains(self,point):
        card=self._quantity_card
        if card is None:return False
        popup=self.quantity_popup.geometry()
        anchor=QRect(card.mapToGlobal(QPoint()),card.size())
        if popup.contains(point) or anchor.contains(point):return True
        # The six-pixel travel gap overlaps the previous row when grid spacing
        # is only three pixels. Both Enter events and polling must protect this
        # narrow bridge, without extending it sideways onto neighboring gifts.
        left=max(popup.left(),anchor.left());right=min(popup.right(),anchor.right())
        if popup.bottom()<anchor.top():
            top,bottom=popup.bottom()+1,anchor.top()-1
        elif anchor.bottom()<popup.top():
            top,bottom=anchor.bottom()+1,popup.top()-1
        else:return False
        return QRect(QPoint(left,top),QPoint(right,bottom)).contains(point)

    def _check_quantity_pointer(self):
        q=self.quantity_popup;card=self._quantity_card
        if not q.isVisible() or not card:return
        point=QCursor.pos()
        if self._quantity_contains(point):
            self._quantity_outside=None;return
        # Moving onto another gift outside the bridge closes immediately;
        # other departures retain the existing short grace period.
        if any(c is not card and c.rect().contains(c.mapFromGlobal(point)) for c in self._cards):
            q.hide();return
        now=time.monotonic()
        if self._quantity_outside is None:self._quantity_outside=now
        elif now-self._quantity_outside>=.15:q.hide()
    def eventFilter(self,watched,event):
        handled=super().eventFilter(watched,event)
        if (watched is self and event.type() in (QEvent.Move,QEvent.Resize) and
                self._event_targets_alive() and self.isVisible() and self.quantity_popup.isVisible()):
            self.quantity_popup.place_at(self._quantity_card)
        return handled
    def hideEvent(self,event):
        self._build_timer.stop();self._media_timer.stop()
        self._discard_super_chat()
        self.quantity_popup.hide();self._pointer.stop();self.media.cancel()
        self._media_urls.clear()
        for card in self._cards:card.image.set_playing(False)
        self.closed.emit();super().hideEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'scroll'):self._arrange()
    def interaction_active(self):return self.isVisible() or self.quantity_popup.isVisible()
    def shutdown(self):
        if self._closed:return
        if self._agreement is not None:self._agreement.reject()
        self.hide();self._closed=True;self._build_timer.stop();self._media_timer.stop();self.media.shutdown()
        for card in self._cards:card.image.set_file('')
        self.quantity_popup.shutdown();super().shutdown()
