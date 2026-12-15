// Windows Forms tray host. Built locally as a windowless .NET Framework app.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

sealed class GemvisTray : ApplicationContext
{
    readonly NotifyIcon icon = new NotifyIcon();
    readonly ToolStripMenuItem status = new ToolStripMenuItem();
    readonly ToolStripMenuItem open = new ToolStripMenuItem("Gemvis 열기");
    readonly ToolStripMenuItem restart = new ToolStripMenuItem("서버 재시작");
    readonly ToolStripMenuItem stop = new ToolStripMenuItem("서버 종료");
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    readonly ProcessStartInfo command;
    Process child;
    volatile int port;
    bool stopping, restarting, quitting;

    [STAThread]
    static void Main(string[] args)
    {
        bool first;
        using (var mutex = new Mutex(true, @"Local\GemvisTray", out first)) {
            if (!first || args.Length < 2) return;
            Application.EnableVisualStyles();
            Application.Run(new GemvisTray(args));
        }
    }

    GemvisTray(string[] args)
    {
        string exe = args[0] == "wsl.exe" ? Path.Combine(Environment.SystemDirectory, "wsl.exe") : args[0];
        command = new ProcessStartInfo(exe, String.Join(" ", args.Skip(1).Select(s => s.Contains(" ") ? "\"" + s + "\"" : s))) {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true
        };
        status.Enabled = false;
        var menu = new ContextMenuStrip();
        menu.Items.AddRange(new ToolStripItem[] { status, new ToolStripSeparator(), open, restart, stop,
            new ToolStripSeparator(), new ToolStripMenuItem("Gemvis 끝내기", null, (s,e) => CloseTray()) });
        open.Click += (s,e) => OpenBrowser();
        restart.Click += (s,e) => { if (child == null) StartServer(); else StopServer(true); };
        stop.Click += (s,e) => StopServer(false);
        icon.DoubleClick += (s,e) => OpenBrowser();
        icon.ContextMenuStrip = menu;
        string logo = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Gemvis.png");
        icon.Icon = SystemIcons.Application;
        if (File.Exists(logo)) {
            using (var image = Image.FromFile(logo))
            using (var bitmap = new Bitmap(image, 32, 32))
                icon.Icon = Icon.FromHandle(bitmap.GetHicon());
        }
        icon.Visible = true;
        timer.Interval = 500;
        timer.Tick += (s,e) => Tick();
        timer.Start();
        StartServer();
    }

    void UpdateStatus(string text)
    {
        status.Text = icon.Text = "Gemvis · " + text;
        open.Enabled = child != null && port > 0 && !stopping;
        stop.Enabled = child != null && !stopping;
        restart.Enabled = !stopping;
        restart.Text = child == null ? "서버 시작" : "서버 재시작";
    }

    void OpenBrowser()
    {
        if (open.Enabled) Process.Start("http://localhost:" + port + "/");
    }

    void StartServer()
    {
        port = 0;
        var proc = new Process { StartInfo = command };
        proc.OutputDataReceived += (s,e) => {
            int n;
            if (e.Data != null && e.Data.StartsWith("GEMVIS_PORT=")
                && Int32.TryParse(e.Data.Substring(12), out n)) port = n;
        };

        try {
            proc.Start();
            child = proc;
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            UpdateStatus("시작 중");
        } catch (System.ComponentModel.Win32Exception) {
            proc.Dispose();
            UpdateStatus("시작 실패");
        }
    }


    void StopServer(bool again)
    {
        if (child == null || stopping) return;
        restarting = again;
        stopping = true;
        UpdateStatus("저장 후 종료 중");
        try { child.StandardInput.WriteLine("stop"); child.StandardInput.Close(); }
        catch (IOException) { }
    }

    void Tick()
    {
        if (child == null) return;
        if (!child.HasExited) {
            if (port > 0 && !stopping && !open.Enabled) UpdateStatus("실행 중 · " + port);
            return;
        }
        child.Dispose();
        child = null;
        if (quitting) { CloseTray(); return; }
        bool expected = stopping;
        stopping = false;
        if (restarting) { restarting = false; StartServer(); }
        else UpdateStatus(expected ? "서버 꺼짐" : "서버 중단됨");
    }

    void CloseTray()
    {
        quitting = true;
        if (child != null) { StopServer(false); return; }
        timer.Stop();
        icon.Visible = false;
        icon.Dispose();
        ExitThread();
    }
}
