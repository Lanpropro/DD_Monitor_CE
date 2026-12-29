"""One read-only preview for the Windows v1.1.6 r1 installation. No main application startup."""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QLabel, QLineEdit, QListWidget, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from ddm import bili
from ddm.bili_follow import BATCH_SIZE, FollowRead
from ddm.data_paths import installed, location_file


def local(path):
    import ctypes
    return (path.is_absolute() and ".." not in path.parts and len(path.drive) == 2
            and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6)
            and not any(p.is_symlink() or p.is_junction() for p in (*reversed(path.parents), path)))


def installations():
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\DDMonitorCE_is1"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as entry:
                    value = winreg.QueryValueEx(entry, "InstallLocation")[0]
                    if isinstance(value, str):
                        yield Path(value)
            except OSError:
                continue
    for var in ("LOCALAPPDATA", "ProgramFiles"):
        if os.getenv(var):
            yield Path(os.environ[var]) / ("Programs" if var == "LOCALAPPDATA" else "") / "DDMonitorCE"


def compatible(root):
    metadata = root / "ddm-build.json"
    try:
        if not local(metadata) or not installed(root) or not (root / "DD监控室CE.exe").is_file():
            return False
        info = json.loads(metadata.read_text(encoding="utf-8-sig"))
        return (isinstance(info, dict) and info.get("version") == "1.1.6" and info.get("revision") == 1
                and info.get("platform") == "windows-x64" and info.get("update_protocol") == 1
                and info.get("source_commit") == "0ec4a8e87019400c4a6337936526be4c9626c49c")
    except (OSError, ValueError):
        return False


def login(folder):
    roots = {folder} if compatible(folder) else {path for path in installations() if compatible(path)}
    if len(roots) != 1:
        return "未找到唯一匹配的 v1.1.6 修订 1 安装版"
    index = location_file(roots.pop())
    if not local(index):
        return "无法确认本地数据目录"
    mapping = json.loads(index.read_text(encoding="utf-8-sig")) if index.exists() else {}
    if not isinstance(mapping, dict) or mapping.get("pending"):
        return "数据目录待迁移或映射无效"
    home = Path(mapping.get("root") or index.parent.parent / "data" / index.stem)
    config = home / "utils/config.json"
    if not local(config) or not config.is_file():
        return "未找到安装版配置"
    state = json.loads(config.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or not isinstance(state.get("sessdata"), str) or not state["sessdata"]:
        return "安装版没有可用的登录态"
    bili.set_login_cookies(state["sessdata"], state.get("bili_jct", ""), state.get("buvid3", ""))
    return ""


def save(folder, read, result, elapsed):
    now = datetime.now().astimezone()
    total = read.total if read.total is not None else "未知"
    lines = ["DD监控室CE　B 站关注只读预览 3.0　批量 GET",
             now.isoformat(timespec="seconds"), result,
             f"关注列表{'已完成' if read.pages_done else '未完成'}　已读 {len(read.follows)}　总数 {total}",
             f"每批最多 {BATCH_SIZE} 人　尝试批次 {read.batches}　完成查询 {read.offset} 人",
             f"末批 HTTP {read.last_http or '未收到'}　类型 {read.last_type}",
             f"已识别房间 {len(read.rooms)}　未完成查询 {len(read.follows)-read.offset}　耗时 {elapsed:.1f} 秒",
             "本次不写入正式版，不使用历史缓存。未完成查询不代表没有直播间。"]
    name = now.strftime("DDM-Follow-GET-%Y%m%d-%H%M%S-%f.txt")
    home = Path.home()
    for dest in (folder, home / "Desktop", home / "Documents", home):
        try:
            if not local(dest) or dest.is_relative_to(Path(os.getenv("TEMP", "."))):
                continue
            path = dest / name
            with path.open("x", encoding="utf-8-sig") as output:
                output.write("\n".join(lines) + "\n")
            return path
        except OSError:
            continue


class Preview(QWidget):
    def __init__(self, folder):
        super().__init__()
        self.folder = folder
        self.read = FollowRead(preview=True)
        self.loader = None
        self.outcome = "读取中断"
        self.setWindowTitle("DD监控室CE  ·  关注读取测试 V3")
        self.resize(560, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        heading = QLabel("B 站关注预览")
        heading.setStyleSheet("font-size:22px; font-weight:600")
        layout.addWidget(heading)
        layout.addWidget(QLabel("使用安装版登录态读取一次，不添加主播，不上传报告。"))
        self.status = QLabel("正在查找安装版…")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索主播名称")
        self.search.textChanged.connect(self.filter_rows)
        self.list = QListWidget()
        self.hint = QLabel("完成后自动选中 TXT，请只发送该文件。")
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setWordWrap(True)
        self.exit = QPushButton("取消读取")
        self.exit.clicked.connect(self.close)
        for item in (self.status, self.progress, self.search, self.list, self.hint, self.exit):
            layout.addWidget(item)
        self.search.hide()
        QTimer.singleShot(0, self.start)

    def start(self):
        self.start_time = time.monotonic()
        try:
            error = login(self.folder)
        except (OSError, ValueError, TypeError, RuntimeError):
            error = "无法读取安装版登录态"
        if error:
            self.outcome = error
            self.finish()
            return
        worker = self.loader = bili.FollowLoader(self, read=self.read)
        worker.progress.connect(self.show_progress)
        worker.loaded.connect(self.show_rows)
        worker.failed.connect(self.failed)
        worker.login_required.connect(self.expired)
        worker.verification_required.connect(self.verification)
        worker.finished.connect(self.finish)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def failed(self, _):
        self.outcome = "读取失败"

    def expired(self):
        self.outcome = "登录已失效"

    def verification(self, _):
        self.outcome = "需要网页验证，已停止"

    def show_progress(self, text, value):
        self.status.setText(text)
        self.progress.setRange(0, 100 if value >= 0 else 0)
        self.progress.setValue(max(0, value))

    def show_rows(self, rows):
        self.outcome = "部分完成，" + self.read.partial if self.read.partial else "读取完成"
        for row in rows:
            label = ("待识别" if not row["room_id"] else "状态未知" if not row["live_known"]
                     else "直播中" if row["live"] else "未开播")
            self.list.addItem(f"{label}　{row['uname']}")
        self.search.setVisible(bool(rows))

    def filter_rows(self, text):
        for index in range(self.list.count()):
            item = self.list.item(index)
            item.setHidden(text.casefold() not in item.text().casefold())

    def finish(self):
        bili.set_sessdata("")
        self.loader = None
        self.progress.hide()
        self.exit.setText("关闭")
        self.exit.setEnabled(True)
        self.status.setText(f"{self.outcome}　关注 {len(self.read.follows)} 人，已识别 {len(self.read.rooms)} 个房间")
        path = save(self.folder, self.read, self.outcome, time.monotonic() - self.start_time)
        if not path:
            self.hint.setText("报告保存失败，请检查文件夹写入权限。")
            return
        self.hint.setText(f"请只发送这份 TXT，无需再次运行。\n{path}")
        if not os.getenv("DDM_NO_SAVE"):
            try:
                subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "explorer.exe"), "/select,", str(path)])
            except OSError:
                pass

    def closeEvent(self, event):
        if self.loader is not None:
            self.loader.requestInterruption()
            self.exit.setEnabled(False)
            self.status.setText("正在停止，当前请求结束后生成报告…")
            event.ignore()
        else:
            super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet("QWidget{font:15px 'Microsoft YaHei UI';background:#202329;color:#f1f3f5}"
                      "QLineEdit,QListWidget{background:#292e35;border:1px solid #424852;border-radius:6px;padding:6px}"
                      "QPushButton{background:#00779c;border-radius:6px;padding:8px}"
                      "QListWidget::item{padding:5px} QProgressBar::chunk{background:#00a1d6}")
    window = Preview(Path(sys.executable).parent)
    window.show()
    sys.exit(app.exec())
