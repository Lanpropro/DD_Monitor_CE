"""Open just the free layout editor without loading rooms or players."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication

from ddm import theme
from ddm.free_layout_editor import FreeLayoutEditor


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    theme.apply('system')
    window = FreeLayoutEditor()
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
