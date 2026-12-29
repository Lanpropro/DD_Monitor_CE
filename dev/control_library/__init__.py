"""Native component library for the developer build."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QLabel, QWidget
from PySide6.QtGui import QPixmap

from ddm import config, theme
from .index import BEWLY, SCENES


def isolate(app):
    """The gallery has a separate process. Keep its fixture paths until Qt shuts down."""
    if not hasattr(app, '_gallery_directory'):
        os.environ['DDM_NO_SAVE'] = '1'
        app._gallery_directory = TemporaryDirectory(prefix='ddm-control-library-')
        config.DATA_ROOT = app._gallery_directory.name
        config.CONFIG_PATH = str(Path(config.DATA_ROOT)/'config.json')


def build(key):
    from . import surfaces, controls
    owner = SCENES[key][4]
    if owner == 'candidate':
        from .candidates import build_candidate
        sample = build_candidate(key)
        sample.setAccessibleName(SCENES[key][1])
        return sample
    if owner == 'reference':
        from .bewly_catalog import preview
        return preview(key)
    if key in BEWLY:
        from . import bewly_dates, bewly_inputs, bewly_media
        modules = {'bewly_dates': bewly_dates, 'bewly_inputs': bewly_inputs, 'bewly_media': bewly_media}
        sample = modules[BEWLY[key][2]].build(key)
        sample.setAccessibleName(BEWLY[key][0])
        sample.setProperty('sourceClass', BEWLY[key][1].split(' · ')[0])
        return sample
    if key == 'lucide-bar':
        from .lucide_bar import LucideBar
        return LucideBar()
    if key == 'capture-entry':
        from .capture_entry import CaptureEntry
        return CaptureEntry()
    if key in ('text-buttons', 'plain-text-buttons'):
        from .text_buttons import TextButtons
        return TextButtons(plain=key == 'plain-text-buttons')
    if owner == 'match':
        mode = 'light' if theme.is_light() else 'dark'
        file = Path(config.REPO)/'docs/references/ui-control-match-qt'/f'{key}-{mode}.png'
        image = QPixmap(str(file))
        if image.isNull():
            raise FileNotFoundError(file)
        sample = QLabel()
        sample.setPixmap(image)
        sample.setProperty('readOnlySample', True)
        sample.setProperty('sourceClass', 'match_sync')
        return sample
    sample = getattr(controls if owner in ('settings','tile','extra','icons','sidebar') else surfaces, owner)(key)
    if owner == 'settings' or key in (
            'danmaku-font', 'scale-curve', 'settings-nav', 'theme-editor', 'settings-material',
            'shortcut-edit', 'blocked-users', 'menu-order', 'audio-response', 'cache-action', 'cache-pie'):
        # Detached controls no longer have the settings dialog as their window.
        sample.setProperty('settingsGlassContent', True)
        sample.setProperty('appearanceLight', theme.is_light())
        for widget in [sample, *sample.findChildren(QWidget)]:
            widget.setProperty('settingsSolid', True)
    return sample
