"""Bind the experimental D3D11 layer to the existing native video children."""
import ctypes as c
from PySide6.QtGui import QImage


class Composition:
    def __init__(self, dll_path, tiles):
        self.tiles = tiles
        self.dll = dll = c.OleDLL(str(dll_path))
        ptr, uint = c.c_void_p, c.c_uint
        dll.create_wall.argtypes = [c.POINTER(ptr), uint, c.POINTER(ptr)]
        dll.clear_tile.argtypes = [ptr, uint]
        dll.add_text.argtypes = [ptr, uint, ptr, uint, uint, uint] + [c.c_float] * 4
        dll.commit_wall.argtypes = [ptr]
        dll.close_wall.argtypes = [ptr]
        dll.close_wall.restype = None
        self.handle = ptr()
        windows = (ptr * len(tiles))(*(int(t.video.winId()) for t in tiles))
        dll.create_wall(windows, len(tiles), c.byref(self.handle))

    def submit(self):
        for index, tile in enumerate(self.tiles):
            self.dll.clear_tile(self.handle, index)
            overlay = tile.video_danmaku
            if not overlay.isVisible():
                continue
            scale = tile.video.devicePixelRatioF()
            for comment in overlay.comments:
                image = comment.image.toImage().convertToFormat(QImage.Format_ARGB32_Premultiplied)
                speed = 0 if overlay.paused or comment.held else comment.motion_speed
                self.dll.add_text(self.handle, index, c.addressof(c.c_ubyte.from_buffer(image.bits())),
                                  image.width(), image.height(), image.bytesPerLine(),
                                  scale / image.devicePixelRatioF(), comment.x * scale,
                                  comment.lane * overlay.lane_height() * scale, speed * scale)
        self.dll.commit_wall(self.handle)

    def close(self):
        self.dll.close_wall(self.handle)
