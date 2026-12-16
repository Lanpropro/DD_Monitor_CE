"""Return only known state fields and numeric timing data to external agents."""
import math
import re


def metrics(row, names):
    return {k: row[k] for k in names.split()
            if type(row.get(k)) in (int, float, bool) and math.isfinite(row[k])}


def player(row):
    result = metrics(row, 'slot occupied visible paused stall_ticks frozen_ticks relay_bps relay_samples')
    state = row.get('state')
    result['state'] = state if state in ('idle', 'connecting', 'playing', 'frozen', 'buffering', 'error') else 'unknown'
    return result


def wall(row, builtin):
    return dict(metrics(row, 'playing picture_in_picture'),
                layout=row['layout'] if row['layout'] in builtin else 'custom',
                orientation=row['orientation'] if row['orientation'] in ('landscape', 'portrait') else 'unknown',
                last_layout_change=metrics(row.get('last_layout_change') or {}, 'sync_ms'),
                slots=[player(p) for p in row['slots']])


def floats(row):
    return [dict(metrics(w, 'active_slot x y width height pinned visible'),
                 slots=[v if type(v) is int else None for v in w['slots']]) for w in row['floats']]


def chat(row):
    # Compare process-local source identifiers locally. Never forward the identifiers.
    sources = {c['slot']: c.get('source') for c in row['cells']}
    panes = []
    for pane in row['panes']:
        target = sources.get(pane.get('target_slot'))
        panes.append(dict(metrics(pane, 'cell follow_main bound_slot target_slot'),
                          matches_target=bool(target and target == pane.get('linked_source'))))
    return dict(metrics(row, 'size follows_room'), panes=panes,
                cells=[metrics(c, 'cell slot row column height width') for c in row['cells']])


def playback(row):
    players = []
    for p in row['players']:
        item = player(p)
        item['slot'] += 1  # The capture protocol uses zero-based indices.
        failure = p.get('failure', '')
        if failure:
            item['failure'] = failure if re.fullmatch('HTTP_[0-9]{3}|LIVE_EOF|STALL|TIMEOUT', failure) else 'source-error'
        item['properties'] = metrics(p.get('properties', {}),
            'time-pos audio-pts paused-for-cache demuxer-cache-duration cache-speed video-bitrate '
            'frame-drop-count decoder-frame-drop-count eof-reached width height container-fps')
        players.append(item)
    return dict(metrics(row, 'elapsed_ms tick_gap_ms omitted_players'), players=players,
                resolving_slots=[s + 1 for s in row.get('resolving_slots', []) if type(s) is int])


TIMING = 'calls count sampled p50 p95 max max_ms total_ms over_50_ms'
PHASES = set(('card-pixmap drag-start drag-target drop drag-cleanup scroll-covers pip-return '
              'pip-return-attach pip-return-layout pip-return-show pip-return-overlays pip-return-activate '
              'picker-open picker-build picker-choice picker-grid picker-preview picker-attach picker-show picker-paint '
              'show hide float-move float-resize float-paint float-update group-move snap glass resize-commit '
              'attach-panel viewport-resize viewport-paint panel-resize header-layout source-header').split())
OVERLAY = set(('heartbeat sc.drag sc.sync sc.position sc.paint quick.occlusion notice.show notice.paint '
               'notice.entry notice.reposition notice.dismiss notice.hide notice.first_paint').split())


def capture(mode, reply):
    rows = reply['records']
    if mode == 'playback':
        return {'samples': [playback(r) for r in rows if r['stage'] == 'playback-sample']}
    stage = {'sidebar': 'sidebar-performance', 'danmaku-float': 'danmaku-float-summary',
             'overlay-motion': 'overlay-motion'}[mode]
    row = next((r for r in rows if r['stage'] == stage), None)
    if row is None:
        raise ValueError('采集未完成，未收到汇总数据。')
    if mode == 'overlay-motion':
        return {'timings_ms': {k: metrics(v, TIMING) for k, v in row['timings_ms'].items()
                               if k.removesuffix('.gap') in OVERLAY}}
    result = {'phases': {k: metrics(v, TIMING) for k, v in row['phases'].items() if k in PHASES}}
    if mode == 'sidebar':
        result.update(metrics(row, 'viewport_wheels'))
        result['drag_outcomes'] = metrics(row['drag_outcomes'], 'accepted rejected cancelled')
        result['heartbeat'] = {k: metrics(v, 'intervals max_ms over_50_ms over_250_ms')
                               for k, v in row['heartbeat'].items()
                               if set(k.split('+')) <= {'idle', 'drag', 'scroll', 'pip-return', 'picker'}}
        result['scroll'] = {k: metrics(v, 'bursts changes active_ms max_change_gap_ms')
                            for k, v in row['scroll'].items() if k in ('vertical', 'horizontal', 'x', 'y')}
    else:
        result.update(metrics(row, 'windows_seen max_blocks idle_gap_ms'))
        result['heartbeat_ms'] = metrics(row['heartbeat_ms'], TIMING)
        result['motion'] = {k: dict(metrics(v, 'changes idle_breaks'), interval_ms=metrics(v['interval_ms'], TIMING))
                            for k, v in row['motion'].items() if k in ('move', 'horizontal', 'vertical', 'both')}
    return result


NOTICE_STAGES = {'button:clicked', 'button:MouseButtonPress', 'button:MouseButtonRelease', 'sample'} | {
    f'{owner}.{method}:{edge}'
    for owner, methods in (
        ('UpdateNotice', 'dismiss _motion_frame _motion_finished showEvent hideEvent'),
        ('ResultNotice', 'show_message set_room_artwork set_room_avatar _motion_frame reposition paintEvent'),
        ('NoticeRow', 'remove _frame finish_removal'))
    for method in methods.split() for edge in ('before', 'after')
}


def interactions(mode, rows):
    if mode == 'folders':
        state = next(r['state'] for r in rows if r['stage'] == 'folder-snapshot')
        fields = 'mismatches running in_transition collapsed card_mode visible collapse_animating'
        return dict(metrics(state, fields), policy=metrics(state['compact_policy'], 'threshold room_count automatic'),
                    drag=metrics(state['drag'], 'active ghost restore_count temporary_fold_count'),
                    folders=[metrics(f, 'index collapsed temporary') for f in state['folders']])
    if mode == 'notices':
        fields = 'at_ms method_ms event_loop_gap_ms visible native_visible animation_ms duration_ms leaving stack_size'
        return dict(events=[dict(stage=r['stage'], **metrics(r, fields))
                            for r in rows if r['stage'] in NOTICE_STAGES], possibly_truncated=len(rows) >= 100)
    if mode == 'drag':
        stages = ('drag-before', 'drag-return', 'internal-drag-ended', 'drag-event', 'free-move-summary')
        events = []
        for row in rows:
            if row['stage'] not in stages:
                continue
            item = dict(stage=row['stage'], **metrics(row, 'at_ms frames applied_frames release_ms'))
            if row.get('event') in ('DragEnter', 'DragMove', 'DragLeave', 'Drop'):
                item['event'] = row['event']
            if row.get('action') in ('DropAction.MoveAction', 'DropAction.CopyAction', 'DropAction.IgnoreAction'):
                item['action'] = row['action']
            for key in ('frame_gap_ms', 'geometry_ms', 'input_wait_ms', 'constraint_ms'):
                if row.get(key):
                    item[key] = metrics(row[key], 'median p95 max')
            events.append(item)
        return dict(events=events)
    mismatch = next((r for r in rows if r['stage'] == 'dock-hover-mismatch'), {})
    reason = mismatch.get('reason')
    pointers = [r for r in rows if r['stage'] == 'dock-hover-pointer']
    return dict(pointer_changes=len(pointers), observed_in_rail=any(r.get('inRail') for r in pointers),
                mismatch=reason if reason in ('lost-while-inside', 'missing-on-entry') else None,
                state=metrics(mismatch, 'effectiveHover enabled selected windowActive popup modal pressed'))
