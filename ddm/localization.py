"""加载 Qt 自带中文翻译，统一标准控件和网页控件的默认菜单。"""
from pathlib import Path

from PySide6 import QtCore
from PySide6.QtCore import QLibraryInfo, QTranslator


def install_chinese_translations(app):
    if getattr(app, "_chinese_translators", None):
        return
    binding = Path(QtCore.__file__).parent
    directories = dict.fromkeys((Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath)),
                                 binding / 'translations', binding / 'Qt/translations'))
    app._chinese_translators = []
    for catalog in ("qtbase_zh_CN", "qtwebengine_zh_CN"):
        translator = QTranslator(app)
        for directory in directories:
            if translator.load(str(directory / f"{catalog}.qm")):
                app.installTranslator(translator)
                app._chinese_translators.append(translator)
                break
