"""Native component library for the developer build."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QLabel
from PySide6.QtGui import QPixmap

from ddm import config, theme
from .index import SCENES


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
    return getattr(controls if owner in ('settings','tile','extra','icons') else surfaces, owner)(key)
