"""The local drawing session, separate from reusable layout presets."""
from dataclasses import dataclass
import json

from .free_layout import DIRECTIONS, decode_panes, layout_aspect
from .free_layout_wall import write_design


DRAFT_CARD = 'drawing-draft'
_DRAFT_FILE = 'current-drawing.draft'


@dataclass
class DrawingDraft:
    name: str
    pages: dict
    fitted: set
    aspects: dict
    compact_pages: dict
    compact_aspects: dict
    placements: dict
    direction: str
    collapsed: bool

    @classmethod
    def load(cls, directory):
        try:
            data = json.loads((directory / _DRAFT_FILE).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('无法识别绘制草稿')
        try:
            pages = {d: decode_panes(data['pages'][d], draft=True) for d in DIRECTIONS}
            compact = {d: decode_panes(data['compact_pages'][d], draft=True)
                       for d in DIRECTIONS if d in data['compact_pages']}
            aspects = {d: aspect for d in DIRECTIONS if (aspect := layout_aspect(data['aspects'].get(d)))}
            compact_aspects = {d: layout_aspect(data['compact_aspects'].get(d)) or
                               (9 / 16 if d == '竖屏' else 16 / 9) for d in compact}
            placements = {
                d: {p.number: rid for p in pages[d] if p.kind == '画面'
                    and isinstance(rid := data['placements'][d].get(str(p.number)), str) and rid}
                for d in DIRECTIONS
            }
            direction = data['direction']
            if direction not in DIRECTIONS or not isinstance(data['name'], str):
                raise ValueError('无法识别绘制草稿')
            fitted = {d for d in DIRECTIONS if d in data['fitted'] and pages[d]}
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError('无法识别绘制草稿') from error
        return cls(data['name'], pages, fitted, aspects, compact, compact_aspects,
                   placements, direction, data.get('collapsed') is True)

    def save(self, directory):
        payload = {
            'version': 1, 'name': self.name, 'direction': self.direction,
            'collapsed': self.collapsed, 'fitted': sorted(self.fitted),
            'aspects': self.aspects, 'compact_aspects': self.compact_aspects,
            'placements': self.placements,
            'pages': {d: [pane.state() for pane in panes] for d, panes in self.pages.items()},
            'compact_pages': {d: [pane.state() for pane in panes]
                              for d, panes in self.compact_pages.items()},
        }
        write_design(directory / _DRAFT_FILE, json.dumps(payload, ensure_ascii=False))
