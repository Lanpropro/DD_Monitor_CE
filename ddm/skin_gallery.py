"""Thumbnail choices for already imported local backgrounds."""
import os
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from . import theme
from .settings_material import base_color
from .settings_material_paint import glass_control_tint
from .skin_controls import SkinAssetDropArea, _background_name


def _paint_placeholder(painter, rect, kind):
    painter.setPen(QPen(theme.qcolor(theme.TEXT2), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    center = rect.center() - QPointF(0, 11)
    if kind == '默认':
        box = QRectF(center - QPointF(10, 8), QSize(20, 16))
        painter.drawRoundedRect(box, 3, 3)
        painter.drawLine(box.topLeft(), box.bottomRight())
    else:
        painter.drawLine(center - QPointF(8, 0), center + QPointF(8, 0))
        painter.drawLine(center - QPointF(0, 8), center + QPointF(0, 8))
    painter.drawText(rect.adjusted(0, 29, 0, 0), Qt.AlignCenter, kind + '背景')


class _GalleryImportButton(SkinAssetDropArea):
    """Keep the existing file picker and drop contract inside a thumbnail slot."""
    def __init__(self, parent):
        super().__init__(parent, video=True)
        self.setAccessibleName('导入背景图片或视频')
        self.setFocusPolicy(Qt.TabFocus)
        self.setToolTip('导入背景图片或视频\n点击选择文件，或将本地文件拖到这里')
        self.setMinimumHeight(0)
        self.setStyleSheet('background: transparent; border: none; padding: 0;')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        rect = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        active = self.underMouse() or self.hasFocus() or self.property('dragging')
        painter.setPen(QPen(theme.qcolor(theme.ACCENT if active else theme.TEXT3), 1.5, Qt.DashLine))
        painter.setBrush(glass_control_tint(self, hovered=active) or theme.qcolor(base_color(self, 'control', theme.CONTENT)))
        painter.drawRoundedRect(rect, 8, 8)
        _paint_placeholder(painter, rect, '导入')


class _GalleryDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = self.parent().gridSize()
        return size

    def paint(self, painter, option, index):
        painter.save()
        if not option.state & QStyle.State_Enabled:
            painter.setOpacity(.45)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(option.rect).adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.State_Selected)
        painter.setPen(Qt.NoPen)
        painter.setBrush(glass_control_tint(option.widget) or theme.qcolor(base_color(option.widget, 'control', theme.CONTENT)))
        painter.drawRoundedRect(rect, 8, 8)
        kind = index.data(Qt.UserRole + 1)
        if kind == '默认':
            _paint_placeholder(painter, rect, kind)
        else:
            pixmap = index.data(Qt.UserRole + 2)
            if pixmap is not None and not pixmap.isNull():
                clip = QPainterPath()
                clip.addRoundedRect(rect, 8, 8)
                painter.save()
                painter.setClipPath(clip)
                scale = max(rect.width() / pixmap.width(), rect.height() / pixmap.height())
                source = QRectF(0, 0, rect.width() / scale, rect.height() / scale)
                source.moveCenter(QRectF(pixmap.rect()).center())
                painter.drawPixmap(rect, pixmap, source)
                painter.restore()
            if kind == '视频':
                center = rect.bottomRight() - QPointF(16, 16) if pixmap else rect.center()
                painter.setBrush(QColor(0, 0, 0, 165))
                painter.drawEllipse(center, 10, 10)
                triangle = QPainterPath(center + QPointF(-2.5, -4.5))
                triangle.lineTo(center + QPointF(4.5, 0))
                triangle.lineTo(center + QPointF(-2.5, 4.5))
                painter.setBrush(Qt.white)
                painter.drawPath(triangle)

                font = painter.font()
                font.setPixelSize(11)
                font.setBold(True)
                painter.setFont(font)
                badge = QRectF(rect.left() + 6, rect.top() + 6,
                               painter.fontMetrics().horizontalAdvance(kind) + 12, 18)
                painter.setBrush(QColor(0, 0, 0, 165))
                painter.drawRoundedRect(badge, 5, 5)
                painter.setPen(Qt.white)
                painter.drawText(badge, Qt.AlignCenter, kind)
        painter.setBrush(Qt.NoBrush)
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(QPen(theme.qcolor(theme.ACCENT if selected else theme.BORDER), 2))
            painter.drawRoundedRect(rect, 8, 8)
        painter.restore()


class SkinGallery(QListWidget):
    selected = Signal(str)
    _thumbnailReady = Signal(int, str, QImage)
    ROW_HEIGHT = 85

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('本地背景图库')
        self.setStyleSheet('QListWidget {background: transparent; border: none;}')
        self.setViewMode(QListView.IconMode)
        self.setItemDelegate(_GalleryDelegate(self))
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setSpacing(0)
        self.setMouseTracking(True)
        # Keep the enclosing settings card's height stable across column changes.
        self.setFixedHeight(self.ROW_HEIGHT * 2)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.itemClicked.connect(self._activate)
        self.itemActivated.connect(self._activate)
        self._current = ''
        self._loaded = False
        self._thumbnail_generation = 0
        self._thumbnail_cancel = None
        self._thumbnail_items = {}
        self._thumbnailReady.connect(self._thumbnail_ready, Qt.QueuedConnection)
        self.import_item = QListWidgetItem('导入背景', self)
        self.import_item.setData(Qt.UserRole + 1, '导入')
        self.import_item.setFlags(Qt.ItemIsEnabled)
        self.import_button = _GalleryImportButton(self.viewport())
        self.setItemWidget(self.import_item, self.import_button)

    def _activate(self, item):
        if item is self.import_item:
            self.import_button.click()
        else:
            self.selected.emit(item.data(Qt.UserRole))

    def _append_asset(self, name, path, kind):
        item = QListWidgetItem(name)
        item.setData(Qt.UserRole, path)
        item.setData(Qt.UserRole + 1, kind)
        self.insertItem(self.count() - 1, item)
        return item

    def refresh(self):
        from . import config
        from .skins import IMAGES, VIDEOS
        root = Path(config.data_root())
        folder = root / 'utils/skins'
        if self._thumbnail_cancel is not None:
            self._thumbnail_cancel.set()
        self._thumbnail_generation += 1
        self._thumbnail_items.clear()
        thumbnails = []
        # Keep the import widget alive, including its picker/drop connections.
        while self.count() > 1:
            self.takeItem(0)
        item = self._append_asset('默认背景', '', '默认')
        item.setToolTip('默认背景\n清除自定义背景，恢复默认背景')
        entries = []
        if folder.is_dir():
            with os.scandir(folder) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
        resolved_folder = folder.resolve() if entries else None
        formats = IMAGES | VIDEOS
        for entry in entries:
            path = Path(entry.path)
            suffix = path.suffix.lower()
            if suffix not in formats or not entry.is_file():
                continue
            name = _background_name(path)
            kind = '视频' if suffix in VIDEOS else '图片'
            relative = path.relative_to(root).as_posix()
            item = self._append_asset(name, relative, kind)
            imported = datetime.fromtimestamp(entry.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            location = path.resolve() if entry.is_symlink() else resolved_folder / entry.name
            item.setToolTip(f'{name}\n类型：{kind}\n导入时间：{imported}\n位置：{location}')
            self._thumbnail_items[relative] = item
            thumbnails.append((path, relative))
        self._loaded = True
        self.set_current(self._current)
        if thumbnails:
            from .skin_thumbnails import ThumbnailBatch
            job = ThumbnailBatch(thumbnails, self._thumbnail_generation, self._thumbnailReady)
            self._thumbnail_cancel = job.cancelled
            self.destroyed.connect(job.cancelled.set)
            QThreadPool.globalInstance().start(job)

    @Slot(int, str, QImage)
    def _thumbnail_ready(self, generation, path, image):
        if generation == self._thumbnail_generation and path in self._thumbnail_items:
            self._thumbnail_items[path].setData(Qt.UserRole + 2, QPixmap.fromImage(image))

    def set_current(self, path):
        self._current = path
        if self._loaded:
            self.clearSelection()
            item = self.item(0) if path == '' else self._thumbnail_items.get(path)
            if item is not None:
                self.setCurrentItem(item)

    def showEvent(self, event):
        if self.gridSize().isEmpty():
            self._update_metrics()
        super().showEvent(event)
        if not self._loaded:
            self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_metrics()

    def _update_metrics(self):
        # QListView reserves scrollbar space even before the first overflow.
        columns = max(1, round(self.width() / 144))
        available = self.width() - self.verticalScrollBar().sizeHint().width() - 1
        width = max(1, available // columns)
        size = QSize(width, self.ROW_HEIGHT)
        if size != self.gridSize():
            self.setGridSize(size)
