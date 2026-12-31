"""Continuous rectangular surfaces while Qt retains control contents and geometry.

Qt style sheets only expose circular corner arcs. Keep their layout and text
rules, and draw the rectangular fills/outlines with one shared path instead.
"""
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
import math
import re
import time
from weakref import WeakKeyDictionary

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPalette, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QApplication, QAbstractItemView, QCheckBox, QMenu,
                              QStyle, QStyleOptionButton, QWidget)


from . import startup_timing
from .corner_geometry import continuous_path
from .dock_feedback import hovered


_RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_ATTR = re.compile(r'\[([\w-]+)(?:\s*=\s*[\"\']?([^\]"\']*)[\"\']?)?\]')
_STATE = re.compile(r'(?<!:):(?!:)(!?[\w-]+)')
_compiled = {}
_roots = set()
_ancestor_properties = set()
_filter = None
_repaint_trace = None
_POPUP_GEOMETRY_EVENTS = (QEvent.Polish, QEvent.Resize, QEvent.Show, QEvent.StyleChange)
_SURFACE_EVENTS = frozenset((*_POPUP_GEOMETRY_EVENTS, QEvent.DynamicPropertyChange, QEvent.ParentChange,
                             QEvent.EnabledChange, QEvent.Paint))


def _terminal(selector):
    return re.sub(r'\[[^]]*\]|(?<!:):(?!:)[!\w-]+', '', selector.split()[-1])


@lru_cache(maxsize=128)
def _rules(source):
    source = _COMMENT.sub('', source)
    if '{' not in source and ':' in source:
        source = '* {' + source + '}'
    result = []
    for selectors, body in _RULE.findall(source):
        declarations = {}
        for declaration in body.split(';'):
            if ':' in declaration:
                key, value = declaration.split(':', 1)
                declarations[key.strip()] = value.strip()
        for selector in selectors.split(','):
            selector = selector.strip()
            if selector:
                for part in selector.split()[:-1]:
                    _ancestor_properties.update(name for name, _value in _ATTR.findall(part))
                specificity = (selector.count('#')*100 +
                    (len(_ATTR.findall(selector))+len(_STATE.findall(selector)))*10 +
                    len(re.findall(r'(?:^|\s|>)Q\w+', selector)))
                result.append((selector, declarations, specificity))
    return result


def source_stylesheet(style):
    return _compiled.get(style, (style, ()))[0]


def stylesheet(source, *, application=False):
    """Convert surface rules only; padding, border widths and content stay in QSS."""
    if not source or source in _compiled:
        return source
    rules = _rules(source)
    local_roots = {_terminal(s) for s, d, _n in rules
                   if any(k.startswith('border-') and k.endswith('radius') for k in d)}
    if application:
        _roots.update(local_roots - {'*'})
    affected = local_roots | _roots
    result = []
    changed = False
    for selector, declarations, _specificity in rules:
        values = dict(declarations)
        terminal = _terminal(selector)
        # Sliders, radio buttons and scrollbar handles intentionally stay circular.
        supported = ('::' not in terminal or terminal.endswith('::item') or
                     terminal in ('QCheckBox::indicator', '#NavCheck::indicator'))
        # A typed state rule (QPushButton#IconButton:pressed) can still
        # change the surface supplied by its untyped #IconButton rule.
        identity = re.sub(r'^\w+(?=#)', '', terminal)
        if supported and (terminal in affected or identity in affected):
            for key, value in list(values.items()):
                if key in ('background', 'background-color') and not value.startswith(('url(', 'qlineargradient', 'qradialgradient')):
                    values[key] = 'transparent'
                    changed = True
                elif key == 'border' or re.fullmatch(r'border-(top|right|bottom|left)', key):
                    if value not in ('none', '0', '0px'):
                        values[key] = re.sub(r'(#[\da-fA-F]+|rgba?\([^)]*\)|palette\([^)]*\)|[a-zA-Z]+)$',
                                             'transparent', value)
                        changed = True
                elif key.startswith('border-') and key.endswith('color'):
                    values[key] = 'transparent'
                    changed = True
                elif key.startswith('border-') and key.endswith('radius'):
                    values[key] = '0'
                    changed = True
                elif key == 'border-image':
                    values[key] = 'none'
                    changed = True
        result.append(selector+' {'+';'.join(k+':'+v for k,v in values.items())+';}')
    if not changed:
        return source
    # Different fills/radii can reduce to the same native transparent QSS.
    # Keep their source recipes distinct without adding a dynamic Qt property.
    rendered = '\n'.join(result) + '\n/* continuous:'+sha256(source.encode()).hexdigest()[:20]+' */'
    _compiled[rendered] = (source, rules)
    app = QApplication.instance()
    if app is not None:
        install(app)
    return rendered


def _states(widget):
    return {'hover': hovered(widget), 'focus': widget.hasFocus(),
            'disabled': not widget.isEnabled(),
            'pressed': getattr(widget, 'isDown', lambda: False)(),
            'checked': getattr(widget, 'isChecked', lambda: False)(),
            'selected': False, 'horizontal': True, 'vertical': False}


@lru_cache(maxsize=128)
def _indexed(source):
    by_id, by_type = {}, {}
    rules = _compiled.get(source)
    rules = rules[1] if rules is not None else _rules(source)
    for index, rule in enumerate(rules):
        terminal = rule[0].split()[-1]
        identity = re.search(r'#([\w-]+)', terminal)
        if identity:
            by_id.setdefault(identity[1], []).append((index, rule))
        else:
            kind = re.match(r'\w+|\*', terminal)
            by_type.setdefault(kind[0] if kind else '*', []).append((index, rule))
    return by_id, by_type


@lru_cache(maxsize=1024)
def _selector_terms(selector):
    controls = re.findall(r'::([\w-]+)', selector)
    bare = re.sub(r'\[[^]]*\]|::[\w-]+|(?<!:):(?!:)[!\w-]+', '', selector)
    identity = re.search(r'#([\w-]+)', bare)
    return (controls[0] if controls else '', bare.split('#', 1)[0], identity[1] if identity else '',
            _ATTR.findall(selector), _STATE.findall(selector))


def _simple(widget, selector, states, subcontrol):
    control, kind, identity, attributes, conditions = _selector_terms(selector)
    if control != subcontrol or (identity and widget.objectName() != identity):
        return False
    if kind and kind != '*' and not widget.inherits(kind):
        return False
    for name, value in attributes:
        actual = widget.property(name)
        if value:
            actual = str(actual).lower() if isinstance(actual, bool) else str(actual)
            if actual != value.strip():
                return False
        elif actual is None:
            return False
    if conditions and states is None:
        states = _states(widget)
    for state in conditions:
        if bool(states.get(state.lstrip('!'), False)) == state.startswith('!'):
            return False
    return True


def _matches(widget, selector, states, subcontrol=''):
    parts = selector.replace('>', ' > ').split()
    if not parts or not _simple(widget, parts[-1], states, subcontrol):
        return False
    index = len(parts)-2
    parent = widget.parentWidget()
    while index >= 0:
        direct = parts[index] == '>'
        if direct:
            index -= 1
        while parent is not None and not _simple(parent, parts[index], None, ''):
            if direct:
                return False
            parent = parent.parentWidget()
        if parent is None:
            return False
        parent = parent.parentWidget()
        index -= 1
    return True


def _color(value, palette):
    from . import theme
    if value in ('none', '', 'transparent'):
        return QColor(Qt.transparent)
    match = re.fullmatch(r'palette\(([^)]+)\)', value)
    if match:
        roles = {name.lower().replace('_',''): role for name, role in QPalette.ColorRole.__members__.items()}
        # QSS's transparent native background changes a widget's Base/Button
        # brushes. These tokens belong to the application's stable theme palette.
        return QApplication.palette().color(roles[match[1].replace('-','')])
    color = theme.qcolor(value)
    if value.startswith('rgba('):
        alpha = float(value[5:-1].split(',')[-1].strip())
        # CSS uses 0..1, while a few generated legacy rules use the Qt
        # 0..255 form. Do not multiply an already byte-sized alpha again.
        color.setAlpha(round(alpha * 255) if alpha <= 1 else round(alpha))
    return color


@lru_cache(maxsize=128)
def _number(value):
    match = re.match(r'[\d.]+', value)
    return float(match[0]) if match else 0


@lru_cache(maxsize=32)
def _image(path):
    return QPixmap(path)


_wallpaper_caches = WeakKeyDictionary()


class _WallpaperSurfaceCache:
    """Reuse translucent fills and outlines while wallpaper repaints the same controls."""
    limit = 12 * 1024 * 1024

    def __init__(self):
        self.images = OrderedDict()
        self.bytes = 0

    def draw(self, painter, rect, values, palette):
        fill = values.get('background-color', values.get('background', 'transparent'))
        if fill.startswith(('url(', 'qlineargradient', 'qradialgradient')):
            return False
        trans = painter.deviceTransform()
        scale = painter.device().devicePixelRatioF()
        if (trans.m11() != scale or trans.m22() != scale or trans.m12() or trans.m21()
                or not trans.isAffine() or painter.opacity() != 1
                or painter.compositionMode() != QPainter.CompositionMode_SourceOver
                or not rect.isValid() or values.get('border-image')):
            return _draw_surface(painter, rect, values, palette)
        # Begin at a device-pixel boundary. Fractional DPI and nested widget
        # origins can put the antialiased outline between two physical pixels.
        dx = (trans.dx() + rect.x() * scale) % 1
        dy = (trans.dy() + rect.y() * scale) % 1
        width, height = rect.width(), rect.height()
        pixels_w, pixels_h = math.ceil(width * scale + dx), math.ceil(height * scale + dy)
        cost = pixels_w * pixels_h * 4
        if cost > self.limit // 2:
            return _draw_surface(painter, rect, values, palette)
        key = (tuple(values.items()), width, height, scale, dx, dy, QApplication.palette().cacheKey())
        image = self.images.get(key)
        if image is None:
            image = QPixmap(pixels_w, pixels_h)
            if image.isNull():
                return _draw_surface(painter, rect, values, palette)
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            with QPainter(image) as brush:
                if not _draw_surface(brush, QRectF(dx / scale, dy / scale, width, height), values, palette):
                    return False
            while self.bytes + cost > self.limit:
                _, oldest = self.images.popitem(last=False)
                self.bytes -= oldest.width() * oldest.height() * 4
            self.images[key] = image
            self.bytes += cost
        else:
            self.images.move_to_end(key)
        painter.drawPixmap(QPointF(rect.x() - dx / scale, rect.y() - dy / scale), image)
        return True


def set_wallpaper_animation(window, active):
    if active:
        if window not in _wallpaper_caches:
            _wallpaper_caches[window] = _WallpaperSurfaceCache()
    else:
        _wallpaper_caches.pop(window, None)


def _paint(painter, rect, values, palette):
    if _wallpaper_caches and isinstance(device := painter.device(), QWidget):
        cache = _wallpaper_caches.get(device.window())
        if cache is not None and any(key.endswith('radius') for key in values):
            return cache.draw(painter, rect, values, palette)
    return _draw_surface(painter, rect, values, palette)


@lru_cache(maxsize=512)
def _outline(bounds, radius, radii, width):
    rect = QRectF(*bounds)
    inset = width / 2
    surface = rect.adjusted(inset, inset, -inset, -inset)
    uniform = len(set(radii)) == 1
    if uniform and radius >= min(rect.width(), rect.height()) / 2 - 1:
        path = QPainterPath()
        path.addRoundedRect(surface, max(0, radius - inset), max(0, radius - inset))
    else:
        path = continuous_path(surface, max(0, radius - inset), corners=(
            None if uniform else tuple(max(0, r - inset) for r in radii)))
    return surface, path


def _draw_surface(painter, rect, values, palette):
    radius = _number(values.get('border-radius', '0'))
    radii = tuple(_number(values.get('border-'+corner+'-radius', str(radius)))
                  for corner in ('top-left','top-right','bottom-right','bottom-left'))
    if not any(key.endswith('radius') for key in values):
        return False
    border = values.get('border', 'none').split(maxsplit=2)
    width = _number(values.get('border-width', border[0]))
    color = values.get('border-color', border[2] if len(border)>2 else 'transparent')
    fill = values.get('background-color', values.get('background', 'transparent'))
    if fill.startswith(('url(', 'qlineargradient', 'qradialgradient')):
        return False
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(_color(color, palette), width) if width else QPen(Qt.NoPen)
    border_style = values.get('border-style', border[1] if len(border)>1 else 'solid')
    pen.setStyle({'dashed':Qt.DashLine,'dotted':Qt.DotLine,'none':Qt.NoPen}.get(border_style,pen.style()))
    painter.setPen(pen)
    painter.setBrush(_color(fill, palette))
    # Reuse only immutable geometry. Theme colors and wallpaper remain live.
    surface, path = _outline(rect.getRect(), radius, radii, width)
    # A square, borderless fill must cover whole pixels up to the shared
    # widget edge. Antialiasing it blends in the wallpaper at fractional DPI.
    if not width and not any(radii) and not painter.deviceTransform().isRotating():
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(surface, painter.brush())
        painter.setRenderHint(QPainter.Antialiasing)
    else:
        painter.drawPath(path)
    image = re.search(r'url\(["\']?([^\)"\']+)["\']?\)', values.get('border-image',''))
    if image:
        painter.save()
        painter.setClipPath(path)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(QRectF(rect), _image(image[1]), QRectF(_image(image[1]).rect()))
        painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
    if not any(key in values for key in ('border-top', 'border-right', 'border-bottom', 'border-left')):
        painter.restore()
        return True
    for side, start, end in (
            ('top', surface.topLeft(), surface.topRight()),
            ('right', surface.topRight(), surface.bottomRight()),
            ('bottom', surface.bottomLeft(), surface.bottomRight()),
            ('left', surface.topLeft(), surface.bottomLeft())):
        edge = values.get('border-'+side, '').split(maxsplit=2)
        if len(edge) == 3 and _number(edge[0]):
            painter.setClipPath(path)
            painter.setPen(QPen(_color(edge[2], palette), _number(edge[0])))
            painter.drawLine(start, end)
    painter.restore()
    return True


class SurfaceFilter(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.cache = WeakKeyDictionary()
        self.changing = False
        self.global_style = None

    def values(self, widget, subcontrol='', overrides=None, *, sample=None):
        states = _states(widget)
        states.update(overrides or {})
        if self.global_style is None:
            self.global_style = QApplication.instance().styleSheet()
        sources = [self.global_style]
        ancestors = []
        current = widget
        while current is not None:
            ancestors.append(current)
            current = current.parentWidget()
        sources.extend(source for w in reversed(ancestors) if (source := w.styleSheet()))
        key = widget.objectName(), subcontrol, tuple(states.items()), tuple(sources)
        cached = self.cache.setdefault(widget, {})
        if key in cached:
            return cached[key]
        if sample is not None:
            sample['misses'] += 1
        result = {}
        for source in sources:
            by_id, by_type = _indexed(source)
            candidates = list(by_id.get(widget.objectName(), ()))
            for kind, rows in by_type.items():
                if kind == '*' or widget.inherits(kind):
                    candidates.extend(rows)
            matched = [(priority, i, values) for i, (selector, values, priority) in candidates
                       if _matches(widget, selector, states, subcontrol)]
            for _priority, _index, values in sorted(matched, key=lambda row: row[:2]):
                if 'border' in values:
                    for prop in tuple(result):
                        if prop.startswith('border-') and not prop.endswith('radius'):
                            result.pop(prop)
                result.update(values)
        cached[key] = result
        return result

    def _sync_popup_mask(self, widget):
        # A combo's rounded surface belongs to the view in a stock QComboBox
        # and to the popup window itself in SelectControl.
        surface = widget
        if widget.inherits('QComboBoxPrivateContainer') and widget.objectName() != 'SelectPopup':
            surface = widget.findChild(QAbstractItemView)
        if surface is None or surface.property('customControlSurface'):
            return
        radius = _number(self.values(surface).get('border-radius', '0'))
        if radius:
            if QApplication.platformName() == 'windows' and not widget.isVisible():
                # The Win32 CS_DROPSHADOW follows the HWND's bounding box.
                flags = widget.windowFlags()
                hints = Qt.NoDropShadowWindowHint
                if isinstance(widget, QMenu):
                    # Windows needs a frameless menu for per-pixel alpha at the corners.
                    hints |= Qt.FramelessWindowHint
                if flags & hints != hints:
                    widget.setWindowFlags(flags | hints)
                widget.setAttribute(Qt.WA_TranslucentBackground)
            rect = widget.rect()
            translucent = widget.testAttribute(Qt.WA_TranslucentBackground)
            # Leave room for antialiasing and native region rounding at fractional DPI.
            bounds = rect.adjusted(-2, -2, 2, 2) if translucent else rect
            outline = continuous_path(bounds, radius)
            mask = QRegion(outline.toFillPolygon().toPolygon())
            if translucent:
                # Keep the four outer corners outside the hit area even for small radii.
                mask &= QRegion(rect.adjusted(1, 0, -1, 0)) | QRegion(rect.adjusted(0, 1, 0, -1))
            widget.setMask(mask)
        elif widget.property('continuousPopupMask'):
            widget.clearMask()
        if bool(widget.property('continuousPopupMask')) != bool(radius):
            widget.setProperty('continuousPopupMask', bool(radius))

    def eventFilter(self, widget, event):
        if not isinstance(widget, QWidget):
            return False
        kind = event.type()
        if kind not in _SURFACE_EVENTS:
            return False
        if kind in (QEvent.Polish, QEvent.StyleChange) and not self.changing:
            source = widget.styleSheet()
            rendered = stylesheet(source)
            if rendered != source:
                self.changing = True
                try:
                    widget.setStyleSheet(rendered)
                finally:
                    self.changing = False
            self.global_style = None
            self.cache.pop(widget, None)
        elif kind in (QEvent.DynamicPropertyChange, QEvent.ParentChange, QEvent.EnabledChange):
            # A leaf cannot participate as an ancestor in any cached selector.
            if (kind == QEvent.DynamicPropertyChange and bytes(event.propertyName()).decode() in _ancestor_properties
                    and widget.findChild(QWidget, options=Qt.FindDirectChildrenOnly) is not None):
                self.cache.clear()
            else:
                self.cache.pop(widget, None)
        elif kind == QEvent.Paint and not widget.property('customControlSurface'):
            observer = startup_timing.surface_observer
            trace = _repaint_trace
            if trace is not None:
                sample = trace.surface(widget)
            if observer is not None or trace is not None:
                started = time.perf_counter()
            if trace is None:
                values = self.values(widget)
            else:
                values = self.values(widget, sample=sample)
                resolved = time.perf_counter()
            adapted = widget.objectName() == 'Tile' and widget.property('videoAdapted')
            if adapted or (not widget.property('tileButton') and any(key.endswith('radius') for key in values)):
                with QPainter(widget) as painter:
                    if widget.objectName() == 'Tile' and (adapted or widget.property('skinBackground')):
                        backdrop = getattr(widget.parentWidget(), 'paint_tile_backdrop', None)
                        if backdrop is not None:
                            # A native tile can repaint over its previous tinted pixels.
                            backdrop(widget, painter, event.rect())
                    _paint(painter, widget.rect(), values, widget.palette())
            if observer is not None or trace is not None:
                ended = time.perf_counter()
            if trace is not None:
                trace.paint(sample, values, started, resolved, ended)
            if observer is not None:
                observer(widget, started, ended)
            if isinstance(widget, QMenu) and widget.activeAction() is not None:
                painter = QPainter(widget)
                _paint(painter, widget.actionGeometry(widget.activeAction()),
                       self.values(widget, 'item', {'selected':True}), widget.palette())
                painter.end()
            if isinstance(widget, QCheckBox):
                option = QStyleOptionButton()
                widget.initStyleOption(option)
                rect = widget.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, widget)
                painter = QPainter(widget)
                _paint(painter, rect, self.values(widget, 'indicator'), widget.palette())
                painter.end()
            view = widget.parentWidget()
            if (isinstance(view, QAbstractItemView) and widget is view.viewport()
                    and not view.property('customItemSurface')):
                hovered = view.indexAt(widget.mapFromGlobal(QCursor.pos()))
                indexes = view.selectionModel().selectedIndexes()
                if hovered.isValid() and hovered not in indexes:
                    indexes.append(hovered)
                painter = QPainter(widget)
                for index in indexes:
                    rect = view.visualRect(index)
                    if widget.rect().intersects(rect):
                        _paint(painter, rect, self.values(view, 'item', {
                            'selected': view.selectionModel().isSelected(index),
                            'hover': index == hovered}), view.palette())
                painter.end()
        if kind in _POPUP_GEOMETRY_EVENTS and widget.windowType() == Qt.Popup:
            if kind == QEvent.Resize and widget.isVisible() and widget.inherits('QComboBoxPrivateContainer'):
                # Qt's combo resizeEvent clears its own mask after event filters run.
                QTimer.singleShot(0, widget, lambda: self._sync_popup_mask(widget))
            else:
                self._sync_popup_mask(widget)
        return False


def install(app):
    global _filter
    if _filter is None:
        _filter = SurfaceFilter(app)
        app.installEventFilter(_filter)
