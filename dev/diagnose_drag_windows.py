"""Compatibility launcher for the Windows drag/OLE investigation."""
from pathlib import Path
import os
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
runpy.run_path(str(ROOT / 'main.py'), run_name='diagnostic_bootstrap')
from ddm import drag_diagnostics

if __name__ != '__main__':
    sys.modules[__name__] = drag_diagnostics
else:
    from dev.watch_development_hang import start_for_current_process
    start_for_current_process()
    Recorder = drag_diagnostics.Recorder
    path = ROOT / 'logs' / 'drag-windows.jsonl'
    from ddm.data_paths import user_home
    recorder = Recorder(path, fallback=user_home() / 'logs' / path.name)
    recorder.install()
    if os.environ.get('DDM_WINDOW_RESIZE_CAPTURE') == '1':
        from dev.diagnose_window_resize import WindowResizeTrace
        resize_trace = WindowResizeTrace(ROOT / 'logs' / 'window-resize.jsonl',
            profile_dpi=os.environ.get('DDM_WINDOW_DPI_PROFILE') == '1').install()
    if os.environ.get('DDM_NOTICE_CLOSE_CAPTURE') == '1':
        from dev.diagnose_notice_close import NoticeCloseTrace
        notice_close_trace = NoticeCloseTrace(ROOT / 'logs' / 'notice-close.jsonl')
        notice_close_trace.install()
    if os.environ.get('DDM_DANMAKU_MOTION_CAPTURE') == '1':
        from dev.diagnose_danmaku_motion import MotionTrace
        from dev.match_gui_dispatch import install as install_match_gui_dispatch
        from ddm import app as app_module
        if os.environ.get('DDM_MATCH_QUICK_DANMAKU') == '1' and (source := os.environ.get('DDM_MATCH_QUICK_PLUGIN')):
            from ddm.plugins import PluginManager
            from dev.match_quick_trial import install_plugin_source
            install_plugin_source(PluginManager, source)
        install_match_gui_dispatch(app_module)
        motion_trace = MotionTrace(ROOT / 'logs' / 'danmaku-motion.jsonl')
        motion_trace.install()
    if os.environ.get('DDM_SC_PAINT_CAPTURE') == '1':
        from dev.diagnose_super_chat import SuperChatTrace
        sc_trace = SuperChatTrace(ROOT / 'logs' / 'sc-paint')
        sc_trace.install()
    if os.environ.get('DDM_WALL_REPLACEMENT_CAPTURE') == '1':
        from dev.diagnose_wall_replacement import ReplacementTrace
        replacement_trace = ReplacementTrace(ROOT / 'logs' / 'wall-replacement.jsonl')
        replacement_trace.install()
    if os.environ.get('DDM_CONTROL_SWAP_CAPTURE') == '1':
        from dev.diagnose_control_swap import SwapTrace
        swap_trace = SwapTrace(ROOT / 'logs' / 'control-swap.jsonl')
        swap_trace.install()
    print('Window diagnostics:', path, file=sys.stderr, flush=True)
    runpy.run_path(str(ROOT / 'main.py'), run_name='__main__')
