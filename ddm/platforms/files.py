"""Conservative deletion of historical logs on POSIX systems."""
from pathlib import Path
import subprocess
import sys


def reveal_file(path):
    """Select an output file in the platform's file manager."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    path = Path(path).absolute()
    if path.is_file():
        command = (['/usr/bin/open', '-R', str(path)] if sys.platform == 'darwin' else
                   ['explorer.exe', '/select,', str(path)] if sys.platform == 'win32' else None)
        if command is not None:
            try:
                subprocess.Popen(command)
                return
            except OSError:
                pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))


def delete_inactive_log(path):
    path = Path(path)
    before = path.lstat()
    if path.is_symlink():
        raise OSError('Refusing to delete a linked log')
    # POSIX permits unlinking an open file. Check active writers explicitly;
    # unknown/denied scans retain the file instead of guessing it is inactive.
    try:
        result = subprocess.run(['/usr/sbin/lsof', '-t', '--', str(path)],
                                capture_output=True, timeout=5, check=False)
    except (subprocess.TimeoutExpired, OSError) as error:
        raise OSError('Unable to check log ownership') from error
    if result.returncode != 1 or result.stdout or result.stderr:
        raise OSError('Log is open or its ownership cannot be checked')
    after = path.lstat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size) != (
            after.st_dev, after.st_ino, after.st_mtime_ns, after.st_size):
        raise OSError('Log changed during the inactivity check')
    path.unlink()
