"""Recent live evidence for the follow drawer. Dates are local calendar ordinals."""
from datetime import date, datetime
import time


def live_status(room):
    if room.get('live_known', True) is not True or type(room.get('live')) is not bool:
        return 'unknown'
    return 'live' if room['live'] else 'offline'


class FollowActivity:
    def __init__(self, records=None):
        self.records = {}
        self.confirmed = {}
        self.missing = set()
        today = date.today().toordinal()
        for rid, record in (records.items() if isinstance(records, dict) else ()):
            if not isinstance(rid, str) or not isinstance(record, dict):
                continue
            since, through, seen = (record.get(k) for k in ('since', 'through', 'seen'))
            if (all(type(n) is int for n in (since, through, seen))
                    and 0 < since <= through <= today and 0 <= seen <= through):
                self.records[rid] = dict(since=since, through=through, seen=seen)

    def status(self, room):
        return 'unknown' if str(room['room_id']) in self.missing else live_status(room)

    def observe(self, rid, info, day):
        status = live_status(info)
        if status == 'unknown':
            return False
        changed = rid in self.missing
        self.missing.discard(rid)
        old = self.records.get(rid, {})
        since = old['since'] if day - 1 <= old.get('through', 0) <= day else day
        seen = day if status == 'live' else old.get('seen', 0)
        # Only a platform's explicit last broadcast can cover gaps in local observations.
        # The current session clock (live_start_ts) cannot establish an offline history.
        stamp = info.get('last_live_ts')
        if type(stamp) in (int, float) and 946684800 <= stamp <= time.time():
            seen = max(seen, datetime.fromtimestamp(stamp).date().toordinal())
            changed |= self.confirmed.get(rid) != day
            self.confirmed[rid] = day
        record = dict(since=since, through=day, seen=seen)
        if old == record:
            return changed
        self.records[rid] = record
        return True

    def recent(self, room, days, day=None):
        day = day or date.today().toordinal()
        rid = str(room['room_id'])
        status = self.status(room)
        record = self.records.get(rid, {})
        first = day - days + 1
        if status == 'live' or record.get('seen', 0) >= first:
            return 'recent'
        if status == 'offline' and record.get('through') == day:
            if self.confirmed.get(rid) == day or record['since'] <= first:
                return 'quiet'
        return 'unknown'

    def state(self, room_ids):
        return {rid: self.records[rid].copy() for rid in room_ids if rid in self.records}
