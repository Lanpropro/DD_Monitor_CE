"""Cocoa WebEngine must not expose its private QObjects to Python app filters.

Even with PYSIDE-3409's type-name fix, WebEngine teardown can still enter
Shiboken's RTTI discovery on private objects without RTTI. A modal browser
temporarily suspends Python application filters; widget-local filters remain.
Restore the original order after the last browser and its profiles are deleted.
"""
import sys
import weakref

_gate = None


class _Gate:
    def __init__(self, application_type):
        self.install = application_type.installEventFilter
        self.remove = application_type.removeEventFilter
        self.filters = []
        self.count = 0
        self.suspended = False

        def install(app, observer):
            self.filters = [ref for ref in self.filters if ref() is not None and ref() is not observer]
            self.filters.append(weakref.ref(observer))
            if not self.suspended:
                self.install(app, observer)

        def remove(app, observer):
            self.filters = [ref for ref in self.filters if ref() is not None and ref() is not observer]
            self.remove(app, observer)

        application_type.installEventFilter = install
        application_type.removeEventFilter = remove

    def observers(self):
        from shiboken6 import isValid
        return [obj for ref in self.filters if (obj := ref()) is not None and isValid(obj)]

    def acquire(self):
        from PySide6.QtWidgets import QApplication
        if not self.suspended:
            self.suspended = True
            for observer in self.observers():
                self.remove(QApplication.instance(), observer)
        self.count += 1

    def release(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        self.count -= 1
        if self.count == 0:
            # destroyed() precedes child destruction. Wait until that stack has
            # unwound before disposing shared profiles and restoring filters.
            QTimer.singleShot(0, QApplication.instance(), self.finish)

    def finish(self):
        if self.count:
            return
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication
        from ..platform_profiles import _profiles
        profiles = list(_profiles.values())
        web_login = sys.modules.get('ddm.web_login')
        if web_login is not None and web_login._profile is not None:
            profiles.append(web_login._profile)
            web_login._profile = None
        _profiles.clear()
        for profile in profiles:
            profile.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if self.count:
            return
        self.suspended = False
        for observer in self.observers():
            self.install(QApplication.instance(), observer)


def install():
    global _gate
    if sys.platform == 'darwin' and _gate is None:
        from PySide6.QtWidgets import QApplication
        _gate = _Gate(QApplication)


def protect_browser(widget):
    install()
    if _gate is not None:
        _gate.acquire()
        widget.destroyed.connect(_gate.release)
