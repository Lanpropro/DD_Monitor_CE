"""Locate a Chromium browser for the application's disposable login profile."""
import os
from pathlib import Path
import sys


def find_browser():
    if sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            for relative in ("Google Chrome.app/Contents/MacOS/Google Chrome",
                             "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                             "Chromium.app/Contents/MacOS/Chromium"):
                path = base / relative
                if path.is_file():
                    return str(path)
    elif sys.platform == "win32":
        for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                     os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                     os.environ.get("LOCALAPPDATA", "")):
            if not base:
                continue
            for relative in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                path = Path(base) / relative
                if path.is_file():
                    return str(path)
    raise RuntimeError("未找到 Chrome 或 Edge，请安装其中一个浏览器，或使用 OAuth 授权")
