"""Standalone, anonymous Bilibili room checks for Windows. No DDMonitorCE runtime required."""
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time

import requests

from follow_report import environment, local


UID, ROOM = 2094031249, 22748536
BASE = "https://api.live.bilibili.com/room/v1/Room/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CHECKS = ("GET  getRoomInfoOld（单人查询）",
          "POST get_status_info_by_uids（正式版写法，未声明 Content-Type）",
          "POST get_status_info_by_uids（相同请求体，application/json）")
JSON_POST = 2


def make_request(index):
    headers = {"User-Agent": UA if index else "Mozilla/5.0", "Referer": "https://live.bilibili.com/"}
    if index == 0:
        return requests.Request("GET", BASE + "getRoomInfoOld", headers=headers, params={"mid": UID})
    payload = {"uids": [UID]}
    body = {"data": json.dumps(payload)} if index == 1 else {"json": payload}
    return requests.Request("POST", BASE + "get_status_info_by_uids", headers=headers, **body)


def connection_info(response):
    # Best effort, before urllib3 returns the connection to its pool. Never read peer addresses.
    sock = getattr(getattr(response.raw, "connection", None), "sock", None)
    family = {socket.AF_INET: "IPv4", socket.AF_INET6: "IPv6"}.get(getattr(sock, "family", None), "未知")
    version = sock.version() if isinstance(sock, ssl.SSLSocket) else None
    tls = version if version in ("TLSv1.2", "TLSv1.3") else "TLS 未知"
    return f"连接 {family}　{tls}"


def inspect_response(response, index, details):
    status = response.status_code
    mime = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    kind = {"application/json": "JSON", "text/html": "HTML"}.get(mime, "其他或未知")
    retry = response.headers.get("Retry-After", "")
    delay = retry + " 秒" if retry.isascii() and retry.isdecimal() and len(retry) <= 7 else ("有" if retry else "无")
    details.extend([f"HTTP {status}", f"类型 {kind}", f"Retry-After {delay}", connection_info(response)])
    if 300 <= status < 400:
        return "重定向，未跟随"
    body = bytearray()
    for chunk in response.iter_content(16384):
        if len(body) + len(chunk) > 256 * 1024:
            return "响应过大"
        body.extend(chunk)
    details.append(f"解码后响应 {len(body)} 字节")
    try:
        obj = json.loads(body)
    except (ValueError, RecursionError):
        obj = None
    obj = obj if isinstance(obj, dict) else {}
    code = obj.get("code")
    if type(code) is not int or abs(code) > 999999:
        code = "未知"
    data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    voucher = bool(obj.get("v_voucher") or data.get("v_voucher"))
    details.extend([f"业务码 {code}", "验证票据 " + ("有" if voucher else "未检出")])
    if voucher:
        return "要求网页验证"
    if status in (412, 429) or code in (-412, -352, -509):
        return "收到限制响应"
    if status != 200 or code != 0 or kind == "HTML":
        return "未确认接口成功"
    if index == 0 and data.get("roomStatus") == 0:
        return "接口报告尚未开通直播间"
    record = data if index == 0 else data.get(str(UID))
    if not isinstance(record, dict) or str(record.get("roomid" if index == 0 else "room_id")) != str(ROOM):
        return "房间不匹配或未返回"
    if index == JSON_POST:
        details.extend(["房间匹配", "直播状态字段 " + ("有" if "live_status" in record else "无"),
                        "头像地址 " + ("有" if record.get("face") else "无")])
    return "通过"


def failure(error):
    for cls, label in ((requests.exceptions.ProxyError, "代理连接失败"),
                       (requests.exceptions.SSLError, "TLS 校验或握手失败"),
                       (requests.Timeout, "请求超时")):
        if isinstance(error, cls):
            return label
    cause = error
    for _ in range(8):
        if cause is None:
            break
        if isinstance(cause, socket.gaierror):
            return "DNS 解析失败"
        cause = cause.__cause__ or cause.__context__
    return "网络连接失败" if isinstance(error, requests.ConnectionError) else "检测异常"


def probe(index, details):
    # Prepare without .netrc, reuse the normal proxy and CA settings only. Each check has a fresh cookie jar.
    with requests.Session() as session:
        session.trust_env = False
        req = session.prepare_request(make_request(index))
        if "Cookie" in req.headers or "Authorization" in req.headers:
            return "无法保证匿名，未发送"
        if index == JSON_POST:
            if req.headers.get("Content-Type") != "application/json":
                return "请求类型异常，未发送"
            details.append(f"Content-Type application/json　请求体 {len(req.body)} 字节")
        session.trust_env = True
        settings = session.merge_environment_settings(req.url, {}, True, True, None)
        session.trust_env = False
        proxy = requests.utils.select_proxy(req.url, settings["proxies"])
        details.append("Requests 选用代理 " + ("是" if proxy else "否"))
        with session.send(req, allow_redirects=False, timeout=(4, 7), **settings) as response:
            return inspect_response(response, index, details)


def diagnose(*, json_only=False):
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    version = "2.0（标准 JSON 单次检测）" if json_only else "1.0"
    scope = "只测 V1 第 3 项，不重复前两项。" if json_only else "逐项间隔 2 秒。"
    lines = [f"DD监控室CE　B 站直播间接口独立检测 {version}", "开始时间　" + stamp, environment(),
             f"Python {sys.version.split()[0]}　Requests {requests.__version__}　{ssl.OPENSSL_VERSION}",
             f"固定公开样本 UID {UID}　预期房间 {ROOM}　{BASE}",
             scope + "匿名查询，不带账号 Cookie，不重试，不跟随重定向。", ""]
    checks = (JSON_POST,) if json_only else range(len(CHECKS))
    passed = 0
    for step, index in enumerate(checks):
        title = CHECKS[index]
        lines.append(f"{step + 1}. {title}")
        if step != passed:
            lines.append("   跳过，前项未通过，未发送请求。")
            continue
        if step:
            time.sleep(2)
        print(f"[{step + 1}/{len(checks)}] {title}", flush=True)
        details = []
        start = time.monotonic()
        try:
            result = probe(index, details)
        except Exception as error:
            # Raw exceptions can contain proxy credentials, paths and URLs.
            result = failure(error)
        elapsed = round((time.monotonic() - start) * 1000)
        lines.append("   " + "　".join([result, *details, f"耗时 {elapsed} ms"]))
        if result == "通过":
            passed += 1
    summary = "已返回预期房间。" if passed == len(checks) else f"第 {passed + 1} 项未通过，已停止。"
    lines.extend(["", f"通过 {passed}/{len(checks)}　{summary}"])
    if json_only:
        lines.append("请与同一电脑的 V1 第 2 项对照。检测时间和请求顺序不同，不能单独确定请求头的影响。")
    elif passed < 2:
        lines.append("未完成两种 POST 写法的对比，无法判断 Content-Type 的影响。")
    lines.extend(["连接类型仅指当前套接字。代理设置不能证明完整网络路径。",
                  "本次只查一个公开 UID，未测试登录态或整批关注。单凭 412 无法判断具体限制原因。"])
    return "\n".join(lines) + "\n"


def save_report(report, folder, *, json_only=False):
    prefix = "DDM-Bili-Probe-V2-" if json_only else "DDM-Bili-Probe-"
    name = prefix + datetime.now().strftime("%Y%m%d-%H%M%S-%f.txt")
    home = Path.home()
    destinations = [home / "Desktop", home / "Documents", home]
    # Opening an EXE directly inside a ZIP can leave it in a short-lived extraction directory.
    temporary = os.environ.get("TEMP")
    if not temporary or not folder.is_relative_to(Path(temporary)):
        destinations.insert(0, folder)
    for directory in destinations:
        try:
            if local(directory):
                path = directory / name
                with path.open("x", encoding="utf-8-sig") as output:
                    output.write(report)
                return path
        except OSError:
            continue


def main(*, json_only=False):
    print("正在匿名检测 B 站直播间接口，无需登录。请保持窗口打开，完成后会自动生成 TXT。", flush=True)
    frozen = getattr(sys, "frozen", False)
    folder = Path(sys.executable if frozen else __file__).absolute().parent
    path = save_report(diagnose(json_only=json_only), folder, json_only=json_only)
    message = (f"报告已生成，无需重复检测。请把选中的 TXT 发给维护者。\n{path}" if path else
               "无法保存报告，请将工具解压到桌面后再双击运行。")
    print(message, flush=True)
    if frozen and not os.environ.get("DDM_NO_SAVE"):
        import ctypes
        if path:
            try:
                subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "explorer.exe"), "/select,", str(path)])
            except OSError:
                message = f"报告已生成，请手动找到并发送这个 TXT。\n{path}"
        ctypes.windll.user32.MessageBoxW(None, message, "B 站接口检测", 0x40 if path else 0x30)
    return 0 if path else 1


if __name__ == "__main__":
    raise SystemExit(main())
