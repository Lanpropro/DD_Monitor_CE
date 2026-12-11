"""GUI-thread binding to the host-owned account and conditional device store."""
from PySide6.QtCore import QObject, Slot
from PySide6.QtCore import Signal

class BiliSession(QObject):
    changed = Signal(object)

    def __init__(self, context, parent=None, *, account_profile=None):
        super().__init__(parent)
        self.context = context
        self._account_profile = account_profile
        self._offer_profile = None

    def snapshot(self):
        return self.context.credentials('bilibili')

    def display_profile(self, generation):
        name, url, pixmap = self._account_profile(generation) if self._account_profile else ('', '', None)
        if self._offer_profile and self._offer_profile[0] == generation:
            _, fallback_name, fallback_url = self._offer_profile
            name, url = name or fallback_name, url or fallback_url
        return name, url, pixmap

    def remember_profile(self, generation, name, url):
        if name or url:
            self._offer_profile = (generation, name, url)

    @Slot(int, str)
    def publish_device(self, generation, value):
        self.context.update_credentials('bilibili', {'buvid3': value}, expected_generation=generation)

    def on_event(self, event, payload):
        if payload.get('platform') == 'bilibili' and event in ('account.changed', 'account.credentials_updated'):
            if event == 'account.changed':
                self._offer_profile = None
            self.changed.emit(self.snapshot())
