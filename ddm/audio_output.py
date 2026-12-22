"""独立 WASAPI 输出的设备重载、音量与立体声路由参数。"""
import sys

from .watchdog import WATCHDOG


class AudioDeviceReload:
    """Poll mpv futures on the existing device audit timer, never from mpv callbacks."""

    def __init__(self):
        self._target = None
        self._requested = {}
        self._pending = {}

    def check(self, host, device_id: bytes) -> None:
        if self._target is None and device_id == host._default_audio_output_id:
            return
        players = set(host.players.values())
        pending_before = len(self._pending)
        if device_id != self._target:
            self._target = device_id
            self._requested = {player: player.player for player in players}
            WATCHDOG.note(f"audio-change({len(players)})")

        # A newly created core already opens the current default device.
        for player, (core, future) in list(self._pending.items()):
            if player not in players or player.player is not core:
                del self._pending[player]
            elif future.done():
                del self._pending[player]
                if future.cancelled() or future.exception(timeout=0) is not None:
                    self._requested[player] = core
                    WATCHDOG.note("audio-retry")
                    print("[音频输出] 设备重载失败，将重试", file=sys.stderr, flush=True)

        for player, core in list(self._requested.items()):
            if player not in players or player.player is not core:
                del self._requested[player]
                continue
            if player in self._pending:
                continue
            try:
                future = player.refresh_audio_device()
            except Exception as exc:  # noqa: BLE001 - retry only this player
                WATCHDOG.note("audio-submit-failed")
                print(f"[音频输出] 刷新设备失败：{type(exc).__name__}", file=sys.stderr, flush=True)
                continue
            del self._requested[player]
            if future is not None:
                self._pending[player] = (core, future)

        if self._pending or self._requested:
            if len(self._pending) != pending_before:
                WATCHDOG.note(f"audio-pending({len(self._pending)})")
        else:
            host._default_audio_output_id = device_id
            self._target = None
            WATCHDOG.note("audio-complete")


def linear_volume(volume: int) -> float:
    return 100 * (max(0, min(100, int(volume))) / 100) ** (1 / 3)


def channel_filters(channel: int) -> list[str]:
    if int(channel) == 5:
        return ["lavfi=[aresample=matrix_encoding=dplii]"]
    pan = {
        2: "stereo|c0=c1|c1=c0",
        3: "stereo|c0=0.5*c0+0.5*c1|c1=0*c1",
        4: "stereo|c0=0*c0|c1=0.5*c0+0.5*c1",
    }.get(int(channel))
    return [f"lavfi=[pan={pan}]"] if pan else []


def audio_filters(channel: int, normalize: bool = False) -> list[str]:
    filters = ["@ddm_meter:lavfi=[ebur128=metadata=1]",
               "@ddm_gain:lavfi=[volume=0dB]",
               "lavfi=[alimiter=limit=0.891251:level=false:latency=true]"] if normalize else []
    return filters + channel_filters(channel)
