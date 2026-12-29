"""Offline DDMonitorCE Bilibili follow report. Windows, Python 3.12+, standard library only."""
from collections import Counter, deque
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys


LOG_NAME = re.compile(r"ddm-[0-9]{4}-[0-9]{2}-[0-9]{2}\.log(?:\.[1-5])?")
STAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2},[0-9]{3}) (.+)")
ERRORS = (r"ReadTimeout|ConnectTimeout|Timeout|ConnectionError|ChunkedEncodingError|ProxyError|SSLError|"
          r"TooManyRedirects|HTTPError|JSONDecodeError|ValueError|RequestException")
OLD = re.compile(r"(?i:WARNING) ddm\.bili: \[关注导入\] B 站(关注列表第 [0-9]{1,5} 页|直播间信息(?:第 [0-9]{1,5} 批)?) "
                 rf"(暂停=(?:HTTP 412|HTTP 429|-412|-352|-509|验证)|异常=(?:{ERRORS}) 尝试=[123])")
VERIFY = re.compile(r"(?i:WARNING) ddm\.bili_request_policy: \[B站网页验证\] 首次触发时间=[0-9:T-]{19} "
                    r"分组=([a-z0-9_-]{1,50}) 接口=(\S{1,256})")
PREFIX = r"(?i:INFO) ddm\.bili_follow_trace: \[关注诊断\] "
SESSION = re.compile(PREFIX + r"event=(begin|resume|verified|success|paused|verification|failed|Cancelled|FollowLoginRequired)"
                     r" follows=([0-9]{1,6}) queried=([0-9]{1,6}) rooms=([0-9]{1,6})")
REQUEST = re.compile(PREFIX + r"stage=(account|page|batch|background|preflight) n=([0-9]{1,5}) size=([0-9]{1,4}) "
                     r"try=([123]) source=(response|network|local) http=(0|[1-5][0-9]{2}) code=(na|-?[0-9]{1,6}) "
                     r"type=(json|html|other|unknown) voucher=([01]) retry=(-1|[0-9]{1,7}) wait=([0-9]{1,7}) "
                     rf"ms=([0-9]{{1,8}}) result=(ok|other|paused|verification|{ERRORS}) limit=(na|HTTP412|HTTP429|-352|-412|-509)(?: active=([0-9]{{1,3}}))?")
EVENTS = dict(begin="开始读取", resume="从断点继续", verified="验证后继续", success="读取完成",
              paused="暂停，需手动重试", verification="等待网页验证", failed="读取失败",
              Cancelled="已取消", FollowLoginRequired="登录失效或未登录")


def interpret(message):
    """Only fixed labels and validated scalar fields can reach the report."""
    if match := SESSION.fullmatch(message):
        event, follows, queried, rooms = match.groups()
        return "session", f"{EVENTS[event]}　关注 {follows} 人，已查 {queried} 人，直播间 {rooms} 个"
    if match := REQUEST.fullmatch(message):
        stage, n, size, attempt, source, status, code, media, voucher, retry, wait, ms, result, limit, active = match.groups()
        label = dict(account="登录检查", page=f"关注第 {n} 页", batch=f"直播间第 {n} 批",
                     background="后台或非导入查询", preflight="直播间查询前置检查")[stage]
        details = [label]
        if size != "0":
            details.append(f"每页上限 {size}" if stage == "page" else f"本批 {size} 人")
        details.append(f"尝试 {attempt}")
        if source == "response":
            details.extend([f"收到 HTTP {status}", f"业务码 {code}", f"类型 {media}", f"验证票据 {voucher}"])
            if retry != "-1":
                details.append(f"Retry-After {retry} 秒")
        elif source == "local":
            details.append("本地拦截，未发送请求")
        else:
            details.append("请求未取得响应")
        if limit != "na":
            details.append(f"限制 {limit}")
        if wait != "0":
            default = "（默认）" if source == "response" and retry == "-1" and wait == "60" else ""
            details.append(f"冷却剩余 {wait} 秒{default}")
        if active and active != "0":
            details.append(f"在途 {active}")
        if result == "ok" and code != "0":
            result = "业务未确认成功"
        details.extend([f"耗时 {ms} ms", f"结果 {result}"])
        kind = "request"
        if stage == "background":
            kind = "background"
        elif source == "local":
            kind = "local"
        elif source == "network":
            kind = "network"
        elif status in ("412", "429"):
            kind = status
        elif result != "ok" or status != "200" or code != "0":
            kind = "abnormal"
        return kind, "　".join(details)
    if match := OLD.fullmatch(message):
        step, info = match.groups()
        if step == "直播间信息":
            return "background", f"无批号，可能为后台查询　{info}"
        return "legacy", f"{step}　{info}" + ("（来源未记录）" if info.startswith("暂停=") else "")
    if match := VERIFY.fullmatch(message):
        group = {("following", "/x/relation/followings"): "关注列表",
                 ("live-by-uid", "/room/v1/Room/get_status_info_by_uids"): "直播间信息或后台头像",
                 ("account", "/x/web-interface/nav"): "登录检查"}.get(match.groups(), "其他接口")
        return "challenge", f"首次触发网页验证　{group}（全局事件）"


def local(path):
    """Reject network paths, device names and directory/file links before reading."""
    if not path.is_absolute() or ".." in path.parts:
        return False
    if os.name == "nt":
        import ctypes
        if not re.fullmatch("[a-zA-Z]:", path.drive) or any(":" in part for part in path.parts[1:]):
            return False
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            return False
    return not any(p.is_symlink() or p.is_junction() for p in [*reversed(path.parents), path])


def sources(home, folder, skipped):
    locations = home / "locations"
    registered = set()
    if local(locations) and locations.is_dir():
        for entry in locations.glob("*.json"):
            if not re.fullmatch("[0-9a-f]{16}", entry.stem):
                continue
            registered.add(entry.stem)
            try:
                if not local(entry) or entry.stat().st_size > 65536:
                    raise ValueError
                root = json.loads(entry.read_text(encoding="utf-8-sig"))["root"]
                logs = Path(root) / "logs"
                if not local(logs) or not logs.is_dir():
                    raise ValueError
                yield logs
            except (OSError, TypeError, ValueError, KeyError, RecursionError):
                skipped["location"] += 1
    data = home / "data"
    if local(data) and data.is_dir():
        for root in data.iterdir():
            if root.name not in registered and re.fullmatch("[0-9a-f]{16}", root.name):
                yield root / "logs"
    yield folder / "logs"
    if os.environ.get("TEMP"):
        yield Path(os.environ["TEMP"]) / "DDMonitorCE-startup-logs"


def scan(path, skipped):
    files = []
    if not local(path):
        skipped["unsafe"] += 1
        return []
    for p in path.iterdir() if path.is_dir() else (path,):
        if not LOG_NAME.fullmatch(p.name):
            continue
        try:
            if local(p) and p.is_file():
                files.append((p.stat().st_mtime, p))
            else:
                skipped["unsafe"] += 1
        except OSError:
            skipped["io"] += 1
    rows = deque(maxlen=2000)
    skipped["cap"] += max(0, len(files) - 24)
    for _, p in sorted(files, reverse=True)[:24][::-1]:
        try:
            with p.open("rb") as stream:
                length = os.fstat(stream.fileno()).st_size
                if length > 6 * 1024 * 1024:
                    stream.seek(-6 * 1024 * 1024, 2)
                    stream.readline()
                    skipped["cap"] += 1
                skipped["read"] += 1
                for raw in stream:
                    if len(raw) > 2048 or b"ddm.bili" not in raw:
                        continue
                    line = raw.decode("utf-8-sig", "replace").rstrip("\r\n")
                    match = STAMP.fullmatch(line)
                    if match and (item := interpret(match[2])):
                        if len(rows) == rows.maxlen:
                            skipped["cap"] += 1
                        rows.append((match[1], *item))
        except OSError:
            skipped["io"] += 1
    return sorted(rows, key=lambda row: row[0])


def environment():
    flags = []
    if sys.platform == "win32":
        import winreg
        v = sys.getwindowsversion()
        flags.append(f"Windows NT {v.major}.{v.minor} build {v.build}")
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
                enabled = bool(winreg.QueryValueEx(key, "ProxyEnable")[0])
            flags.append("系统手动代理开关" + ("开" if enabled else "关"))
        except OSError:
            flags.append("系统手动代理开关未知")
    proxy = any(os.environ.get(key) for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"))
    flags.append("代理环境变量" + ("已设置" if proxy else "未设置"))
    return "　".join(flags) + "（生成报告时，不能据此断定请求经过代理）"


def finding(text):
    if "验证票据 1" in text or "结果 verification" in text or "暂停=验证" in text:
        return "本次遇到网页验证要求，请在客户端内由本人完成验证。"
    if "本地拦截" in text:
        return "本次尚未发出请求。请查看前一条实际响应和剩余冷却时间。"
    if "收到 HTTP 412" in text or "收到 HTTP 429" in text:
        return "本次请求收到限制响应。按提示等待，若最终失败，请在原窗口重试一次。"
    if "来源未记录" in text:
        return "旧警告没有记录限制来源，不能据此推断这次有新请求发出。"
    if "业务码 -101" in text:
        return "服务端提示登录状态失效，请检查客户端登录状态。"
    if "ProxyError" in text:
        return "代理连接异常，请核对故障发生时的代理设置。"
    if "SSLError" in text:
        return "TLS 连接异常，请核对系统时间和证书环境。"
    if "Timeout" in text:
        return "请求超时，请检查同一页或同一批后续是否恢复。"
    if "ConnectionError" in text or "ChunkedEncodingError" in text:
        return "连接或传输中断，未确认是平台限制。"
    if "类型 html" in text:
        return "收到网页格式的响应，单凭该格式无法确定是否需要验证。"
    return "请结合下面的请求阶段、业务码和随后进度判断。"


def section(index, rows):
    stats = Counter(kind for _, kind, _ in rows)
    lines = [f"【日志来源 {index}】{rows[0][0]} 至 {rows[-1][0]}"]
    for stamp, kind, text in reversed(rows):
        if kind == "session":
            lines.append(f"最近一次诊断版进度　{stamp}　{text}")
            break
    # The client also writes a legacy warning immediately after each detailed failure.
    # Never assign provenance to that warning based only on temporal proximity.
    for kinds, label in (({"412", "429", "abnormal", "local", "network"}, "最近一次诊断异常"),
                         ({"legacy"}, "最近一条旧格式警告")):
        for stamp, kind, text in reversed(rows):
            if kind in kinds:
                lines.append(f"{label}　{stamp}　{text}")
                if kind != "legacy" or not stats["session"]:
                    lines.append(finding(text))
                break
    if stats["412"] or stats["429"]:
        lines.append(f"导入期间实际收到 HTTP 412 共 {stats['412']} 次、HTTP 429 共 {stats['429']} 次。"
                     "响应可能来自服务端或中间网络，具体拦截规则无法由状态码确定。")
    if stats["local"]:
        lines.append(f"本地拦截 {stats['local']} 次。查看此前的限制响应或全局验证事件，等待冷却结束或完成本人验证。")
    if stats["network"]:
        lines.append(f"有 {stats['network']} 次请求未取得 HTTP 响应。请按时间线核对超时、连接、代理或 TLS 异常。")
    if stats["challenge"]:
        lines.append("出现网页验证。只有接口、时间和本次导入相符时才能关联，验证须由本人完成。")
    if stats["legacy"] and not stats["session"]:
        lines.append("只有导入警告，无法确定最终结果或区分远端限制和本地冷却。建议使用匹配的诊断入口复现一次。")
    if not stats["session"] and not stats["legacy"]:
        lines.append("未找到可确认本次导入结果的记录。后台查询或全局验证可能与本次无关。")
    lines.append(f"时间线（按本地时间，显示最近 {min(200, len(rows))} / {len(rows)} 条）")
    lines.extend(f"{t}  {text}" for t, _, text in rows[-200:])
    return lines


def build(paths, skipped):
    groups = []
    try:
        seen = set()
        for path in paths:
            if path in seen:
                continue
            seen.add(path)
            try:
                if rows := scan(path, skipped):
                    groups.append(rows)
            except OSError:
                skipped["io"] += 1
    except OSError:
        skipped["io"] += 1
    lines = ["DD监控室CE　B 站关注导入诊断报告 1.1",
             "生成时间　" + datetime.now().astimezone().isoformat(timespec="seconds"), environment(),
             f"读取日志 {skipped['read']} 份，命中 {len(groups)} 个来源。目录映射异常 {skipped['location']}，"
             f"读取失败 {skipped['io']}，跳过不安全路径 {skipped['unsafe']}，截断计数 {skipped['cap']}。",
             "各来源单独分析。旧格式警告只作对照，可能与诊断明细重复，不累加。报告不包含原始日志、账号或路径。"]
    if not groups:
        lines += ["", "未找到可识别的关注导入或验证记录，不能判定读取成功。",
                  "可将「设置 → 数据与存储 → 打开数据目录」里的 logs 文件夹拖到本工具上。",
                  "正式版可能没有导入明细。如果仍然失败，可使用对应版本的诊断入口复现一次后再运行。"]
    for i, rows in enumerate(sorted(groups, key=lambda group: group[-1][0], reverse=True), 1):
        lines += [""] + section(i, rows)
    lines += ["", "【说明】",
              "诊断版记录来自 v1.1.6 修订 1 专用入口。手动重试或自动继续时，单次请求的尝试序号可能从 1 重新计数。",
              "类型为响应声明的 Content-Type，na 表示未记录。验证票据 1 表示检测到验证要求，0 不排除其他网页挑战。",
              "在途为请求发出前本进程 B 站请求策略的瞬时计数，包含本次。仅反映该策略覆盖的请求。",
              "耗时包括本地排队。HTTP 412 本身不能证明账号、IP 或关注数量触发风控。",
              "如需反馈，请确认时间与问题相符，仅发送这份报告。"]
    return "\n".join(lines) + "\n"


def main(args):
    folder = Path(sys.executable if getattr(sys, "frozen", False) else __file__).absolute().parent
    home = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DDMonitorCE"
    skipped = Counter()
    paths = [Path(p).absolute() for p in args] if args else sources(home, folder, skipped)
    report = build(paths, skipped)
    filename = datetime.now().strftime("DDM-Follow-%Y%m%d-%H%M%S-%f.txt")
    for destination in (folder, Path.home() / "Documents"):
        try:
            if not local(destination):
                continue
            path = destination / filename
            with path.open("x", encoding="utf-8-sig") as stream:
                stream.write(report)
            print("已生成报告，请仅发送此 TXT 文件。\n" + str(path))
            return 0
        except OSError:
            continue
    print("无法写入报告。请将工具解压至本机可写文件夹后再运行。")
    return 1


if __name__ == "__main__":
    status = main(sys.argv[1:])
    if getattr(sys, "frozen", False) and sys.stdin and sys.stdin.isatty():
        print("按回车键关闭。", flush=True)
        sys.stdin.readline()
    raise SystemExit(status)
