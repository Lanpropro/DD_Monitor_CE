"""Select reviewed offline checks only. Unknown code keeps the full regression gate."""
from pathlib import Path
import subprocess


# Module prefixes, additional offline cases, and whether CI needs native Windows coverage.
AREAS = (
    ('settings appearance theme ui/ motion', 'general_settings settings_autosave settings_layout appearance_options', False),
    ('app_notices notice notification live_alert', 'main_notices notification_center', False),
    ('system_tray', 'system_tray', False),
    ('bili_viewing bili_intimacy', 'bili_viewing bili_intimacy', False),
    ('bili_intimacy room_medals', 'bili_intimacy room_medals room_medal_ui', False),
    ('bili_interaction/audience_', 'room_audience room_info_rail', False),
    ('medal_panel medal_chip sidebar_item', 'room_medal_ui room_info_rail', True),
    ('info_rail room_info', 'room_info_rail room_audience room_medal_ui room_medals playback_badges live_elapsed', True),
    ('bili_', 'bili_plugin_boundary bili_request_policy', False),
    ('image_workers images super_chat_avatar', 'functional_modules room_images video_danmaku pane_danmaku', True),
    ('danmaku pane_ video_danmaku live_danmaku global_danmaku super_chat',
     'pane_danmaku video_danmaku video_danmaku_controls danmaku_connection', True),
    ('plugin', 'plugin_contract plugin_controls plugin_worker', False),
    ('app_update online download_progress', 'hotfix_updates app_updates update_settings', False),
    ('sidebar follow folder card_', 'frequent_sort sort_manager sidebar_order sidebar_presentation sidebar_hit_test', True),
    ('layout free_layout room_preset wall_', 'layout_16 layout_growth_empty window_layout free_layout wall_border', True),
    ('picture_in_picture pip_ player playback stream_ fullscreen codec_control',
     'player_lifetime playback_recovery stream_playback playback_controls', True),
    ('startup single_instance', 'startup_windows single_instance startup_scroll_diagnostics', True),
    ('recording auto_recording', 'recording_service recording_shutdown recording_schedule', False),
    ('diagnostic on_demand_diagnostics', 'diagnostic_session startup_scroll_diagnostics', False),
)


def changed_paths(root, base):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root)

    commit = git('rev-parse', '--verify', '--end-of-options', base + '^{commit}').strip().decode()
    common = git('merge-base', commit, 'HEAD').strip().decode()
    # Include both sides of renames, staged/unstaged changes and new source files.
    diff = git('diff', '--no-renames', '--name-only', '-z', common, '--')
    new = git('ls-files', '--others', '--exclude-standard', '-z')
    return (diff + new).decode('utf-8', 'surrogateescape').split('\0')[:-1]


def select_checks(suites, paths):
    full = suites['regression']['scripts']
    offline = set(full) | set(suites['offline']['scripts'])
    selected = set()
    native = False
    for path in paths:
        if path.endswith('.md') or path.startswith('docs/assets/screenshots/'):
            continue
        if path.startswith('dev/selfcheck_') and path.endswith('.py'):
            check = Path(path).stem
            if check in offline:
                selected.add(check)
                native |= check in {'selfcheck_wall_border', 'selfcheck_sidebar_hit_test',
                                    'selfcheck_playback_badges', 'selfcheck_startup_windows',
                                    'selfcheck_player_lifetime'}
                continue
            if check in suites['native']['scripts']:
                native = True
                continue
        if path.startswith('ddm/') and path.endswith('.py'):
            module = path[4:-3]
            direct = 'selfcheck_' + module
            matched = direct in offline
            if matched:
                selected.add(direct)
            for prefixes, checks, windows in AREAS:
                if module.startswith(tuple(prefixes.split())):
                    matched = True
                    selected.update('selfcheck_' + name for name in checks.split())
                    native |= windows
            if matched:
                continue
        # Shared entrypoints, test infrastructure, dependencies or unclassified files.
        selected.update(full)
        native = True
    if not selected <= offline:
        raise ValueError(f'Not a registered offline check: {selected - offline}')
    return [name for name in dict.fromkeys(full + suites['offline']['scripts']) if name in selected], native
