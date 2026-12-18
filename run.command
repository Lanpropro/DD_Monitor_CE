#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
# Keep errors readable when Finder opens a fresh Terminal window.
trap 'code=$?; if [[ $code -ne 0 && -t 0 ]]; then printf "\n启动失败（%s）。按回车关闭。" "$code"; read -r _reply; fi' EXIT
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}"
export LC_NUMERIC=C
export DDM_SETTINGS_PROCESS=1
export DDM_QTQUICK_DANMAKU=1
if [[ ! -x .venv/bin/python ]]; then
    echo "请先双击 setup-macos.command 安装运行环境。"
    exit 1
fi
.venv/bin/python - <<'PY'
import shutil
import sys
try:
    from PySide6.QtCore import qVersion
    import mpv
    core = mpv.MPV(vo='null', ao='null', config=False, load_scripts=False)
    try:
        print(f'Python {sys.version.split()[0]} / Qt {qVersion()} / mpv {core.mpv_version}')
    finally:
        core.terminate()
except (ImportError, OSError, RuntimeError) as error:
    print(f'运行环境不完整：{error}\n请运行 setup-macos.command 后重试。', file=sys.stderr)
    raise SystemExit(1)
if not shutil.which('ffmpeg'):
    print('提示：尚未安装 FFmpeg，录制和回放不可用。请执行 brew install ffmpeg。')
PY
if [[ ${1:-} == --check ]]; then
    exit 0
fi
if [[ ${1:-} == --test-playback ]]; then
    exec .venv/bin/python dev/checks/bootstrap.py dev/check_macos_playback.py
fi
exec .venv/bin/python main.py "$@"
