"""每个画面独立的 libmpv 播放、音频与故障恢复。"""
import os
import math
import re
import sys
import time
from urllib.parse import urlsplit
import uuid
from pathlib import Path
from typing import ClassVar

import PySide6
from PySide6.QtCore import QCoreApplication, QObject, Qt, QThreadPool, QTimer, Signal
from shiboken6 import isValid

from . import startup_timing
from .audio_output import audio_filters, linear_volume
from .audio_normalization import LiveVolumeNormalizer, normalize_curve
from .auto_quality import AutoQuality, OVERSEAS_PLATFORMS
from .bili import APP_UA, BILI_PROFILES, UA, is_hls_profile
from .config import DEFAULT_VOLUME, DECODE_HWDEC as HWDEC
from .config import DECODE_MODES as DECODE_MODES  # noqa: PLC0414
from .playback_properties import PlaybackProperties, poll_reader
from .live_buffering import BUFFERED_PROFILES, RefillWatch, cache_options

_runtime = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
if sys.platform == "win32" and not getattr(sys, "frozen", False):
    # Match the packaged runtime: Qt Multimedia loads its FFmpeg dependencies
    # from the binding directory, including for in-memory AAC replay.
    _qt_dll_directory = os.add_dll_directory(str(Path(PySide6.__file__).resolve().parent))
_dll_directory = None
if sys.platform == "win32" and (_runtime / "libmpv-2.dll").is_file():
    os.environ["PATH"] = str(_runtime) + os.pathsep + os.environ.get("PATH", "")
    _dll_directory = os.add_dll_directory(str(_runtime))


def warm_backend():
    """Only load the Python binding and DLL. The player and HWND stay on the UI thread."""
    if 'mpv' in sys.modules:
        return
    from threading import Thread

    def load():
        try:
            with startup_timing.step('mpv_warm'):
                import mpv  # noqa: F401
        except Exception:
            # A normal bind retries the import and reports backend errors as before.
            return

    Thread(target=load, name='mpv-warmup', daemon=True).start()


def __getattr__(name):
    # Existing diagnostic clients explicitly import the backend from this module.
    if name == 'mpv':
        import mpv
        return mpv
    raise AttributeError(name)


HW_DECODE_OFF_OPTION = "hwdec=no"
EMBEDDED_OPTIONS = {"config": False, "load_scripts": False, "osc": False, "ytdl": False,
    "load_stats_overlay": False, "load_console": False, "load_osd_console": False,
    "load_auto_profiles": False, "load_select": False, "load_positioning": False,
    "load_commands": False, "load_context_menu": False}

# 静音预览缩短流信息探测，缓存策略仍沿用普通播放器。
PREVIEW_STARTUP_OPTIONS = {"demuxer_lavf_analyzeduration": 0.1}


def decode_media_options(mode: str) -> tuple[str, ...]:
    return () if mode not in HWDEC or mode == "auto" else (f"hwdec={HWDEC[mode]}",)


class _OutputRelease(QObject):
    finished = Signal()
    resume = None


class TilePlayer(QObject):
    stateChanged = Signal(str)
    pictureActivity = Signal()
    videoResolutionChanged = Signal(str)
    videoFitChanged = Signal()
    autoQualityRequested = Signal(int)
    decoderFallback = Signal(str)

    PICTURE_POLL_MS = 1000
    FROZEN_TICKS = 2
    DOUYIN_STARTUP_BUFFER_TICKS = 10
    PROFILE_HEADERS: ClassVar = {
        "app": {"User-Agent": APP_UA},
        "web": {"User-Agent": UA, "Referer": "https://live.bilibili.com/"},
    }
    _version = "?"

    @classmethod
    def backend_version(cls) -> str:
        if cls._version == "?":
            import mpv
            core = mpv.MPV(vo="null", ao="null", **EMBEDDED_OPTIONS)
            try:
                cls._version = str(core.mpv_version)
            finally:
                core.terminate()
        return cls._version

    def __init__(self, video_widget, parent=None, silent: bool = False, *, live_rewind=False):
        super().__init__(parent)
        self.video_widget = video_widget
        self.silent = bool(silent)
        self._live_rewind = bool(live_rewind) and not self.silent
        self.muted = self.silent
        self._replay_muted = False
        self._replay_capture = False
        self.volume = 0 if self.silent else DEFAULT_VOLUME
        self._switch_gain = 1.0
        self._switch_fade = self._switch_peer = None
        self.audio_channel = 0
        self.volume_normalization = False
        self.normalization_curve = normalize_curve()
        self._normalizer = LiveVolumeNormalizer(self)
        self.paused = False
        self.state = "idle"
        self.url = ""
        self.stream_url = ""
        self.stream_profile = "web"
        self.stream_codec = ""
        self.stream_headers: dict = {}
        self.actual_quality = 0
        self.auto_quality = None
        self._auto_options = []
        self.freeze_watch = True
        self._released = False
        self._audio_ready = True
        self._bound = False
        self._bound_hwnd = 0
        self._media = None
        self.caption_playback = None
        self._hls_proxy = None
        self.diagnostic_room = ""
        self.play_session = ""
        self.source_failure = ""
        self.state_generation = 0
        self.player = None
        self._poll_properties = None
        self.report_video_resolution = False
        self._track_video_fit = False
        self.video_fits_16_9 = False
        self._reported_video_resolution = ''
        self.decode_mode = "none" if self.silent else "auto"
        self._decode_key = None
        self._decode_tried: set[str] = set()
        self._play_request = None
        self._decoder_error = False
        self._source_read_error = False
        self._refill_watch = RefillWatch()
        self._decode_snapshot = None
        self._decode_stall_ticks = 0
        self._last_picture = None
        self._last_time = None
        self._frozen_ticks = 0
        self._stall_ticks = 0
        self._startup_buffering = True
        self._picture_limit = self.FROZEN_TICKS
        self._buffer_limit = 6
        self._live_catchup = False
        self._live_catchup_enabled = True
        self._catchup_speed = 1.0
        self._catchup_watch = QTimer(self)
        self._catchup_watch.setInterval(300)
        self._catchup_watch.timeout.connect(self._check_live_catchup)
        self._watch = QTimer(self)
        self._watch.setInterval(1500)
        self._watch.timeout.connect(self._check)
        self._watch.timeout.connect(self._check_auto_quality)
        self._picture_watch = QTimer(self)
        self._picture_watch.setInterval(self.PICTURE_POLL_MS)
        self._picture_watch.timeout.connect(self._check_picture_tick)

    def _prop(self, name, default=None):
        if self.player is None or self._released:
            return default
        try:
            value = getattr(self.player, name.replace("-", "_"))
            return default if value is None else value
        except (AttributeError, RuntimeError, ValueError):
            return default

    def _set(self, name, value):
        if self.player is not None and not self._released:
            setattr(self.player, name.replace("-", "_"), value)

    def request_video_frame(self):
        if self.player is None or self._released:
            return None
        session = self.play_session

        def received(error, frame):
            if not error and not self._released and self.play_session == session:
                return frame
            return None

        try:
            return self.player.command_async('screenshot-raw', 'video', callback=received)
        except (OSError, RuntimeError, ValueError):
            return None

    def _log(self, level, prefix, message):
        if (self.stream_profile in ("douyu", "m3u_cctv_clear") and level in ("error", "fatal")
                and prefix == "curl" and "transfer failed" in message):
            self._source_read_error = True
        if level in ("error", "fatal") and self.stream_profile in ("huya", "douyu", "m3u_cctv_clear"):
            status = re.search(r"HTTP(?:/\d(?:\.\d)?| error)?\s+([45]\d\d)", message, re.I)
            if status and not self.source_failure:
                self.source_failure = "HTTP_" + status[1]
        if level in ("error", "fatal") and prefix.startswith(("vd", "ffmpeg/video")):
            # FFmpeg reports damaged input pictures at error level, even on CPU.
            # Let mpv skip those pictures and negotiate its own hardware backends.
            lower = message.lower()
            if any(marker in lower for marker in (
                    "decoder failed", "hardware decoding failed", "failed to initialize decoder",
                    "failed to initialize a decoder", "dxgi_error_device_removed", "dxgi_error_device_hung")):
                self._decoder_error = True

    def _transport_diagnostic(self, session, room, **event):
        if session == self.play_session and not event["local"] and not self.source_failure:
            self.source_failure = "HTTP_" + str(event["status"]) if event["status"] else event["error"]
        print(f"[平台诊断] 阶段=hls_request 房间={room} 会话={session} "
              + " ".join(f"{key}={value}" for key, value in event.items()), file=sys.stderr, flush=True)

    def bind(self) -> None:
        if self._released:
            return
        if self.silent:
            # Preview needs one native video surface, not native windows for every
            # ancestor and sibling card. Limit Qt's promotion to this call.
            self.video_widget.setAttribute(Qt.WA_DontCreateNativeAncestors)
            flag = Qt.AA_DontCreateNativeWidgetSiblings
            previous = QCoreApplication.testAttribute(flag)
            QCoreApplication.setAttribute(flag, True)
            try:
                hwnd = int(self.video_widget.winId())
            finally:
                QCoreApplication.setAttribute(flag, previous)
        else:
            hwnd = int(self.video_widget.winId())
        if self.player is not None and hwnd != self._bound_hwnd:
            self._destroy_core()
        if self.player is None:
            with startup_timing.step('mpv_import'):
                import mpv
            with startup_timing.step('mpv_create'):
                self.player = mpv.MPV(
                    wid=str(hwnd), vo="gpu", gpu_api="d3d11", gpu_context="d3d11",
                    # Open GPU output on mpv's playback thread once media is ready.
                    force_window=False,
                    hwdec=HWDEC[self.decode_mode], vd_lavc_threads=2,
                    ao="null" if self.silent else "wasapi", audio="no" if self.silent else "auto",
                    audio_channels="stereo", volume=linear_volume(self.volume), mute=self.muted or self._replay_muted,
                    **EMBEDDED_OPTIONS,
                    **(PREVIEW_STARTUP_OPTIONS if self.silent else {}),
                    input_default_bindings=False, input_vo_keyboard=False, input_cursor=False,
                    input_builtin_dragging=False, idle=True, keep_open=True,
                    # Close WASAPI on mpv's core thread, not during GUI-thread termination.
                    gapless_audio=False,
                    cache=True, demuxer_max_bytes="16MiB",
                    demuxer_max_back_bytes="32MiB" if self._live_rewind else 0,
                    **({"force_seekable": True, "demuxer_seekable_cache": True} if self._live_rewind else {}),
                    network_timeout=8, log_handler=self._log, loglevel="error",
                )
            if TilePlayer._version == "?":
                version = self._prop("mpv-version")
                if isinstance(version, str):
                    TilePlayer._version = version
                    print(f"[播放器] libmpv {version}", file=sys.stderr, flush=True)
        self._bound_hwnd = hwnd
        self._bound = True

    def invalidate_binding(self) -> None:
        self._bound = False

    def play(self, url: str, profile: str = "web", headers: dict | None = None,
             options=None) -> None:
        if self._released:
            return
        options = tuple(str(option) for option in options or ())
        hwdec = next((item.split("=", 1)[1] for item in options if item.startswith("hwdec=")),
                      "auto")
        requested = next((mode for mode, value in HWDEC.items() if value == hwdec), "auto")
        key = (self.stream_codec or profile, requested, self.diagnostic_room)
        if key != self._decode_key:
            self._decode_key = key
            self.decode_mode = "none" if self.silent else requested
            self._decode_tried = {self.decode_mode}
        first_play = self._play_request is None
        self._play_request = (url, profile, dict(headers or {}), options)
        if first_play or profile == "m3u_cctv_clear":
            self._startup_buffering = True
        self._play_media(url, profile, headers, options)

    def _play_media(self, url, profile, headers, options, *, caption_playback=None) -> None:
        self._stop_media(url)
        self.caption_playback = caption_playback
        with startup_timing.step('mpv_bind'):
            self.bind()
        self.url = url
        self.stream_profile = self._play_request[1] if caption_playback is not None else profile
        session_id = self.play_session = uuid.uuid4().hex[:8]
        self._reported_video_resolution = ''
        self._set_video_fit(False)
        self.source_failure = ""
        start = next((option for option in options if option.startswith("start=")), None)
        # A positioned load stays paused until replay has synchronized to the first frame.
        self.paused = start is not None
        self._decoder_error = False
        self._source_read_error = False
        self._refill_watch.reset()
        self._decode_snapshot = None
        self._decode_stall_ticks = 0
        overseas = profile in OVERSEAS_PLATFORMS
        qie_hls = profile == "qie" and urlsplit(url).path.lower().endswith(".m3u8")
        clear_hls = profile == "m3u_cctv_clear" and not self.silent
        hls = is_hls_profile(profile) or profile in ("huya", "douyu", "douyin") or overseas or qie_hls or clear_hls
        self._picture_limit = 20 if overseas else 8 if hls and profile != "douyu" else self.FROZEN_TICKS
        self._buffer_limit = 20 if overseas else 6
        default_profile = "app" if profile.startswith("app") else "web"
        request_headers = dict(headers) if headers else dict(self.PROFILE_HEADERS[default_profile])
        if not any(name.lower() == "user-agent" for name in request_headers):
            request_headers["User-Agent"] = UA
        playback_url = url
        from .media_sources import take
        retained = take(url)
        if retained is not None:
            self._hls_proxy = retained
        elif clear_hls and urlsplit(url).scheme in ("http", "https"):
            from .hls_proxy import HlsProxy
            self._hls_proxy = HlsProxy(url, request_headers, clear_playlist_history=True)
            playback_url = self._hls_proxy.url
        elif overseas or profile == "huya" or qie_hls:
            from .global_danmaku import request_proxy
            from .hls_proxy import HlsProxy, FLV_HANDOFF_HEADER, take_flv_response
            session, room = self.play_session, self.diagnostic_room
            proxy = request_proxy(url)
            initial = take_flv_response(request_headers.pop(FLV_HANDOFF_HEADER, ""))
            self._hls_proxy = HlsProxy(url, request_headers, proxy, initial_response=initial,
                forward_range=not (profile == "huya" and urlsplit(url).path.lower().endswith(".flv")),
                **({"diagnostic": lambda **event: self._transport_diagnostic(session, room, **event)}
                   if profile == "huya" else {}))
            playback_url = self._hls_proxy.url
        if profile == "huya":
            host = urlsplit(url).hostname or ""
            host = host if re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) else "other"
            print(f"[平台诊断] 阶段=playback_session 房间={self.diagnostic_room} 会话={self.play_session} "
                  f"路径=hls_relay CDN={host} 画质={self.actual_quality} "
                  f"UA={bool(request_headers.get('User-Agent'))} Referer={bool(request_headers.get('Referer'))} "
                  f"显式代理={bool(proxy)}",
                  file=sys.stderr, flush=True)
        self._set("http-header-fields", [f"{name}: {value}" for name, value in request_headers.items()
                                         if value and "\n" not in str(value) and "\r" not in str(value)])
        self._set("hwdec", HWDEC[self.decode_mode])
        for name, value in cache_options(profile, silent=self.silent, live_rewind=self._live_rewind).items():
            self._set(name, value)
        self._set("pause", self.paused)
        self._set("aid", "no" if self.silent or "audio=no" in options else "auto")
        self._ensure_audio_settings()
        self._media = playback_url
        self._start_pending_media(start)
        self._last_picture = self._last_time = None
        self._stall_ticks = self._frozen_ticks = 0
        self._set_state("connecting")
        if self.play_session != session_id or self._media is None:
            return  # A synchronous listener may have stopped or replaced this load.
        self._watch.start()
        self._picture_watch.start()
        self._live_catchup = (not self.silent and profile in BILI_PROFILES
                              and url.startswith(("http://", "https://")))
        if self._live_catchup and (self._live_catchup_enabled or self._catchup_speed != 1.0):
            self._catchup_watch.start()
        refresh_clip = getattr(self.video_widget, "refresh_clip", None)
        if callable(refresh_clip):
            refresh_clip()

    def _start_pending_media(self, start=None):
        if self.player is not None and self._media is not None and not self._released:
            file_options = () if start is None else (-1, f"{start},hr-seek=yes")
            with startup_timing.step('loadfile'):
                self.player.command("loadfile", self._media, "replace", *file_options)
            self._set("pause", self.paused)
            self._poll_properties = PlaybackProperties.observe(self.player)

    def _stop_observing(self):
        if self._poll_properties is not None:
            self._poll_properties.close()

    def can_capture_replay(self, url, codec):
        return (not self._released and self.player is not None and self._play_request is not None
                and self._play_request[0] == url and self.caption_playback is None
                and codec in ('', 'avc', 'hevc', 'h264', 'h265')
                and urlsplit(url).scheme in ('http', 'https'))

    def set_replay_capture(self, destination):
        if self.player is not None and not self._released and (destination or self._replay_capture):
            self.player.command_async('set', 'stream-record', destination)
            self._replay_capture = bool(destination)

    def _stop_media(self, next_url=None):
        self._stop_observing()
        self._cancel_switch_fade()
        self._switch_gain = 1.0
        self.set_replay_capture('')
        lease, self.caption_playback = self.caption_playback, None
        if lease is not None:
            lease.detach(next_url)
        self._catchup_watch.stop()
        self._set_catchup_speed(1.0)
        self._live_catchup = False
        self._normalizer.timer.stop()
        if self.player is not None:
            self.player.command("stop")
        if self._hls_proxy is not None:
            self._hls_proxy.stop()
            self._hls_proxy = None
        self._media = None

    def request_stop(self) -> None:
        """Let a retiring wall of decoders start stopping before release waits on each core."""
        if self.player is not None and not self._released:
            self.player.command_async("stop")

    def stop(self, *, keep_core: bool = False) -> None:
        if self._released:
            return
        self._watch.stop()
        self._picture_watch.stop()
        self._stop_media()
        self.auto_quality = None
        self._auto_options = []
        self._last_picture = None
        self._frozen_ticks = 0
        self._play_request = self._decode_key = None
        self._decode_tried.clear()
        if self.silent and not keep_core:
            self._destroy_core()
        self._set_state("idle")

    def _destroy_core(self):
        self._stop_observing()
        self._normalizer.timer.stop()
        if self.player is not None:
            # terminate() destroys the native output; avoid reconfiguring it first.
            self.player.command("stop")
            self.player.terminate()
            self.player = None
            self._catchup_speed = 1.0
        self._bound = False
        self._bound_hwnd = 0

    def release_for_replacement(self, finished) -> _OutputRelease | None:
        """Detach on the GUI thread. Only the retired libmpv handle goes to the worker."""
        self.set_replay_capture('')
        core, self.player = self.player, None
        self.release()
        if core is None:
            return None
        signals = _OutputRelease()
        signals.finished.connect(finished, Qt.QueuedConnection)

        def retire():
            try:
                core.terminate()
            finally:
                # An immediate tray exit can destroy the signal source during termination.
                if isValid(signals):
                    signals.finished.emit()

        QThreadPool.globalInstance().start(retire)
        return signals

    def release(self) -> None:
        if self._released:
            return
        self.stop()
        self._released = True
        self._destroy_core()
        self.deleteLater()

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted) or self.silent
        self._set("mute", self.muted or self._replay_muted)
        if self._switch_peer is not None:
            self._switch_peer.set_muted(self.muted or self._replay_muted)

    def set_replay_muted(self, muted: bool) -> None:
        self._replay_muted = bool(muted)
        self.set_muted(self.muted)

    def set_volume(self, volume: int) -> None:
        self.volume = max(0, min(100, int(volume)))
        self._set("volume", linear_volume(self.volume) * self._switch_gain)

    def _cancel_switch_fade(self):
        self._switch_peer = None
        timer, self._switch_fade = self._switch_fade, None
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def set_switch_gain(self, gain):
        self._cancel_switch_fade()
        self._switch_gain = gain
        self._set("volume", linear_volume(self.volume) * gain)

    def fade_switch_audio(self, target, finished=None, *, incoming=None):
        # Keep the user's volume independent of the short transition envelope.
        self._cancel_switch_fade()
        start = self._switch_gain
        if incoming is not None:
            self._switch_peer = incoming
            incoming.set_switch_gain(0.)
            incoming.set_volume(self.volume)
            incoming.set_muted(self.muted or self._replay_muted)
        timer = self._switch_fade = QTimer(self)
        timer.setTimerType(Qt.PreciseTimer)
        step = 0

        def tick():
            nonlocal step
            if timer is not self._switch_fade:
                return
            step += 1
            fraction = step / 8
            if incoming is None:
                self._switch_gain = start + (target - start) * fraction
            else:
                # mpv cubes volume. Use complementary amplitudes on a single clock.
                self._switch_gain = start * (1 - fraction) ** (1 / 3)
                if incoming.volume != self.volume:
                    incoming.set_volume(self.volume)
                incoming.set_switch_gain(fraction ** (1 / 3))
            self._set("volume", linear_volume(self.volume) * self._switch_gain)
            if step == 8:
                self._cancel_switch_fade()
                if finished is not None:
                    finished()

        timer.timeout.connect(tick)
        timer.start(6)  # Eight short steps, approximately 48 ms total.

    def set_audio_channel(self, channel: int) -> None:
        self.audio_channel = int(channel)
        self._apply_audio_filters()

    def set_volume_normalization(self, enabled: bool, curve=None) -> None:
        enabled = bool(enabled) and not self.silent
        curve = normalize_curve(curve)
        if self.volume_normalization != enabled or self.normalization_curve != curve:
            self.volume_normalization = enabled
            self.normalization_curve = curve
            self._apply_audio_filters()

    def _apply_audio_filters(self) -> None:
        self._set("af", ",".join(audio_filters(self.audio_channel, self.volume_normalization)))
        self._normalizer.reset()

    def reapply_audio_channel(self) -> None:
        self.set_audio_channel(self.audio_channel)

    def _ensure_audio_settings(self) -> None:
        self.set_muted(self.muted)
        self.set_volume(self.volume)
        self.reapply_audio_channel()

    def sync_audio(self, volume: int, muted: bool, channel: int) -> None:
        if self._released or self.silent:
            return
        read = poll_reader(self)
        expected = linear_volume(volume) * self._switch_gain
        if self.volume != volume or abs(read("volume", expected) - expected) > 0.1:
            self.set_volume(volume)
        output_muted = muted or self._replay_muted
        if self.muted != muted or read("mute", output_muted) != output_muted:
            self.set_muted(muted)
        if self.audio_channel != channel:
            self.set_audio_channel(channel)

    def refresh_audio_device(self):
        if self.player is not None and not self.silent and not self._released:
            # The synchronous API runs WASAPI uninit on its caller and can tear
            # down Qt's COM STA. Never wait on the GUI thread for a driver.
            return self.player.command_async("ao-reload")

    def set_paused(self, paused: bool) -> None:
        if paused and not self.paused and self.stream_profile in BILI_PROFILES:
            self.state_generation += 1  # Invalidate the pending stable-playback callback.
        self.paused = bool(paused)
        self._set("pause", self.paused)
        if self.auto_quality is not None:
            self.auto_quality.stable_since = self.auto_quality.stalled_since = None
        self._last_picture = self._last_time = None
        self._stall_ticks = self._frozen_ticks = 0
        if self.paused:
            self._picture_watch.stop()
            self._set_catchup_speed(1.0)
        elif self._media is not None:
            self._watch.start()
            self._picture_watch.start()

    def set_live_catchup_enabled(self, enabled: bool) -> None:
        self._live_catchup_enabled = bool(enabled)
        if not self._live_catchup:
            return
        if self._live_catchup_enabled:
            self._catchup_watch.start()
        else:
            self._check_live_catchup()

    def set_sync_slowdown(self, enabled: bool) -> bool:
        """Apply 0.98x or normal speed on a live-rewind player independent of Bilibili catch-up."""
        if (not self._live_rewind or self._live_catchup or self._released
                or self.player is None or self._media is None):
            return False
        can_slow = not self.paused and self.state == "playing"
        speed = .98 if enabled and can_slow else 1.0
        self._set_catchup_speed(speed)
        return (not enabled or can_slow) and self._catchup_speed == speed

    def _set_catchup_speed(self, speed: float) -> None:
        if speed == self._catchup_speed:
            return
        try:
            self._set("speed", speed)
        except (AttributeError, RuntimeError, ValueError):
            return
        self._catchup_speed = speed

    def _check_live_catchup(self) -> None:
        if self._released or not self._live_catchup:
            return
        if not self._live_catchup_enabled:
            self._set_catchup_speed(1.0)
            if self._catchup_speed == 1.0:
                self._catchup_watch.stop()
            return
        read = poll_reader(self)
        speed = 1.0
        if (self._media is not None and not self.paused and self.state == "playing"
                and read("vo-configured", False)
                and not any(read(flag, False) for flag in
                            ("paused-for-cache", "seeking", "eof-reached", "idle-active"))):
            cache = read("demuxer-cache-state", {})
            end = cache.get("cache-end") if isinstance(cache, dict) else None
            position = read("time-pos")
            if all(isinstance(value, (int, float)) and not isinstance(value, bool)
                   and math.isfinite(value) for value in (end, position)):
                buffered = end - position
                for threshold, rate in ((3.5, 1.3), (2.5, 1.2), (1.5, 1.1)):
                    if buffered > threshold:
                        speed = rate
                        break
        self._set_catchup_speed(speed)

    def playback_timing(self):
        """Return the current media position and, when available, its seekable duration."""
        return self._prop('time-pos'), self._prop('duration') if self._prop('seekable', False) else None

    def seek_to(self, seconds):
        if self.player is None or not self._prop('seekable', False):
            return False
        self.player.command('seek', seconds, 'absolute+exact')
        return True

    def cached_seek_ranges(self):
        """Return the currently seekable intervals, including any gaps between them."""
        if self.player is None or self._media is None:
            return ()
        cache = self._prop('demuxer-cache-state', {}) or {}
        intervals = []
        for interval in cache.get('seekable-ranges', ()):
            start, end = interval.get('start'), interval.get('end')
            if all(isinstance(value, (float, int)) and math.isfinite(value)
                   for value in (start, end)) and start < end:
                intervals.append((start, end))
        return tuple(sorted(intervals))

    def seek_cached(self, seconds):
        """Seek only to media currently retained by libmpv."""
        return any(start <= seconds <= end for start, end in self.cached_seek_ranges()) and self.seek_to(seconds)

    @property
    def actual_decoder(self) -> str:
        return str(self._prop("hwdec-current", "等待首帧"))

    def stream_info(self):
        """Sample only this stream; unavailable mpv properties remain unknown."""
        if self._released or self.player is None or self._media is None:
            return {'state': 'idle'}
        info = {'state': 'paused' if self.paused else self.state}
        parsed = urlsplit(self.url)
        info['host'] = parsed.hostname or ('本地文件' if parsed.scheme in ('', 'file') or len(parsed.scheme) == 1 else '')
        if self.state in ('connecting', 'error'):
            return info
        info.update({key: self._prop(prop) for key, prop in (
            ('format', 'file-format'), ('video', 'video-params'), ('fps', 'container-fps'),
            ('video_codec', 'video-format'), ('decoder', 'hwdec-current'),
            ('audio', 'audio-params'), ('audio_codec', 'audio-codec-name'),
            ('audio_bitrate', 'audio-bitrate'), ('video_bitrate', 'video-bitrate'),
            ('buffer_seconds', 'demuxer-cache-duration'), ('decode_fps', 'estimated-vf-fps'),
            ('decoder_drops', 'decoder-frame-drop-count'), ('display_drops', 'frame-drop-count'))})
        version = self._prop('mpv-version')
        info['core'] = f'libmpv · {version}' if version else 'libmpv'
        metadata = self._prop('metadata', {}) or {}
        info['encoder'] = next((value for key, value in metadata.items() if key.lower() == 'encoder'), None)
        cache = self._prop('demuxer-cache-state', {}) or {}
        info['buffer_bytes'] = cache.get('fw-bytes')
        if self._hls_proxy is not None and self.stream_profile != "m3u_cctv_clear":
            speed, samples = self._hls_proxy.network_speed()
            info['download_bps'] = speed if samples else None
            info['download_estimated'] = True
        elif self._prop('demuxer-via-network', False):
            speed = self._prop('cache-speed')
            info['download_bps'] = speed * 8 if speed is not None else None
        return info

    @property
    def actual_codec(self) -> str:
        codec = self._prop("video-format", "")
        return {"h264": "avc", "hevc": "hevc", "av1": "av1"}.get(codec, self.stream_codec)

    def configure_auto_quality(self, room_id, options):
        self._auto_options = list(options or [])
        if self.silent or not self._auto_options:
            self.auto_quality = None
        elif self.auto_quality is None or self.auto_quality.room_id != room_id:
            self.auto_quality = AutoQuality(room_id, time.monotonic())
        else:
            self.auto_quality.last_switch = time.monotonic()
            self.auto_quality.stable_since = self.auto_quality.stalled_since = None
            self.auto_quality.has_played = False

    def _check_auto_quality(self):
        if self.auto_quality is None or self.paused or self._hls_proxy is None:
            return
        quality = self.auto_quality.choose(self._auto_options, self.actual_quality,
            self._hls_proxy.network_speed(), "buffering" if self._frozen_ticks >= 4 else self.state,
            time.monotonic())
        if quality is not None:
            self.autoQualityRequested.emit(quality)

    def _picture_signature(self):
        read = poll_reader(self)
        if self._media is None or not read("vo-configured", False):
            return None
        position = read("time-pos")
        return None if position is None else (position, position)

    def _recover_decoder(self, *, frozen=False) -> bool:
        if (self.silent or self.paused or self._released or self._play_request is None
                or self.decode_mode == "none" or self._source_read_error):
            return False
        if self._hls_proxy is not None and (self._hls_proxy.refresh_required.is_set()
                                            or self._hls_proxy.live_ended.is_set()):
            return False
        read = poll_reader(self)
        cache_end = (read("demuxer-cache-state", {}) or {}).get("cache-end", 0) or 0
        pts = read("time-pos")
        previous = self._decode_snapshot
        blocked = (pts is not None and previous is not None and previous[1] is not None
                   and cache_end > previous[0] and pts == previous[1]
                   and not read("paused-for-cache", False))
        if not frozen:
            self._decode_snapshot = (cache_end, pts)
            self._decode_stall_ticks = self._decode_stall_ticks + 1 if blocked else 0
        if not (self._decoder_error or self._decode_stall_ticks >= 3
                or frozen and blocked and self._decode_stall_ticks > 0):
            return False
        self._decoder_error = False
        self._decode_snapshot = None
        self._decode_stall_ticks = 0
        if (self.source_failure or read("hwdec-current") == "no"
                or any(read(flag, False) for flag in
                       ("eof-reached", "idle-active", "seeking", "paused-for-cache"))):
            return False
        # Switching the active decoder preserves the live connection, including
        # one-time plugin readers and caption relays.
        self._set("hwdec", HWDEC["none"])
        self.decode_mode = "none"
        self._decode_tried.add("none")
        self._stall_ticks = self._frozen_ticks = 0
        self._set_state("connecting")
        self.decoderFallback.emit("none")
        return True

    def _check_picture(self, playing: bool) -> bool:
        if not (self.freeze_watch and playing):
            self._frozen_ticks = 0
            self._last_picture = None
            return False
        signature = self._picture_signature()
        if signature is None or signature[1] == 0:
            self._last_picture = None
            self._frozen_ticks = 0
            return False
        previous = self._last_picture
        self._frozen_ticks = self._frozen_ticks + 1 if signature == previous else 0
        self._last_picture = signature
        if previous is not None and signature != previous:
            self.pictureActivity.emit()
            if self.state == "frozen":
                self._set_state("playing")
        return self._frozen_ticks >= self._picture_limit

    def _check_picture_tick(self) -> None:
        if self._released or self._media is None:
            return
        if not self.video_widget.isVisible() or self.video_widget.window().isMinimized():
            self._check_picture(False)
            return
        read = poll_reader(self)
        playing = (self.state in ("playing", "frozen") and not self.paused
                   and not read("paused-for-cache", False))
        if (self.stream_profile == "douyu" and self.state == "buffering" and not self.paused
                and not read("paused-for-cache", False)):
            video, audio = read("time-pos"), read("audio-pts")
            # Video stalls can mark the tile buffering while audio keeps advancing.
            playing = video is not None and audio is not None and audio - video > 0.5
        if self._check_picture(playing) and not self._recover_decoder(frozen=True):
            self._set_state("frozen")

    def _set_state(self, state: str) -> None:
        if state != "playing" and self._catchup_speed < 1.0:
            self._set_catchup_speed(1.0)
        if state != self.state:
            self.state_generation += 1
            self.state = state
            self.stateChanged.emit(state)

    def set_video_fit_tracking(self, enabled: bool) -> None:
        self._track_video_fit = enabled
        if enabled and self._media is not None and self.state in ('playing', 'frozen'):
            self._update_video_fit()
        else:
            self._set_video_fit(False)

    def _set_video_fit(self, fits: bool) -> None:
        if self.video_fits_16_9 != fits:
            self.video_fits_16_9 = fits
            self.videoFitChanged.emit()

    def _update_video_fit(self) -> None:
        from .pip_geometry import video_aspect
        aspect = video_aspect(self)
        self._set_video_fit(aspect is not None and math.isclose(aspect, 16 / 9, rel_tol=.001))

    def _check(self) -> None:
        if self.paused or self._released or self._media is None:
            return
        if self._hls_proxy is not None and self._hls_proxy.refresh_required.is_set():
            self._set_state("error")
            return
        if self._recover_decoder():
            return
        read = poll_reader(self)
        current = read("time-pos")
        advanced = current is not None and (self._last_time is None or current > self._last_time)
        self._last_time = current
        eof = read("eof-reached", False)
        ended = eof or read("idle-active", False)
        if (eof and current is not None
                and getattr(self, "stream_profile", "") == "douyu"):
            if not self.source_failure:
                self.source_failure = "LIVE_EOF"
            self._set_state("error")
            return
        if advanced and not ended and read("vo-configured", False):
            if self.stream_profile == "m3u_cctv_clear" and self._startup_buffering and self.source_failure.startswith("HTTP_"):
                # FFmpeg may probe an unavailable alternative before successfully opening the selected rendition.
                self.source_failure = ""
                self._source_read_error = False
            self._startup_buffering = False
            self._stall_ticks = 0
            # A playing callback can queue a first-frame screenshot in mpv.
            # Read before that queue, but keep the resolution signal after playing.
            session = self.play_session if self.report_video_resolution else None
            params = read('video-params') if session is not None else None
            if self.state != "frozen":
                self._set_state("playing")
            if self._track_video_fit:
                self._update_video_fit()
            if (params and self.report_video_resolution and self._media is not None
                    and session == self.play_session):
                width, height = params.get('w'), params.get('h')
                if width and height:
                    resolution = f'{width}×{height}'
                    if resolution != self._reported_video_resolution:
                        self._reported_video_resolution = resolution
                        self.videoResolutionChanged.emit(resolution)
            return
        if self._hls_proxy is not None and self._hls_proxy.live_ended.is_set():
            self._set_state("error")
            return
        if self.stream_profile in BILI_PROFILES and self.state == "error":
            return  # The retry owns this stall until playback actually advances.
        self._stall_ticks += 2 if ended else 1
        limit = self._buffer_limit
        if self.stream_profile == "douyin" and self._startup_buffering:
            limit = self.DOUYIN_STARTUP_BUFFER_TICKS
        clear_refill = self.stream_profile == "m3u_cctv_clear" and not self._startup_buffering
        bili_refill = self.stream_profile in BILI_PROFILES and not self._startup_buffering
        if bili_refill and self._stall_ticks == 1:
            self._refill_watch.reset()
        if ((bili_refill or clear_refill or self.stream_profile in BUFFERED_PROFILES) and not ended
                and read("paused-for-cache", False) and not self.silent
                and not self._source_read_error and not self.source_failure):
            if bili_refill:
                # A stale cache-speed can outlive the last packet. Only count playable time.
                end = read("demuxer-cache-duration")
                if end is None:
                    end = (read("demuxer-cache-state", {}) or {}).get("cache-end")
                limit = self._refill_watch.bili_wait_limit(limit, end)
            elif clear_refill:
                # A single slow HLS segment can leave cache-end stationary until it arrives.
                limit = RefillWatch.MAX_REFILL_TICKS
            else:
                cache = read("demuxer-cache-state", {}) or {}
                limit = self._refill_watch.wait_limit(limit, cache.get("cache-end"))
        if self._stall_ticks >= limit:
            self._set_state("error")
        elif self._stall_ticks >= 2:
            self._set_state("buffering")
