// One explicitly confirmed launch. No injection, dump, network or configuration access.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyFileVersion("1.5.4.0")]

namespace DDMonitorDiagnostics
{
    internal static class StartupProbe
    {
        const string Name = "DD监控室CE";
        static readonly string Home = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "DDMonitorCE");
        static readonly string Runtime = Path.Combine(Home, "runtime");
        static readonly Stopwatch Clock = new Stopwatch();
        static DateTime start;
        static StreamWriter report;
        static readonly HashSet<string> observed = new HashSet<string>();

        static void Write(string text)
        {
            report.WriteLine("+{0,6} ms  {1}", Clock.ElapsedMilliseconds, text);
        }

        static void Once(string text)
        {
            if (observed.Add(text)) Write(text);
        }

        static IDictionary<string, object> Metadata(string path)
        {
            if (new FileInfo(path).Length > 65536 || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException();
            return new JavaScriptSerializer { RecursionLimit = 12 }.Deserialize<Dictionary<string, object>>(
                File.ReadAllText(path, Encoding.UTF8));
        }

        // Follow ddm.data_paths, including the first run before the location file exists.
        internal static string DataFolder(string program, string home, bool installed, out bool pending)
        {
            pending = false;
            string id;
            using (var sha = System.Security.Cryptography.SHA256.Create())
                id = BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(program.ToLowerInvariant())))
                    .Replace("-", "").ToLowerInvariant().Substring(0, 16);
            string location = Path.Combine(home, "locations", id + ".json");
            if (!File.Exists(location)) return installed ? Path.Combine(home, "data", id) : program;
            var info = Metadata(location);
            pending = info.ContainsKey("pending");
            string path = (string)info["root"];
            if (!Path.IsPathRooted(path)) throw new InvalidDataException();
            return Path.GetFullPath(path);
        }

        const string Stage = "(?:paths|imports|qt|instance|config|theme|notice|rooms|window|sidebar|sidebar_rows|" +
            "sidebar_controls|wall|controls|restore|layout|preferences|plugins|skin_accounts|room_sync|tray|" +
            "services|settings_warm|hooks|show|post_show|event_loop|first_turn)";
        const string Ms = @"[0-9]{1,9}(?:\.[0-9])?";
        static readonly Regex PhaseLine = new Regex(@"^\[启动分段\] total_ms=(" + Ms +
            @") wall_ms/thread_cpu_ms((?: " + Stage + "=" + Ms + "/" + Ms + @"){1,32})\z");
        static readonly Regex PluginLine = new Regex(@"^\[启动插件\] index=([1-9]|[12][0-9]|3[0-2]) import_ms=(" + Ms +
            ") load_ms=(" + Ms + ") controls_ms=(" + Ms + @") calls=([0-9]{1,6})\z");
        static readonly Regex SampleLine = new Regex(@"^\[启动采样\] stage=(" + Stage +
            @") elapsed_ms=([0-9]{1,9}) at=(external|[a-z_]{1,64}:[0-9]{1,6})\z");

        const string Count = "[0-9]{1,9}";
        const string Module = "(?:app|player|mpv|stream_playback|audio_output|sidebar_item|sidebar_items|sidebar_thumbnail|" +
            "sidebar_interaction|sidebar_navigation|sidebar_sort|sidebar_folder_control|room_images|room_status|" +
            "theme|plugins|tile_widgets|tile_presentation|continuous_corners|skin_background|fullscreen_bar|window_layout|video_surface)";
        const string Frame = Module + ":[0-9]{1,6}";
        static readonly Regex ResponseLine = new Regex(@"^\[首窗\] (" +
            "response_start offset_ms=" + Count +
            "|plugin=(?:[1-9]|[12][0-9]|3[0-2]) import_cpu_ms=" + Ms +
            "|checkpoint=sidebar_(?:polished|header|search|status|scroll|rows|navigation|filter|done) offset_ms=" + Count +
            "|plugin_failure=(?:[1-9]|[12][0-9]|3[0-2]) phase=(?:entry|import|load) error=(?:missing|import|io|syntax|attribute|other) dependency=(?:streamlink|ddm|PySide6|requests|cv2|other)" +
            "|preload selected=[1-6] failed=[0-6] cleared=" + Count + " elapsed_ms=" + Ms +
            "|import_issue=(?:[0-9]|[12][0-9]|3[0-2]) error=(?:missing|import|attribute|other) source=(?:streamlink|other) partial=[01] orphan=[01] utils=[01]" +
            "|dispatch start_ms=" + Count + " wakes=" + Count + " blocks=" + Count + " wheels=" + Count + " changes=" + Count +
            "|sidebar_input wheels=" + Count + " changes=" + Count + " first_wheel_ms=(?:-1|" + Count +
                ") first_move_ms=(?:-1|" + Count + ") max_gap_ms=" + Count +
            "|pulse_gap start_ms=" + Count + " elapsed_ms=" + Ms + " cpu_ms=" + Ms +
            "|job=(?:cache_batch|plugin_check|plugin_offers|cached_covers|cached_avatars|account_refresh|room_avatars|status_refresh|mpv_warm|mpv_import|mpv_create|mpv_bind|loadfile|audio_monitor|audio_query|play|room_status|drag_prepare|show_call) start_ms=" +
                Count + " elapsed_ms=" + Ms + " cpu_ms=" + Ms +
            "|first_paint_ms=(?:-1|" + Count + ") surface_count=" + Count + " repeat_count=" + Count +
                " surface_ms=" + Ms + " max_ms=" + Ms +
            "|event=(?:Timer|MetaCall|UpdateRequest|LayoutRequest|Paint|Resize|Wheel|Show|PolishRequest|StyleChange|Expose|DeferredDelete|Other)" +
                " target=(?:MainWindow|Sidebar|NavItem|Tile|VideoSurface|QWidget|QWindow|QLabel|QTimer|QScrollBar|QApplication|ElidedLabel|NavThumb|RoomListBox|QWidgetWindow|Other)" +
                " at_ms=" + Count + " duration_ms=" + Ms + " paints=" + Count + " paint_ms=" + Ms +
            "|heartbeat=(?:idle|scroll) ticks=" + Count + " max_ms=" + Ms + " over50=" + Count + " over250=" + Count +
            "|gap=(?:idle|scroll) at_ms=" + Count + " duration_ms=" + Ms + " hits=[0-8] samples=[0-8] stack=(?:external|" +
                Frame + "(?:>" + Frame + "){0,3})" +
            "|axis=(?:vertical|horizontal) bursts=" + Count + " changes=" + Count + " active_ms=" + Count + " max_gap_ms=" + Count +
            "|response_end duration_ms=" + Count + " wheels=" + Count + " first_wheel_ms=(?:-1|" + Count +
                ") first_move_ms=(?:-1|" + Count + @"))\z");

        // Parse only known fields. Never export arbitrary messages or file paths.
        internal static string Milestone(string line, DateTime since, DateTime until)
        {
            if (line.Length > 4096) return null;
            var match = Regex.Match(line, @"^([0-9-]{10} [0-9:]{8},[0-9]{3}) (?i:INFO|WARNING) ddm\.output: (.+)$");
            DateTime at;
            if (!match.Success || !DateTime.TryParseExact(match.Groups[1].Value, "yyyy-MM-dd HH:mm:ss,fff",
                CultureInfo.InvariantCulture, DateTimeStyles.None, out at) || at < since || at > until) return null;
            string message = match.Groups[2].Value;
            string prefix = "log +" + (long)(at - since).TotalMilliseconds + " ms  ";
            if (message.StartsWith("[首窗] "))
            {
                var response = ResponseLine.Match(message);
                return response.Success ? prefix + "startup_detail " + response.Groups[1].Value : null;
            }
            if (message.StartsWith("[启动分段] "))
            {
                var phases = PhaseLine.Match(message);
                return phases.Success ? prefix + phases.Result("startup_phases total_ms=$1 wall_ms/thread_cpu_ms$2") : null;
            }
            if (message.StartsWith("[启动插件] "))
            {
                var plugin = PluginLine.Match(message);
                return plugin.Success ? prefix + plugin.Result("startup_plugin index=$1 import_ms=$2 load_ms=$3 controls_ms=$4 calls=$5") : null;
            }
            if (message.StartsWith("[启动采样] "))
            {
                var sample = SampleLine.Match(message);
                return sample.Success ? prefix + sample.Result("startup_sample stage=$1 elapsed_ms=$2 at=$3") : null;
            }
            if (message == "[启动] 日志已开启") return prefix + "log_open";
            if (message.StartsWith("[取流] ")) return prefix + "stream_log";
            if (message.StartsWith("[原生诊断] ready pid=")) return prefix + "native_ready";
            if (message.StartsWith("[播放器] 解码方式=")) return prefix + "player_options";
            if (message.StartsWith("[方向] ")) return prefix + "orientation";
            if (message.StartsWith("[覆盖层] 检测到")) return prefix + "overlay_detected";
            if (message.StartsWith("[插件] 跳过 "))
            {
                string reason = message.EndsWith("：配置里没有启用") ? "disabled" :
                    message.Contains("：装载失败：") ? "import" :
                    message.Contains("：on_load 出错：") ? "load" :
                    message.Contains("：没有找到名为 plugin") ? "entry" :
                    message.Contains("：请先更新旧组合插件") ? "replacement" : "other";
                return prefix + "plugin_skipped reason=" + reason;
            }
            var counts = Regex.Match(message, @"^关注房间 ([0-9]{1,8}) 个，画面墙 ([0-9]{1,5}) 个格子");
            if (counts.Success) return prefix + counts.Result("rooms=$1 tiles=$2");
            var plugins = Regex.Match(message, @"^\[插件\] ([0-9]{1,5}) 个插件");
            if (plugins.Success) return prefix + plugins.Result("plugins=$1");
            var timing = Regex.Match(message, @"^\[启动\] 配置加载 ([0-9]{1,9}) ms \| 房间占位 ([0-9]{1,9}) ms \| 界面构建 ([0-9]{1,9}) ms \| 窗口显示 ([0-9]{1,9}) ms$");
            return timing.Success ? prefix + timing.Result("config_ms=$1 rooms_ms=$2 ui_ms=$3 show_total_ms=$4") : null;
        }

        // Only the application's own watchdog output. Never request a dump or export raw frames.
        static readonly Regex UiFrame = new Regex(
            @"^  File ""(?:[^""]*[\\/])?ddm[\\/](" + Module + @"|bili_workers|bili|startup_response)\.py"", line ([0-9]{1,6})(?: in .*)?$");

        static void ReadWatchdog(string folder, int pid)
        {
            if (folder == null) return;
            try
            {
                var path = Path.Combine(folder, "ddm-crash-" + pid + ".log");
                if (!File.Exists(path) || File.GetCreationTime(path) < start) return;
                for (var item = new FileInfo(path) as FileSystemInfo; item != null; item = Directory.GetParent(item.FullName))
                    if ((item.Attributes & FileAttributes.ReparsePoint) != 0) return;
                using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    if (file.Length > 1024 * 1024) { Once("watchdog_limit"); return; }
                    byte[] buffer = new byte[file.Length];
                    int size = file.Read(buffer, 0, buffer.Length);
                    bool stalled = false, ui = false;
                    var frames = new List<string>();
                    foreach (var row in Encoding.UTF8.GetString(buffer, 0, size).Split('\n'))
                    {
                        string line = row.TrimEnd('\r');
                        if (line.StartsWith("[卡死] 界面 "))
                        {
                            stalled = true;
                            Once("watchdog_stall");
                        }
                        if (!stalled) continue;
                        if (line == "[卡死] 调用栈结束") break;
                        if (!line.StartsWith("  "))
                        {
                            var thread = Regex.Match(line, @"^Thread 0x([0-9a-fA-F]{1,8}) \(most recent call first\):$");
                            ui = thread.Success && Convert.ToUInt32(thread.Groups[1].Value, 16) == uiThread;
                        }
                        else if (ui && line.Length <= 4096)
                        {
                            var frame = UiFrame.Match(line);
                            if (frame.Success) frames.Add(frame.Result("$1:$2"));
                            if (frames.Count == 4) break;
                        }
                    }
                    if (frames.Count > 0) Write("watchdog_ui=" + String.Join(">", frames));
                }
            }
            catch (Exception) { Once("watchdog_unavailable"); }
        }

        static readonly Dictionary<string, long> offsets = new Dictionary<string, long>();
        static void ReadLog(string folder, bool baseline)
        {
            if (folder == null) return;
            var today = DateTime.Now;
            var path = Path.Combine(folder, "ddm-" + today.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) + ".log");
            try
            {
                if (!File.Exists(path)) return;
                for (var item = new FileInfo(path) as FileSystemInfo; item != null; item = Directory.GetParent(item.FullName))
                    if ((item.Attributes & FileAttributes.ReparsePoint) != 0) { Once("log_link_skipped"); return; }
                using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    long offset;
                    offsets.TryGetValue(path, out offset);
                    long end = file.Length;
                    if (baseline) { offsets[path] = end; return; }
                    if (end < offset) { offset = 0; Once("log_rotated"); }
                    if (end == offset) return;
                    if (end - offset > 1024 * 1024) { offset = end - 1024 * 1024; Once("log_tail_limited"); }
                    file.Position = offset;
                    byte[] chunk = new byte[end - offset];
                    int n = file.Read(chunk, 0, chunk.Length);
                    int last = Array.LastIndexOf(chunk, (byte)10, n - 1, n);
                    if (last < 0) return;
                    offsets[path] = offset + last + 1;
                    var readUntil = DateTime.Now;
                    foreach (string row in Encoding.UTF8.GetString(chunk, 0, last).Split('\n'))
                    {
                        var label = Milestone(row.TrimEnd('\r'), start, readUntil);
                        if (label != null && logCount < LogLimit)
                        {
                            logCount++;
                            Write(label);
                            if (label.Contains(" startup_detail checkpoint=sidebar_done ")) inputExpected = true;
                            if (label.Contains(" startup_detail sidebar_input ")) inputReceived = true;
                            if (logCount == LogLimit) Write("log_limit");
                        }
                    }
                }
            }
            catch (Exception) { Once("log_unavailable"); }
        }

        // Up to 240 samples plus the final summary and ordinary milestones.
        const int LogLimit = 480;
        static uint uiThread;
        static int logCount;
        static bool inputExpected, inputReceived;
        [StructLayout(LayoutKind.Sequential)]
        struct IO { public ulong reads, writes, other, readBytes, writeBytes, otherBytes; }
        [DllImport("kernel32.dll")] static extern bool GetProcessIoCounters(IntPtr process, out IO counters);
        [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out long idle, out long kernel, out long user);
        [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx([In, Out] ulong[] status);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
        [DllImport("user32.dll")] static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr w, IntPtr l,
            uint flags, uint timeout, out IntPtr result);

        static long prevIdle, prevTotal;
        static int firstThread;
        static void Sample(Process p)
        {
            long idle, kernel, user;
            string load = "";
            if (GetSystemTimes(out idle, out kernel, out user))
            {
                long total = kernel + user;
                if (prevTotal > 0 && total > prevTotal)
                    load += " system_busy_pct=" + (100 - 100 * (idle - prevIdle) / (total - prevTotal));
                prevTotal = total;
                prevIdle = idle;
            }
            var mem = new ulong[8];
            mem[0] = 64;
            if (GlobalMemoryStatusEx(mem)) load += " free_MB=" + (mem[2] >> 20) + " total_MB=" + (mem[1] >> 20);
            if (p == null) { Write("system" + load); return; }
            IO io;
            if (GetProcessIoCounters(p.Handle, out io))
                load += " read_KB=" + (io.readBytes >> 10) + " write_KB=" + (io.writeBytes >> 10);
            Write("cpu_ms=" + (long)p.TotalProcessorTime.TotalMilliseconds + " rss_MB=" + (p.WorkingSet64 >> 20)
                + " threads=" + p.Threads.Count + load);
            try
            {
                ProcessThread candidate = null;
                foreach (ProcessThread t in p.Threads)
                {
                    if (firstThread != 0 ? t.Id == firstThread : candidate == null || t.StartTime < candidate.StartTime)
                        candidate = t;
                }
                if (candidate == null) return;
                firstThread = candidate.Id;
                Write("initial_thread_cpu_ms=" + (long)candidate.TotalProcessorTime.TotalMilliseconds + " sample=" +
                    (candidate.ThreadState == System.Diagnostics.ThreadState.Wait ? "wait_" + candidate.WaitReason : candidate.ThreadState.ToString()));
            }
            catch (Exception) { Once("thread_sample_unavailable"); }
        }

        static volatile Process launched;
        static volatile bool launchFailed;
        static long launchMs;
        static int launchError;
        static void Launch(string exe)
        {
            try
            {
                var info = new ProcessStartInfo(exe) { WorkingDirectory = Path.GetDirectoryName(exe), UseShellExecute = false };
                // Round six installs a global Qt notify override when this is inherited.
                info.EnvironmentVariables.Remove("DDM_STARTUP_PROBE");
                var p = Process.Start(info);
                launchMs = Clock.ElapsedMilliseconds;
                launched = p;
            }
            catch (Exception ex)
            {
                launchError = ex.HResult;
                launchFailed = true;
            }
        }

        delegate bool WindowVisitor(IntPtr hwnd, IntPtr data);
        [DllImport("user32.dll")] static extern bool EnumWindows(WindowVisitor visitor, IntPtr data);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd, uint command);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        static extern int GetWindowText(IntPtr hwnd, StringBuilder caption, int length);

        static IntPtr FindMainWindow(int processId)
        {
            // A visible, unowned input indicator may be .NET's first window.
            const uint GW_OWNER = 4;
            IntPtr target = IntPtr.Zero;
            var caption = new StringBuilder(Name.Length + 2); // Reject longer titles with the same prefix.
            EnumWindows(delegate(IntPtr hwnd, IntPtr data)
            {
                uint pid;
                GetWindowThreadProcessId(hwnd, out pid);
                if (pid != processId || !IsWindowVisible(hwnd) || GetWindow(hwnd, GW_OWNER) != IntPtr.Zero)
                    return true;
                if (GetWindowText(hwnd, caption, caption.Capacity) != Name.Length || caption.ToString() != Name)
                    return true;
                target = hwnd;
                return false;
            }, IntPtr.Zero);
            return target;
        }

        static bool MainVisible(Process p)
        {
            string title = p.MainWindowTitle;
            var hwnd = title == Name ? p.MainWindowHandle : FindMainWindow(p.Id);
            if (hwnd == IntPtr.Zero)
            {
                if (title.StartsWith("用户须知")) Once("notice_visible");
                else if (title == "无法启动软件" || title == "无法打开数据目录" || title == "无法保存配置") Once("error_dialog");
                else if (title.Length > 0) Once("other_window");
                return false;
            }
            if (title != Name) Once("main_window_fallback");
            uint owner;
            uint thread = GetWindowThreadProcessId(hwnd, out owner);
            if (owner != p.Id) return false;
            uiThread = thread;
            Once("main_visible");
            if (firstThread != 0) Once("initial_thread_is_ui=" + (firstThread == thread));
            IntPtr result;
            return SendMessageTimeout(hwnd, 0, IntPtr.Zero, IntPtr.Zero, 2, 50, out result) != IntPtr.Zero;
        }

        // x64 WAITCHAIN_NODE_INFO from wct.h. No object names or identifiers are exported.
        [StructLayout(LayoutKind.Sequential, Size = 280)]
        struct WaitNode { public uint Type, Status, Process, Thread; }

        [DllImport("advapi32.dll")]
        static extern IntPtr OpenThreadWaitChainSession(uint flags, IntPtr callback);
        [DllImport("advapi32.dll")]
        static extern void CloseThreadWaitChainSession(IntPtr session);
        [DllImport("advapi32.dll")]
        static extern bool GetThreadWaitChain(IntPtr session, UIntPtr context, uint flags,
            uint thread, ref uint count, [Out] WaitNode[] nodes, out bool cycle);

        static Task<string> pendingWait;

        static void CollectWait()
        {
            if (pendingWait == null || !pendingWait.IsCompleted) return;
            Write(pendingWait.IsFaulted ? "wait_chain_unavailable" : pendingWait.Result);
            pendingWait = null;
        }

        static string WaitSnapshot(int pid, uint thread, long request)
        {
            try
            {
                IntPtr session = OpenThreadWaitChainSession(0, IntPtr.Zero);
                if (session == IntPtr.Zero) return "wait_chain_unavailable";
                try
                {
                    var nodes = new WaitNode[16];
                    uint count = (uint)nodes.Length;
                    bool cycle;
                    if (!GetThreadWaitChain(session, UIntPtr.Zero, 0, thread, ref count, nodes, out cycle)
                        || count == 0 || nodes[0].Type != 8 || nodes[0].Process != pid || nodes[0].Thread != thread)
                    return "wait_chain_unavailable";
                    string[] kinds = { "unknown", "critical_section", "send_message", "mutex", "alpc",
                        "com", "thread_wait", "process_wait", "thread", "activation", "unknown", "socket", "smb" };
                    uint type = count > 1 ? nodes[1].Type : 0;
                    return "wait_chain state=" + (nodes[0].Status == 3 ? "blocked" :
                        nodes[0].Status == 2 ? "running" : "unknown") +
                        " object=" + (type < kinds.Length ? kinds[type] : "unknown") + " cycle=" + cycle +
                        " requested_ms=" + request + " elapsed_ms=" + (Clock.ElapsedMilliseconds - request);
                }
                finally { CloseThreadWaitChainSession(session); }
            }
            catch (Exception) { return "wait_chain_unavailable"; }
        }

        static void MissedThread(Process process)
        {
            if (uiThread == 0) return;
            try
            {
                // Refresh after the message timeout. Never suspend or open the thread stack.
                process.Refresh();
                foreach (ProcessThread t in process.Threads)
                {
                    if (t.Id != uiThread) continue;
                    string state = t.ThreadState == System.Diagnostics.ThreadState.Wait ?
                        "wait_" + t.WaitReason : t.ThreadState.ToString();
                    if (pendingWait == null)
                    {
                        int pid = process.Id;
                        uint thread = uiThread;
                        long request = Clock.ElapsedMilliseconds;
                        pendingWait = Task.Factory.StartNew(() => WaitSnapshot(pid, thread, request));
                    }
                    else Once("wait_chain_busy");
                    Write("miss_ui_cpu_ms=" + (long)t.TotalProcessorTime.TotalMilliseconds + " sample=" + state);
                    break;
                }
            }
            catch (Exception) { Once("miss_thread_unavailable"); }
        }

        static void CheckSiblings(string exe, Process main, string logs)
        {
            foreach (var other in Process.GetProcessesByName(Name))
            using (other)
            {
                if (other.Id == main.Id || other.StartTime < start ||
                    !String.Equals(other.MainModule.FileName, exe, StringComparison.OrdinalIgnoreCase)) continue;
                long created = (long)(other.StartTime - start).TotalMilliseconds;
                Once("same_exe_created_ms=" + created);
                if (logs != null)
                {
                    string marker = Path.Combine(logs, "settings-crash-" + other.Id + ".log");
                    if (File.Exists(marker) && File.GetCreationTime(marker) >= start)
                        Once("settings_worker_marker_for_ms=" + created);
                }
            }
        }

        static bool Exists(string file) { return File.Exists(Path.Combine(Runtime, file)); }

        static void Observe(string exe, string logs)
        {
            string fallback = Path.Combine(Path.GetTempPath(), "DDMonitorCE-startup-logs");
            ReadLog(logs, true);
            ReadLog(fallback, true);
            bool locked = Exists("main-instance.lock");
            Write("lock_before=" + locked + " update_handoff=" + Exists("update-handoff.json"));
            Sample(null);
            Console.WriteLine("正在启动一次，请勿重复打开。看到托盘图标可回这里按 T 标记，按 Esc 提前结束采集。");
            start = DateTime.Now;
            Clock.Start();
            var worker = new Thread(() => Launch(exe)) { IsBackground = true };
            worker.Start();
            Write("launch " + start.ToString("yyyy-MM-dd HH:mm:ss.fff", CultureInfo.InvariantCulture));
            long nextSample = 0, ready = -1, last = 0;
            int checks = 0, missed = 0, streak = 0, longest = 0;
            int later = 0, lateMisses = 0, successes = 0;
            long firstFive = -1, sequenceStart = -1;
            bool seen = false;
            while (Clock.ElapsedMilliseconds < 600000)
            {
                CollectWait();
                long now = Clock.ElapsedMilliseconds;
                if (now - last > 500) Write("observer_gap_ms=" + (now - last));
                last = now;
                if (!Console.IsInputRedirected && Console.KeyAvailable)
                {
                    var key = Console.ReadKey(true).Key;
                    if (key == ConsoleKey.Escape) { Write("observer_stopped"); break; }
                    if (key == ConsoleKey.T) { Once("tray_manual"); Console.WriteLine("已标记托盘。"); }
                }
                if (launchFailed) { Write("launch_failed=" + launchError); break; }
                if (locked != Exists("main-instance.lock"))
                {
                    locked = !locked;
                    Write("lock=" + locked);
                }
                Process p = launched;
                bool sample = now >= nextSample;
                if (p != null)
                {
                    p.Refresh();
                    if (!seen)
                    {
                        seen = true;
                        Write("launch_return_ms=" + launchMs);
                        try { Write("process_created_ms=" + (long)(p.StartTime - start).TotalMilliseconds); }
                        catch (Exception) { Write("creation_time_unavailable"); }
                    }
                    if (p.HasExited) { Write("process_exit=" + p.ExitCode); break; }
                    try
                    {
                        if (ready < 0)
                        {
                            if (MainVisible(p))
                            {
                                ready = Clock.ElapsedMilliseconds;
                                Write("main_responding");
                                Console.WriteLine("主窗口已响应，请直接滚动关注栏。继续从外部观察约 15 秒。");
                            }
                        }
                        else if (now - ready <= 5000 || sample)
                        {
                            bool responding = MainVisible(p);
                            Write("external_check at_ms=" + (now - ready) + " responding=" + responding);
                            if (!responding) MissedThread(p);
                            if (responding)
                            {
                                if (successes++ == 0) sequenceStart = now - ready;
                                if (successes == 5 && firstFive < 0) firstFive = sequenceStart;
                            }
                            else successes = 0;
                            if (now - ready > 5000)
                            {
                                later++;
                                if (!responding) lateMisses++;
                            }
                            if (now - ready <= 5000)
                            {
                                checks++;
                                if (responding) streak = 0;
                                else
                                {
                                    Once("response_missed_after_ready");
                                    missed++;
                                    longest = Math.Max(longest, ++streak);
                                }
                            }
                        }
                    }
                    catch (Exception) { Once("window_sample_unavailable"); }
                    if (sample)
                        try { CheckSiblings(exe, p, logs); }
                        catch (Exception) { Once("sibling_sample_unavailable"); }
                }
                if (sample)
                {
                    try { Sample(p); }
                    catch (Exception) { Once("process_sample_unavailable"); }
                    ReadLog(logs, false);
                    ReadLog(fallback, false);
                    nextSample = now + (ready >= 0 || now < 30000 ? 500 : 2000);
                }
                if (ready >= 0 && now - ready >= 15000)
                {
                    Write("external_window_end elapsed_ms=" + (now - ready));
                    // The first WM_NULL may precede app.exec(). Allow the GUI's
                    // own 15 s summary to flush without sending more messages.
                    long limit = Clock.ElapsedMilliseconds + 2000;
                    while ((pendingWait != null || (inputExpected && !inputReceived))
                        && Clock.ElapsedMilliseconds < limit && !p.HasExited)
                    {
                        Thread.Sleep(100);
                        CollectWait();
                        ReadLog(logs, false);
                        ReadLog(fallback, false);
                    }
                    Write("complete");
                    break;
                }
                Thread.Sleep(150);
            }
            if (Clock.ElapsedMilliseconds >= 600000) Write("observer_timeout");
            ReadLog(logs, false);
            ReadLog(fallback, false);
            if (launched != null && uiThread != 0)
            {
                ReadWatchdog(logs, launched.Id);
                ReadWatchdog(fallback, launched.Id);
            }
            CollectWait();
            if (pendingWait != null) Once("wait_chain_incomplete");
            if (inputExpected && !inputReceived) Once("sidebar_input_incomplete");
            Write("log_events=" + logCount);
            if (ready < 0) Write("main_response_not_observed");
            else Write("after_ready_checks=" + checks + " missed=" + missed + " longest_missed_run=" + longest);
            if (ready >= 0) Write("later_checks=" + later + " missed=" + lateMisses +
                " first_five_start_ms=" + firstFive);
            if (launched != null) launched.Dispose();
        }

        [STAThread]
        static int Main()
        {
            Console.OutputEncoding = Encoding.UTF8;
            Console.InputEncoding = new UTF8Encoding(false);
            try
            {
                Console.WriteLine("DD监控室CE 启动诊断 1.5.4（外部观察，仅本地，不上传）\n请先正常退出监控室，包括托盘。不要以管理员身份运行。\n直接回车选择平时使用的 DD监控室CE.exe，或将该文件拖入此处后回车。");
                string input = Console.ReadLine();
                if (input == null) return 1;
                string exe = input.Trim().Trim('"');
                if (exe.Length == 0)
                using (var dialog = new OpenFileDialog { Filter = "DD监控室CE|DD监控室CE.exe", RestoreDirectory = true })
                {
                    if (dialog.ShowDialog() != DialogResult.OK) return 1;
                    exe = dialog.FileName;
                }
                exe = Path.GetFullPath(exe);
                var dir = Path.GetDirectoryName(exe);
                if (!String.Equals(Path.GetFileName(exe), Name + ".exe", StringComparison.OrdinalIgnoreCase) ||
                    !File.Exists(exe) || !Directory.Exists(Path.Combine(dir, "_internal"))) throw new InvalidDataException();
                var meta = Metadata(Path.Combine(dir, "ddm-build.json"));
                var version = Convert.ToString(meta["version"]);
                if (!Regex.IsMatch(version, @"\A[0-9]{1,4}(\.[0-9]{1,4}){1,3}\z") ||
                    Convert.ToString(meta["platform"]) != "windows-x64") throw new InvalidDataException();
                Console.WriteLine("将运行你选择的 v" + version + " 主程序一次\n" + exe);
                Console.WriteLine("记录启动耗时、数量、负载、窗口响应及本次已有的挂起代码位置。请确认路径可信，输入 1 回车开始，其他输入取消。");
                if (Console.ReadLine() != "1") return 1;
                foreach (var item in Process.GetProcessesByName(Name))
                using (item)
                    if (String.Equals(item.MainModule.FileName, exe, StringComparison.OrdinalIgnoreCase))
                    {
                        Console.WriteLine("该软件仍在运行，本次未启动。请先正常退出后重试。");
                        return 1;
                    }
                var dest = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "DDM-startup-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + ".txt");
                using (report = new StreamWriter(new FileStream(dest, FileMode.CreateNew, FileAccess.Write, FileShare.Read), Encoding.UTF8))
                {
                    report.AutoFlush = true;
                    bool installed = File.Exists(Path.Combine(dir, ".ddm-install.json")) ||
                        File.Exists(Path.Combine(dir, ".ddm-uninstall", "unins000.dat"));
                    Write("startup_probe=1.5.4 version=" + version + " mode=external install_marker=" + installed + " cores=" + Environment.ProcessorCount);
                    string logs = null;
                    try
                    {
                        bool pending;
                        var data = DataFolder(dir, Home, installed, out pending);
                        logs = Path.Combine(data, "logs");
                        Write("separate_data=" + !String.Equals(data, dir, StringComparison.OrdinalIgnoreCase)
                            + " migration_pending=" + pending + " update_result=" + File.Exists(Path.Combine(data, ".ddm-update-result.json")));
                        Write("program_drive=" + new DriveInfo(Path.GetPathRoot(dir)).DriveType +
                            " data_drive=" + new DriveInfo(Path.GetPathRoot(data)).DriveType);
                    }
                    catch (Exception) { Write("data_or_drive_unavailable"); }
                    try { Observe(exe, logs); }
                    catch (Exception ex) { Write("observer_error=" + ex.HResult); }
                }
                Console.WriteLine("采集已结束。只需检查并回传同目录下的 " + Path.GetFileName(dest));
                return 0;
            }
            catch (Exception)
            {
                Console.WriteLine("无法准备采集。请解压到可写目录，选择完整安装版或便携版主程序，并确认监控室已退出。");
                return 1;
            }
            finally { if (!Console.IsInputRedirected) { Console.WriteLine("回车关闭诊断工具。"); Console.ReadLine(); } }
        }
    }
}
