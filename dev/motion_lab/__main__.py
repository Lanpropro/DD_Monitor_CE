import sys

from PySide6.QtWidgets import QApplication

from ddm import theme
from dev.control_library import isolate
from .window import Lab


def main():
    app = QApplication(sys.argv)
    isolate(app)
    theme.apply('dark')
    window = Lab(controls='--controls' in sys.argv)
    area = app.primaryScreen().availableGeometry()
    window.resize(min(window.width(), area.width() - 32), min(window.height(), area.height() - 64))
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
