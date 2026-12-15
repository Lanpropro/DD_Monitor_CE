"""Order actual wall playback and hand off only on observed Bilibili progress."""


def priority_ids(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(rid for rid in value if isinstance(rid, str) and rid.isdigit()))


class ViewingQueue:
    def __init__(self):
        self.arrivals = {}
        self.active = None
        self.baseline = None
        self.served = set()
        self.waiting = []
        self.retry_after = {}

    def ordered(self, host, rooms):
        # Retain join time through swaps, pauses and reconnects.
        present = dict.fromkeys(str(tile.room.get('room_id') or '') for tile in host.wall.tiles)
        present.update(dict.fromkeys(rooms))
        self.arrivals = {rid: None for rid in self.arrivals if rid in present}
        self.arrivals.update(present)
        self.served.intersection_update(present)
        settings = host.settings
        priority = priority_ids(settings.get('bili_viewing_priority'))
        ranks = {rid: index for index, rid in enumerate(priority)}
        scores = {}
        if settings.get('bili_viewing_order') == 'frequent':
            scores = host.sidebar.watch_history.scores()
        return sorted((rid for rid in self.arrivals if rid in rooms),
                      key=lambda rid: (ranks.get(rid, len(ranks)), -scores.get(rid, 0)))

    def select(self, order, rooms, tasks, strategy, now):
        # A missing key is pending. A known negative result is safe to skip.
        self.retry_after = {rid: until for rid, until in self.retry_after.items() if now < until}
        candidates = {}
        for rid in order:
            if rid in self.retry_after or not (rooms[rid] or rid == self.active):
                continue
            if rid not in tasks:
                candidates[rid] = None
                continue
            progress = tasks[rid]
            task = progress.watch if progress and progress.is_lighted else None
            if (task and not task.complete and task.current is not None
                    and task.limit is not None and 0 <= task.current < task.limit):
                candidates[rid] = task.current

        current = candidates.get(self.active)
        if strategy != 'round':
            self.served.clear()
        elif current is not None and current > self.baseline:
            self.served.add(self.active)
            self.active = None
        if not candidates.keys() - self.served:
            self.served.clear()
        self.waiting = sorted(candidates, key=self.served.__contains__)
        if self.active not in candidates or current is None:
            self.active = None
            if self.waiting:
                first = self.waiting[0]
                if candidates[first] is not None and rooms[first]:
                    self.active = first
                    self.baseline = candidates[first]
        if self.active:
            self.waiting.remove(self.active)
        return self.active

    def position(self, rid):
        if rid in self.waiting:
            return self.waiting.index(rid) + 1 + int(self.active is not None)
        return None
