"""Render official announcements without handing untrusted URLs to Qt's resource loader."""
import re

from PySide6.QtCore import QBuffer, QIODevice, Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices, QImage, QImageReader, QPainter, QPalette, QTextCharFormat, QTextCursor, QTextDocument,
    QTextFormat, QTextImageFormat, QTextLength,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .release_repository import APP_REPOSITORY


_IMAGE_ROOT = f"https://raw.githubusercontent.com/{APP_REPOSITORY}/main/docs/assets/announcements/"
_IMAGE_URL = re.compile(re.escape(_IMAGE_ROOT) + r"[A-Za-z0-9_-]{1,80}\.(?:png|jpe?g|webp)")
_MAX_BYTES = 5 * 1024 * 1024
_MAX_IMAGES = 4


def is_https(url):
    return url.isValid() and url.scheme() == "https" and bool(url.host()) and not url.userInfo()


def _open_link(url):
    if is_https(url):
        QDesktopServices.openUrl(url)


def _document(body, markdown):
    doc = QTextDocument()
    # Inspect all image references before layout can request local or external resources.
    doc.setLayoutEnabled(False)
    if markdown:
        doc.setMarkdown(markdown, QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)
    else:
        doc.setPlainText(body)
    return doc


def _images(doc):
    cursor = doc.find("\ufffc")
    while not cursor.isNull():
        fmt = cursor.charFormat()
        if fmt.isImageFormat():
            yield cursor, fmt.toImageFormat()
        cursor = doc.find("\ufffc", cursor.position())


def _alt(fmt):
    return fmt.property(QTextFormat.ImageAltText) or "公告图片"


def markdown_to_plain(markdown):
    """Generate a readable body for clients that only display plain text."""
    doc = _document("", markdown)
    for cursor, fmt in _images(doc):
        cursor.insertText(f"[{_alt(fmt)}]", QTextCharFormat())
    lines = []
    block = doc.begin()
    while block.isValid():
        lines.append(("• " if block.textList() else "") + block.text().replace("\u2028", "\n"))
        block = block.next()
    return "\n".join(lines).strip()


def _decode(data):
    if not data or len(data) > _MAX_BYTES:
        return QImage()
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.ReadOnly)
    reader = QImageReader(buffer)
    if bytes(reader.format()) not in (b"png", b"jpeg", b"webp"):
        return QImage()
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 20_000_000 or reader.imageCount() > 1:
        return QImage()
    reader.setAutoTransform(True)
    if max(size.width(), size.height()) > 1600:
        reader.setScaledSize(size.scaled(1600, 1600, Qt.KeepAspectRatio))
    return reader.read()


def _replace(doc, source, data):
    image = _decode(data)
    if not image.isNull():
        doc.addResource(QTextDocument.ImageResource, QUrl(source), image)
    for cursor, fmt in _images(doc):
        if fmt.name() != source:
            continue
        if image.isNull():
            cursor.insertText(f"[{_alt(fmt)} · 图片加载失败]", QTextCharFormat())
        else:
            fmt.setMaximumWidth(QTextLength(QTextLength.PercentageLength, 100))
            cursor.setCharFormat(fmt)
    doc.markContentsDirty(0, doc.characterCount())


class _ImageLoader(QNetworkAccessManager):
    """Owned by the reading window. No requests run during the startup check."""

    def __init__(self, doc):
        super().__init__(doc)
        self.doc = doc
        self.finished.connect(self._finished)

    def fetch(self, source):
        request = QNetworkRequest(QUrl(source))
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        request.setTransferTimeout(10000)
        reply = self.get(request)
        reply.setReadBufferSize(_MAX_BYTES + 1)
        reply.readyRead.connect(self._limit)

    def _limit(self):
        reply = self.sender()
        if reply.bytesAvailable() > _MAX_BYTES:
            reply.abort()

    def _finished(self, reply):
        ok = (reply.error() == QNetworkReply.NoError and reply.bytesAvailable() <= _MAX_BYTES
              and reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) == 200)
        _replace(self.doc, reply.url().toString(), reply.readAll() if ok else None)
        reply.deleteLater()


def set_announcement_content(browser, body, link, markdown="", *, preview_images=None):
    """Use the same renderer for published bulletins and offline editor previews."""
    doc = _document(body, markdown)
    doc.setDefaultFont(browser.font())
    sources = {}
    for cursor, fmt in _images(doc):
        source = fmt.name()
        if not _IMAGE_URL.fullmatch(source) or (source not in sources and len(sources) >= _MAX_IMAGES):
            cursor.insertText(f"[{_alt(fmt)}]", QTextCharFormat())
        else:
            sources[source] = None

    # Older publishers stored the selected picture only in the original-link field.
    original = link.toString()
    if _IMAGE_URL.fullmatch(original) and original not in sources and len(sources) < _MAX_IMAGES:
        cursor = QTextCursor(doc)
        cursor.movePosition(QTextCursor.End)
        cursor.insertBlock()
        fmt = QTextImageFormat()
        fmt.setName(original)
        cursor.insertImage(fmt)
        sources[original] = None

    doc.setParent(browser)
    if preview_images is not None:
        for source in sources:
            _replace(doc, source, preview_images.get(source))
    elif sources:
        loader = _ImageLoader(doc)
        placeholder = QImage(136, 28, QImage.Format_ARGB32)
        placeholder.fill(Qt.transparent)
        with QPainter(placeholder) as painter:
            painter.setPen(browser.palette().color(QPalette.Text))
            painter.drawText(placeholder.rect(), Qt.AlignVCenter, "图片加载中…")
        for source in sources:
            doc.addResource(QTextDocument.ImageResource, QUrl(source), placeholder)
            loader.fetch(source)

    browser.setOpenLinks(False)
    browser.setOpenExternalLinks(False)
    browser.anchorClicked.connect(_open_link)
    doc.setLayoutEnabled(True)
    browser.setDocument(doc)
