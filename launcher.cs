using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace FactoryAuditLauncher
{
    static class Program
    {
        private static readonly string AppBaseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        private static readonly string LocalDataDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "FactoryAuditQMS"
        );

        private static string GetConfigPathForRead()
        {
            string localCfg = Path.Combine(AppBaseDir, "app_launcher.cfg");
            if (File.Exists(localCfg)) return localCfg;
            return Path.Combine(LocalDataDir, "app_launcher.cfg");
        }

        private static string GetConfigPathForWrite()
        {
            string localCfg = Path.Combine(AppBaseDir, "app_launcher.cfg");
            try
            {
                string testFile = Path.Combine(AppBaseDir, ".write_test_" + Guid.NewGuid().ToString("N"));
                File.WriteAllText(testFile, "ok");
                File.Delete(testFile);
                return localCfg;
            }
            catch
            {
                Directory.CreateDirectory(LocalDataDir);
                return Path.Combine(LocalDataDir, "app_launcher.cfg");
            }
        }

        private static Dictionary<string, string> LoadConfig()
        {
            var cfg = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
            {
                { "mode", "local" },
                { "server_url", "http://127.0.0.1:8501" },
                { "local_port", "8501" },
                { "remember", "0" }
            };
            string path = GetConfigPathForRead();
            if (!File.Exists(path)) return cfg;
            try
            {
                foreach (string rawLine in File.ReadAllLines(path, Encoding.UTF8))
                {
                    string line = rawLine.Trim();
                    if (string.IsNullOrEmpty(line) || line.StartsWith("#")) continue;
                    int eq = line.IndexOf('=');
                    if (eq <= 0) continue;
                    string k = line.Substring(0, eq).Trim();
                    string v = line.Substring(eq + 1).Trim();
                    cfg[k] = v;
                }
            }
            catch { }
            return cfg;
        }

        private static void SaveConfig(Dictionary<string, string> cfg)
        {
            string path = GetConfigPathForWrite();
            var sb = new StringBuilder();
            sb.AppendLine("# AuditSystem Launcher Configuration");
            foreach (var kv in cfg)
            {
                sb.AppendLine(kv.Key + "=" + (kv.Value ?? ""));
            }
            File.WriteAllText(path, sb.ToString(), Encoding.UTF8);
        }

        private static bool HasLocalRuntime(out string pythonExe, out string appPy)
        {
            appPy = Path.Combine(AppBaseDir, "app.py");
            pythonExe = Path.Combine(AppBaseDir, "WPy64-313180", "python", "python.exe");
            if (!File.Exists(appPy)) return false;
            if (File.Exists(pythonExe)) return true;

            string[] localCands = new[]
            {
                Path.Combine(AppBaseDir, ".venv", "Scripts", "python.exe"),
                Path.Combine(AppBaseDir, "venv", "Scripts", "python.exe")
            };
            foreach (string c in localCands)
            {
                if (File.Exists(c))
                {
                    pythonExe = c;
                    return true;
                }
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(';'))
            {
                string d = dir.Trim().Trim('"');
                if (string.IsNullOrEmpty(d)) continue;
                string cand = Path.Combine(d, "python.exe");
                if (File.Exists(cand))
                {
                    pythonExe = cand;
                    return true;
                }
            }
            return false;
        }

        private static string NormalizeUrl(string rawUrl)
        {
            string u = (rawUrl ?? "").Trim().TrimEnd('/');
            if (string.IsNullOrEmpty(u)) return "http://127.0.0.1:8501";
            if (!u.StartsWith("http://", StringComparison.OrdinalIgnoreCase) &&
                !u.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                u = "http://" + u;
            }
            return u;
        }

        private static bool CheckHealth(string baseUrl, int timeoutMs)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(baseUrl.TrimEnd('/') + "/_stcore/health");
                req.Method = "GET";
                req.Timeout = timeoutMs;
                req.ReadWriteTimeout = timeoutMs;
                using (var resp = (HttpWebResponse)req.GetResponse())
                using (var sr = new StreamReader(resp.GetResponseStream()))
                {
                    string body = (sr.ReadToEnd() ?? "").Trim();
                    return resp.StatusCode == HttpStatusCode.OK &&
                           body.IndexOf("ok", StringComparison.OrdinalIgnoreCase) >= 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool IsPortInUse(int port)
        {
            try
            {
                var listener = new TcpListener(IPAddress.Loopback, port);
                listener.Start();
                listener.Stop();
                return false;
            }
            catch
            {
                return true;
            }
        }

        private static int FindAvailablePort(int preferredPort)
        {
            for (int p = preferredPort; p < preferredPort + 50; p++)
            {
                if (!IsPortInUse(p)) return p;
            }
            return preferredPort;
        }

        private static string FindAppBrowserExe()
        {
            string[] candidates = new[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Google", "Chrome", "Application", "chrome.exe")
            };
            foreach (string c in candidates)
            {
                if (File.Exists(c)) return c;
            }
            return null;
        }

        private static void CreateDesktopShortcuts()
        {
            string exePath = Application.ExecutablePath;
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string icoPath = Path.Combine(AppBaseDir, "logos", "app_icon.ico");
            string iconLoc = File.Exists(icoPath) ? icoPath : exePath;

            string psScript =
                "$ws = New-Object -ComObject WScript.Shell\r\n" +
                "$s1 = $ws.CreateShortcut('" + Path.Combine(desktop, "منصة المراجعة الداخلية QMS.lnk").Replace("'", "''") + "')\r\n" +
                "$s1.TargetPath = '" + exePath.Replace("'", "''") + "'\r\n" +
                "$s1.WorkingDirectory = '" + AppBaseDir.Replace("'", "''") + "'\r\n" +
                "$s1.IconLocation = '" + iconLoc.Replace("'", "''") + "'\r\n" +
                "$s1.Description = 'نظام إدارة المراجعات الداخلية والجودة ISO 19011'\r\n" +
                "$s1.Save()\r\n" +
                "$s2 = $ws.CreateShortcut('" + Path.Combine(desktop, "إعدادات اتصال المراجعة.lnk").Replace("'", "''") + "')\r\n" +
                "$s2.TargetPath = '" + exePath.Replace("'", "''") + "'\r\n" +
                "$s2.Arguments = '--setup'\r\n" +
                "$s2.WorkingDirectory = '" + AppBaseDir.Replace("'", "''") + "'\r\n" +
                "$s2.IconLocation = '" + iconLoc.Replace("'", "''") + "'\r\n" +
                "$s2.Description = 'تبديل وضع التشغيل (محلي / سيرفر شبكة)'\r\n" +
                "$s2.Save()\r\n";

            string encoded = Convert.ToBase64String(Encoding.Unicode.GetBytes(psScript));
            var psi = new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = "-NoProfile -ExecutionPolicy Bypass -EncodedCommand " + encoded,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (var p = Process.Start(psi))
            {
                if (p != null) p.WaitForExit(8000);
            }
        }

        private static void KillProcessTree(int pid)
        {
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "taskkill.exe",
                    Arguments = "/PID " + pid + " /T /F",
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(4000);
                }
            }
            catch { }
        }

        private static int LaunchWindowAndWait(string url)
        {
            string browserExe = FindAppBrowserExe();
            if (!string.IsNullOrEmpty(browserExe))
            {
                string profileDir = Path.Combine(LocalDataDir, "WebProfile");
                Directory.CreateDirectory(profileDir);
                var psi = new ProcessStartInfo
                {
                    FileName = browserExe,
                    Arguments = string.Format(
                        "--app=\"{0}\" --user-data-dir=\"{1}\" --window-size=1366,860 --no-first-run --disable-features=TranslateUI",
                        url,
                        profileDir
                    ),
                    UseShellExecute = false
                };
                using (var proc = Process.Start(psi))
                {
                    if (proc != null)
                    {
                        proc.WaitForExit();
                        return 0;
                    }
                }
            }

            Process.Start(new ProcessStartInfo { FileName = url, UseShellExecute = true });
            return 0;
        }

        private static void RunLocalMode(Dictionary<string, string> cfg)
        {
            string pythonExe, appPy;
            if (!HasLocalRuntime(out pythonExe, out appPy))
            {
                MessageBox.Show(
                    "لم يتم العثور على ملفات التشغيل المحلي (WPy64-313180 و app.py) في نفس مجلد البرنامج.\n\n" +
                    "يمكنك نسخ مجلد البرنامج بالكامل للتشغيل المحلي، أو اختيار (وضع الشبكة Client) للاتصال بسيرفر الشركة.",
                    "منصة المراجعة الداخلية QMS",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button1,
                    MessageBoxOptions.RtlReading | MessageBoxOptions.RightAlign
                );
                return;
            }

            int prefPort = 8501;
            int.TryParse(cfg.ContainsKey("local_port") ? cfg["local_port"] : "8501", out prefPort);
            if (prefPort < 1024 || prefPort > 65000) prefPort = 8501;

            string existingUrl = "http://127.0.0.1:" + prefPort;
            if (CheckHealth(existingUrl, 1200))
            {
                LaunchWindowAndWait(existingUrl);
                return;
            }

            int port = FindAvailablePort(prefPort);
            string targetUrl = "http://127.0.0.1:" + port;
            string logsDir = Path.Combine(AppBaseDir, "logs");
            try { Directory.CreateDirectory(logsDir); } catch { logsDir = LocalDataDir; Directory.CreateDirectory(logsDir); }
            string srvLog = Path.Combine(logsDir, "launcher_server.log");

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = string.Format(
                    "-m streamlit run \"{0}\" --server.address 127.0.0.1 --server.port {1} --server.headless true --browser.gatherUsageStats false",
                    appPy,
                    port
                ),
                WorkingDirectory = AppBaseDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

            Process serverProc = null;
            StreamWriter logWriter = null;
            try
            {
                logWriter = new StreamWriter(srvLog, false, Encoding.UTF8) { AutoFlush = true };
                serverProc = new Process { StartInfo = psi };
                serverProc.OutputDataReceived += (s, e) => { if (e.Data != null) try { logWriter.WriteLine(e.Data); } catch { } };
                serverProc.ErrorDataReceived += (s, e) => { if (e.Data != null) try { logWriter.WriteLine(e.Data); } catch { } };
                serverProc.Start();
                serverProc.BeginOutputReadLine();
                serverProc.BeginErrorReadLine();

                bool ready = false;
                using (var splash = new SplashForm())
                {
                    splash.Show();
                    Application.DoEvents();
                    var sw = Stopwatch.StartNew();
                    while (sw.ElapsedMilliseconds < 45000)
                    {
                        if (serverProc.HasExited) break;
                        if (CheckHealth(targetUrl, 800))
                        {
                            ready = true;
                            break;
                        }
                        Application.DoEvents();
                        Thread.Sleep(250);
                    }
                    splash.Close();
                }

                if (!ready)
                {
                    MessageBox.Show(
                        "تعذر بدء تشغيل الخادم المحلي خلال المهلة المحددة.\nراجع ملف السجل: " + srvLog,
                        "خطأ في التشغيل المحلي",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error,
                        MessageBoxDefaultButton.Button1,
                        MessageBoxOptions.RtlReading | MessageBoxOptions.RightAlign
                    );
                    return;
                }

                LaunchWindowAndWait(targetUrl);
            }
            finally
            {
                if (serverProc != null)
                {
                    try
                    {
                        if (!serverProc.HasExited) KillProcessTree(serverProc.Id);
                    }
                    catch { }
                    serverProc.Dispose();
                }
                if (logWriter != null)
                {
                    try { logWriter.Dispose(); } catch { }
                }
            }
        }

        private static void RunClientMode(Dictionary<string, string> cfg)
        {
            string url = NormalizeUrl(cfg.ContainsKey("server_url") ? cfg["server_url"] : "");
            bool ok = false;
            using (var splash = new SplashForm("جاري الاتصال بسيرفر الشركة المركزي..."))
            {
                splash.Show();
                Application.DoEvents();
                ok = CheckHealth(url, 4000);
                splash.Close();
            }

            if (!ok)
            {
                var res = MessageBox.Show(
                    "تعذر الوصول إلى السيرفر على العنوان:\n" + url + "\n\nهل تريد فتح شاشة الإعدادات لتعديل العنوان أو التبديل للوضع المحلي؟",
                    "تعذر الاتصال بالسيرفر",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button1,
                    MessageBoxOptions.RtlReading | MessageBoxOptions.RightAlign
                );
                if (res == DialogResult.Yes)
                {
                    using (var dlg = new SetupForm(cfg))
                    {
                        if (dlg.ShowDialog() == DialogResult.OK)
                        {
                            SaveConfig(cfg);
                            RunConfiguredMode(cfg);
                        }
                    }
                }
                return;
            }

            LaunchWindowAndWait(url);
        }

        private static void RunConfiguredMode(Dictionary<string, string> cfg)
        {
            string mode = (cfg.ContainsKey("mode") ? cfg["mode"] : "local").ToLowerInvariant();
            if (mode == "client") RunClientMode(cfg);
            else RunLocalMode(cfg);
        }

        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            var cfg = LoadConfig();
            bool forceSetup = (Control.ModifierKeys & Keys.Shift) == Keys.Shift;
            string cliMode = null;

            foreach (string a in args)
            {
                if (a.Equals("--setup", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("--settings", StringComparison.OrdinalIgnoreCase))
                {
                    forceSetup = true;
                }
                else if (a.Equals("--mode=local", StringComparison.OrdinalIgnoreCase))
                {
                    cliMode = "local";
                }
                else if (a.Equals("--mode=client", StringComparison.OrdinalIgnoreCase))
                {
                    cliMode = "client";
                }
            }

            if (!string.IsNullOrEmpty(cliMode))
            {
                cfg["mode"] = cliMode;
                RunConfiguredMode(cfg);
                return;
            }

            bool remember = cfg.ContainsKey("remember") && cfg["remember"] == "1";
            if (!forceSetup && remember)
            {
                RunConfiguredMode(cfg);
                return;
            }

            using (var dlg = new SetupForm(cfg))
            {
                if (dlg.ShowDialog() == DialogResult.OK)
                {
                    SaveConfig(cfg);
                    RunConfiguredMode(cfg);
                }
            }
        }

        private class SplashForm : Form
        {
            public SplashForm(string message = "جاري تشغيل منصة المراجعة الداخلية والجودة...")
            {
                FormBorderStyle = FormBorderStyle.None;
                StartPosition = FormStartPosition.CenterScreen;
                Size = new Size(440, 145);
                BackColor = Color.FromArgb(24, 59, 99);
                RightToLeft = RightToLeft.Yes;
                RightToLeftLayout = true;

                var pnl = new Panel { Dock = DockStyle.Fill, Padding = new Padding(22) };
                var lblTitle = new Label
                {
                    Text = "منصة المراجعة الداخلية — ISO 19011",
                    ForeColor = Color.White,
                    Font = new Font("Segoe UI", 13F, FontStyle.Bold),
                    Dock = DockStyle.Top,
                    Height = 36,
                    TextAlign = ContentAlignment.MiddleCenter
                };
                var lblMsg = new Label
                {
                    Text = message,
                    ForeColor = Color.FromArgb(203, 213, 225),
                    Font = new Font("Segoe UI", 10F, FontStyle.Regular),
                    Dock = DockStyle.Top,
                    Height = 34,
                    TextAlign = ContentAlignment.MiddleCenter
                };
                var bar = new ProgressBar
                {
                    Style = ProgressBarStyle.Marquee,
                    MarqueeAnimationSpeed = 28,
                    Dock = DockStyle.Bottom,
                    Height = 14
                };
                pnl.Controls.Add(lblMsg);
                pnl.Controls.Add(lblTitle);
                pnl.Controls.Add(bar);
                Controls.Add(pnl);
            }
        }

        private class SetupForm : Form
        {
            private readonly Dictionary<string, string> _cfg;
            private RadioButton _rbLocal;
            private RadioButton _rbClient;
            private TextBox _txtServer;
            private Button _btnTest;
            private CheckBox _chkRemember;
            private Label _lblStatus;

            public SetupForm(Dictionary<string, string> cfg)
            {
                _cfg = cfg;
                Text = "تشغيل منصة المراجعة الداخلية — QMS";
                FormBorderStyle = FormBorderStyle.FixedDialog;
                MaximizeBox = false;
                MinimizeBox = true;
                StartPosition = FormStartPosition.CenterScreen;
                Size = new Size(540, 415);
                BackColor = Color.FromArgb(248, 250, 252);
                RightToLeft = RightToLeft.Yes;
                RightToLeftLayout = true;

                string icoPath = Path.Combine(AppBaseDir, "logos", "app_icon.ico");
                if (File.Exists(icoPath))
                {
                    try { Icon = new Icon(icoPath); } catch { }
                }

                var header = new Panel
                {
                    Dock = DockStyle.Top,
                    Height = 76,
                    BackColor = Color.FromArgb(24, 59, 99),
                    Padding = new Padding(18, 12, 18, 10)
                };
                var lblH1 = new Label
                {
                    Text = "منصة المراجعة الداخلية ونظام إدارة الجودة",
                    ForeColor = Color.White,
                    Font = new Font("Segoe UI", 13F, FontStyle.Bold),
                    Dock = DockStyle.Top,
                    Height = 30
                };
                var lblH2 = new Label
                {
                    Text = "اختر وضع التشغيل المناسب لهذا الجهاز (محلي مستقل أو متصل بسيرفر الشبكة)",
                    ForeColor = Color.FromArgb(191, 219, 254),
                    Font = new Font("Segoe UI", 9.5F),
                    Dock = DockStyle.Top,
                    Height = 24
                };
                header.Controls.Add(lblH2);
                header.Controls.Add(lblH1);
                Controls.Add(header);

                string py, ap;
                bool hasLocal = HasLocalRuntime(out py, out ap);

                _rbLocal = new RadioButton
                {
                    Text = "الوضع المحلي (Standalone) — التشغيل على هذا الجهاز وقاعدة بياناته المحلية",
                    Font = new Font("Segoe UI", 10F, FontStyle.Bold),
                    Location = new Point(22, 95),
                    Size = new Size(480, 28),
                    Enabled = hasLocal
                };

                var lblLocalNote = new Label
                {
                    Text = hasLocal
                        ? "يشغّل النظام في الخلفية ويفتح نافذة برنامج مستقلة (ولو مفيش قاعدة بيانات ينشئ واحدة جديدة تلقائياً)."
                        : "غير متاح في هذا المجلد (ملفات التشغيل المحلي غير منسوخة — استخدم وضع الشبكة بالأسفل).",
                    ForeColor = hasLocal ? Color.FromArgb(71, 85, 105) : Color.FromArgb(185, 28, 28),
                    Font = new Font("Segoe UI", 8.5F),
                    Location = new Point(42, 123),
                    Size = new Size(460, 34)
                };

                _rbClient = new RadioButton
                {
                    Text = "وضع الشبكة (Client) — الاتصال بسيرفر الشركة المركزي للمصانع",
                    Font = new Font("Segoe UI", 10F, FontStyle.Bold),
                    Location = new Point(22, 165),
                    Size = new Size(480, 28)
                };

                var lblUrl = new Label
                {
                    Text = "عنوان السيرفر (IP أو اسم الجهاز والمنفذ):",
                    Font = new Font("Segoe UI", 9F),
                    Location = new Point(42, 198),
                    Size = new Size(250, 22)
                };

                _txtServer = new TextBox
                {
                    Text = _cfg.ContainsKey("server_url") ? _cfg["server_url"] : "http://192.168.1.10:8501",
                    Font = new Font("Consolas", 10F),
                    Location = new Point(145, 222),
                    Size = new Size(345, 28),
                    RightToLeft = RightToLeft.No
                };

                _btnTest = new Button
                {
                    Text = "فحص الاتصال",
                    Font = new Font("Segoe UI", 9F),
                    Location = new Point(42, 221),
                    Size = new Size(95, 29),
                    BackColor = Color.White
                };
                _btnTest.Click += (s, e) =>
                {
                    string u = NormalizeUrl(_txtServer.Text);
                    _txtServer.Text = u;
                    if (CheckHealth(u, 3000))
                    {
                        _lblStatus.ForeColor = Color.FromArgb(21, 128, 61);
                        _lblStatus.Text = "✅ السيرفر متصل وجاهز على: " + u;
                    }
                    else
                    {
                        _lblStatus.ForeColor = Color.FromArgb(185, 28, 28);
                        _lblStatus.Text = "❌ تعذر الوصول إلى السيرفر: " + u;
                    }
                };

                _lblStatus = new Label
                {
                    Text = "",
                    Font = new Font("Segoe UI", 8.5F, FontStyle.Bold),
                    Location = new Point(42, 256),
                    Size = new Size(450, 22)
                };

                _chkRemember = new CheckBox
                {
                    Text = "حفظ الاختيار والتشغيل تلقائياً في المرات القادمة (استخدم اختصار الإعدادات للتبديل)",
                    Font = new Font("Segoe UI", 9F),
                    Location = new Point(22, 286),
                    Size = new Size(480, 24),
                    Checked = _cfg.ContainsKey("remember") && _cfg["remember"] == "1"
                };

                var btnShortcut = new Button
                {
                    Text = "تثبيت اختصار على سطح المكتب",
                    Font = new Font("Segoe UI", 9F),
                    Location = new Point(22, 326),
                    Size = new Size(210, 36),
                    BackColor = Color.White
                };
                btnShortcut.Click += (s, e) =>
                {
                    CreateDesktopShortcuts();
                    _lblStatus.ForeColor = Color.FromArgb(21, 128, 61);
                    _lblStatus.Text = "✅ تم إنشاء اختصارات البرنامج والإعدادات على سطح المكتب.";
                };

                var btnStart = new Button
                {
                    Text = "تشغيل البرنامج الآن",
                    Font = new Font("Segoe UI", 10F, FontStyle.Bold),
                    Location = new Point(265, 326),
                    Size = new Size(235, 36),
                    BackColor = Color.FromArgb(24, 59, 99),
                    ForeColor = Color.White,
                    FlatStyle = FlatStyle.Flat
                };
                btnStart.Click += (s, e) =>
                {
                    _cfg["mode"] = _rbClient.Checked ? "client" : "local";
                    _cfg["server_url"] = NormalizeUrl(_txtServer.Text);
                    _cfg["remember"] = _chkRemember.Checked ? "1" : "0";
                    DialogResult = DialogResult.OK;
                    Close();
                };

                string curMode = (_cfg.ContainsKey("mode") ? _cfg["mode"] : "local").ToLowerInvariant();
                if (!hasLocal || curMode == "client") _rbClient.Checked = true;
                else _rbLocal.Checked = true;

                EventHandler toggleInputs = (s, e) =>
                {
                    _txtServer.Enabled = _rbClient.Checked;
                    _btnTest.Enabled = _rbClient.Checked;
                };
                _rbLocal.CheckedChanged += toggleInputs;
                _rbClient.CheckedChanged += toggleInputs;
                toggleInputs(null, EventArgs.Empty);

                Controls.AddRange(new Control[]
                {
                    _rbLocal, lblLocalNote, _rbClient, lblUrl, _txtServer, _btnTest,
                    _lblStatus, _chkRemember, btnShortcut, btnStart
                });
                AcceptButton = btnStart;
            }
        }
    }
}
