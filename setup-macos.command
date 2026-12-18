#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
trap 'code=$?; if [[ -t 0 ]]; then printf "\n安装已结束（退出码 %s）。按回车关闭。" "$code"; read -r _reply; fi' EXIT
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ $(uname -s) != Darwin ]]; then
    echo "此安装入口仅用于 macOS。"
    exit 1
fi
if ! command -v brew >/dev/null; then
    echo "请先从 https://brew.sh 安装 Homebrew，再重新运行本文件。"
    exit 1
fi
export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_INSTALL_CLEANUP=1
brew install mpv ffmpeg python@3.12
if [[ ! -x .venv/bin/python ]]; then
    "$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
fi
# Python.org installations may lack their bundled certificate setup. Keep an
# explicitly configured CA, otherwise use macOS's standard trust bundle.
if [[ -z ${PIP_CERT:-} && -f /etc/ssl/cert.pem ]]; then
    export PIP_CERT=/etc/ssl/cert.pem
fi
.venv/bin/python -m pip install -r requirements.txt
./run.command --check
echo "安装完成。以后双击 run.command 即可启动。"
