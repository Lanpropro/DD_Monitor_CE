"""Preserve message-box headings when macOS ignores native window titles."""
import sys


def install_message_boxes():
    if sys.platform != 'darwin':
        return
    from PySide6.QtWidgets import QMessageBox
    if getattr(QMessageBox, '_ddm_titles_installed', False):
        return

    def adapter(original, icon, defaults):
        def show(parent, title, text, buttons=defaults,
                 defaultButton=QMessageBox.StandardButton.NoButton, **kwargs):
            if kwargs:
                return original(parent, title, text, buttons, defaultButton, **kwargs)
            box = QMessageBox(parent)
            box.setProperty('appDialogTitle', title)
            box.setIcon(icon)
            box.setWindowTitle(title)
            box.setText(text)
            box.setStandardButtons(buttons)
            if defaultButton != QMessageBox.StandardButton.NoButton:
                box.setDefaultButton(defaultButton)
            try:
                return QMessageBox.StandardButton(box.exec())
            finally:
                box.deleteLater()
        return staticmethod(show)

    for name, icon, defaults in (
        ('question', QMessageBox.Question, QMessageBox.Yes | QMessageBox.No),
        ('information', QMessageBox.Information, QMessageBox.Ok),
        ('warning', QMessageBox.Warning, QMessageBox.Ok),
        ('critical', QMessageBox.Critical, QMessageBox.Ok),
    ):
        setattr(QMessageBox, name, adapter(getattr(QMessageBox, name), icon, defaults))
    QMessageBox._ddm_titles_installed = True
