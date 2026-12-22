"""默认输出设备变更只刷新活动的独立 WASAPI 输出。"""
import os
import sys
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DDM_NO_SAVE", "1")
from ddm.app import MainWindow
from ddm.audio_output import AudioDeviceReload

device = [b"old"]
players = {1: Mock(), 2: Mock()}
window = cast(MainWindow, SimpleNamespace(_closing=False, players=players, _audio_devices=None))
from ddm.stream_playback import StreamPlayback
window._audio_reload = AudioDeviceReload()
window.stream_playback = StreamPlayback(window)
MainWindow._check_audio_output_device(window)
assert window._audio_devices is None
window._audio_devices = SimpleNamespace(defaultAudioOutput=lambda: SimpleNamespace(id=lambda: device[0]))
window._default_audio_output_id = b"old"
MainWindow._check_audio_output_device(window)
assert all(not player.refresh_audio_device.called for player in players.values())
for player in players.values():
    player.refresh_audio_device.return_value = None
device[0] = b"new"
MainWindow._check_audio_output_device(window)
assert all(player.refresh_audio_device.call_count == 1 for player in players.values())
assert window._default_audio_output_id == b"new"
MainWindow._check_audio_output_device(window)
assert all(player.refresh_audio_device.call_count == 1 for player in players.values())
device[0] = b"third"
players[1].refresh_audio_device.side_effect = [RuntimeError("busy"), None]
MainWindow._check_audio_output_device(window)
assert window._default_audio_output_id == b"new"
MainWindow._check_audio_output_device(window)
assert window._default_audio_output_id == b"third"
assert players[2].refresh_audio_device.call_count == 2

# A slow core must not block the next player or accumulate queued commands.
slow, failed, latest = Future(), Future(), Future()
slow.result = Mock(side_effect=AssertionError("blocking result"))
first, second = players.values()
first.refresh_audio_device.side_effect = [slow, latest]
second.refresh_audio_device.side_effect = [failed, None, None, None]
check = window.stream_playback.check_audio_output_device
device[0] = b"fourth"
check()
failed.set_exception(RuntimeError("device failed"))
check()
check()
assert second.refresh_audio_device.call_count == 4
assert window._default_audio_output_id == b"third"
for device[0] in (b"fifth", b"third"):
    check()
assert first.refresh_audio_device.call_count == 4
slow.set_result(None)
check()
slow.result.assert_not_called()
assert first.refresh_audio_device.call_count == 5
assert second.refresh_audio_device.call_count == 6
first.player = Mock()
check()
latest.set_exception(RuntimeError("obsolete core"))
check()
assert first.refresh_audio_device.call_count == 5
first.refresh_audio_device.side_effect = [Future()]
second.refresh_audio_device.side_effect = None
device[0] = b"sixth"
check()
del players[1]
check()
assert window._default_audio_output_id == b"sixth"
window._closing = True
device[0] = b"ignored"
check()
assert window._default_audio_output_id == b"sixth"
print("PASS: independent WASAPI reload, no repeated reload and retry on device error")
