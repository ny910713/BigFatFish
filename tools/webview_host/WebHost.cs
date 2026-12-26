using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Collections;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace BigFatFish.WebHost
{
    internal sealed class ShadowForm : Form
    {
        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ClassStyle |= 0x00020000; // CS_DROPSHADOW
                return cp;
            }
        }
    }

    internal sealed class NoActivateForm : Form
    {
        protected override bool ShowWithoutActivation
        {
            get { return true; }
        }
    }

    internal sealed class NoActivateShadowForm : Form
    {
        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ClassStyle |= 0x00020000; // CS_DROPSHADOW
                return cp;
            }
        }

        protected override bool ShowWithoutActivation
        {
            get { return true; }
        }
    }

    internal sealed class Entry
    {
        public string Id;
        public Form Form;
        public WebView2 View;
        public bool CloseOnBlur;
        public bool Frameless;
        public bool Transparent;
        public bool ClosedSent;
        public bool DynamicRegion;
        public bool ActivateOnShow = true;
        public bool DragLocked;
        public bool HideFromCapture;
        public Icon OwnedIcon;
        public System.Windows.Forms.Timer ResizeTimer;
        public Rectangle ResizeStartBounds;
        public Point ResizeStartCursor;
        public string ResizeEdge = "";
    }

    internal static class Program
    {
        private const int WM_NCLBUTTONDOWN = 0xA1;
        private const int HTCAPTION = 0x2;
        private const int HTLEFT = 0xA;
        private const int HTRIGHT = 0xB;
        private const int HTTOP = 0xC;
        private const int HTTOPLEFT = 0xD;
        private const int HTTOPRIGHT = 0xE;
        private const int HTBOTTOM = 0xF;
        private const int HTBOTTOMLEFT = 0x10;
        private const int HTBOTTOMRIGHT = 0x11;

        [DllImport("user32.dll")]
        private static extern bool ReleaseCapture();

        [DllImport("user32.dll")]
        private static extern IntPtr SendMessage(IntPtr hWnd, int msg, int wParam, int lParam);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint dwAffinity);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter,
                                                int X, int Y, int cx, int cy, uint uFlags);

        private static readonly IntPtr HWND_BOTTOM = new IntPtr(1);
        private static readonly IntPtr HWND_TOPMOST = new IntPtr(-1);
        private static readonly IntPtr HWND_NOTOPMOST = new IntPtr(-2);
        private const uint SWP_NOSIZE = 0x0001;
        private const uint SWP_NOMOVE = 0x0002;
        private const uint SWP_NOACTIVATE = 0x0010;
        private const uint SWP_NOOWNERZORDER = 0x0200;


        private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
        private static readonly object OutLock = new object();
        private static readonly object WindowsLock = new object();
        private static readonly Dictionary<string, Entry> Windows = new Dictionary<string, Entry>();
        private static Form dispatcher;
        private static string userDataFolder;
        private static CoreWebView2Environment environment;
        private static int uiThreadId;

        [STAThread]
        private static int Main(string[] args)
        {
            Console.OutputEncoding = new UTF8Encoding(false);
            Console.InputEncoding = new UTF8Encoding(false);
            userDataFolder = Path.Combine(Path.GetTempPath(), "BigFatFishWebView2");
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--user-data-dir" && i + 1 < args.Length)
                    userDataFolder = args[i + 1];
            }
            try { Directory.CreateDirectory(userDataFolder); } catch { }

            // Always run WebView2 on an explicitly created STA thread.  The
            // process entry-point attribute is not sufficient in every launch
            // context (it can leave WebView2 reporting RPC_E_CHANGED_MODE).
            Thread ui = new Thread(UiMain);
            ui.SetApartmentState(ApartmentState.STA);
            ui.IsBackground = false;
            ui.Start();
            ui.Join();
            return 0;
        }

        private static void UiMain()
        {
            uiThreadId = Thread.CurrentThread.ManagedThreadId;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            dispatcher = new Form();
            dispatcher.ShowInTaskbar = false;
            dispatcher.FormBorderStyle = FormBorderStyle.None;
            dispatcher.Size = new Size(1, 1);
            dispatcher.Opacity = 0;
            dispatcher.StartPosition = FormStartPosition.Manual;
            dispatcher.Location = new Point(-32000, -32000);
            dispatcher.CreateControl();
            // Force the hidden dispatcher's window handle so cross-thread
            // BeginInvoke works before the first real window is opened.
            IntPtr dispatcherHandle = dispatcher.Handle;

            Thread reader = new Thread(ReadLoop);
            reader.IsBackground = true;
            reader.Start();

            Application.ThreadException += (s, e) => Emit(new Dictionary<string, object>
            {
                { "event", "error" }, { "message", e.Exception.ToString() }
            });
            AppDomain.CurrentDomain.UnhandledException += (s, e) => Emit(new Dictionary<string, object>
            {
                { "event", "error" }, { "message", e.ExceptionObject.ToString() }
            });

            Emit(new Dictionary<string, object> { { "event", "ready" } });
            Application.Run(new ApplicationContext(dispatcher));
        }

        private static void ReadLoop()
        {
            string line;
            while ((line = Console.In.ReadLine()) != null)
            {
                if (line.Trim().Length == 0) continue;
                try
                {
                    Dictionary<string, object> cmd =
                        Json.Deserialize<Dictionary<string, object>>(line);
                    Ui(delegate { HandleCommand(cmd); });
                }
                catch (Exception ex)
                {
                    Emit(new Dictionary<string, object>
                    {
                        { "event", "error" }, { "message", ex.ToString() }
                    });
                }
            }
            Ui(delegate { Application.Exit(); });
        }

        private static void Ui(Action action)
        {
            try
            {
                if (dispatcher == null || dispatcher.IsDisposed) return;
                if (Thread.CurrentThread.ManagedThreadId != uiThreadId)
                    dispatcher.BeginInvoke(action);
                else action();
            }
            catch (Exception ex)
            {
                Emit(new Dictionary<string, object>
                {
                    { "event", "error" }, { "message", ex.ToString() }
                });
            }
        }

        private static void Emit(Dictionary<string, object> payload)
        {
            string text = Json.Serialize(payload);
            lock (OutLock)
            {
                try
                {
                    Console.Out.WriteLine(text);
                    Console.Out.Flush();
                }
                catch { }
            }
        }

        private static string S(Dictionary<string, object> d, string key, string fallback)
        {
            object value;
            if (d.TryGetValue(key, out value) && value != null)
                return Convert.ToString(value);
            return fallback;
        }

        private static int I(Dictionary<string, object> d, string key, int fallback)
        {
            object value;
            if (d.TryGetValue(key, out value) && value != null)
            {
                try { return Convert.ToInt32(value); } catch { }
            }
            return fallback;
        }

        private static float F(Dictionary<string, object> d, string key,
                               float fallback = 0f)
        {
            object value;
            if (d.TryGetValue(key, out value) && value != null)
            {
                try { return Convert.ToSingle(value); } catch { }
            }
            return fallback;
        }

        private static bool B(Dictionary<string, object> d, string key, bool fallback)
        {
            object value;
            if (d.TryGetValue(key, out value) && value != null)
            {
                try { return Convert.ToBoolean(value); } catch { }
            }
            return fallback;
        }

        private static Entry Find(string id)
        {
            lock (WindowsLock)
            {
                Entry entry;
                if (id != null && Windows.TryGetValue(id, out entry)) return entry;
            }
            return null;
        }

        private static void HandleCommand(Dictionary<string, object> cmd)
        {
            string command = S(cmd, "cmd", "");
            string id = S(cmd, "id", "");
            Entry entry = Find(id);
            if (command == "open")
            {
                OpenWindow(cmd);
            }
            else if (command == "prewarm")
            {
                Prewarm();
            }
            else if (command == "close")
            {
                if (entry != null) entry.Form.Close();
            }
            else if (command == "focus")
            {
                if (entry != null && entry.Form.Visible)
                {
                    // "Open" on an already-open window calls focus.  A
                    // minimized window is still Visible, but Activate() alone
                    // does not restore it, so the window could never be
                    // brought back from the taskbar.
                    if (entry.Form.WindowState == FormWindowState.Minimized)
                        entry.Form.WindowState = FormWindowState.Normal;
                    entry.Form.Activate();
                    entry.Form.BringToFront();
                }
            }
            else if (command == "window")
            {
                if (entry != null) HandleWindow(entry, cmd);
            }
            else if (command == "post")
            {
                if (entry != null && entry.View != null && entry.View.CoreWebView2 != null)
                {
                    object payloadObj;
                    cmd.TryGetValue("payload", out payloadObj);
                    entry.View.CoreWebView2.PostWebMessageAsJson(Json.Serialize(payloadObj));
                }
            }
            else if (command == "eval")
            {
                if (entry != null && entry.View != null && entry.View.CoreWebView2 != null)
                    entry.View.CoreWebView2.ExecuteScriptAsync(S(cmd, "script", ""));
            }
            else if (command == "capture")
            {
                if (entry != null) Capture(entry, S(cmd, "path", ""));
            }
            else if (command == "quit")
            {
                Application.Exit();
            }
        }

        private static async void Capture(Entry entry, string path)
        {
            try
            {
                if (path.Length == 0 || entry.View == null || entry.View.CoreWebView2 == null)
                    return;
                string folder = Path.GetDirectoryName(path);
                if (!string.IsNullOrEmpty(folder)) Directory.CreateDirectory(folder);
                using (FileStream stream = new FileStream(path, FileMode.Create,
                                                           FileAccess.Write))
                {
                    await entry.View.CoreWebView2.CapturePreviewAsync(
                        CoreWebView2CapturePreviewImageFormat.Png, stream);
                }
                Emit(new Dictionary<string, object>
                {
                    { "event", "captured" }, { "id", entry.Id }, { "path", path }
                });
            }
            catch (Exception ex)
            {
                Emit(new Dictionary<string, object>
                {
                    { "event", "error" }, { "id", entry.Id }, { "message", ex.ToString() }
                });
            }
        }

        private static void HandleWindow(Entry entry, Dictionary<string, object> cmd)
        {
            string op = S(cmd, "op", "");
            try
            {
                if (op == "drag")
                {
                    if (entry.DragLocked) return;
                    ReleaseCapture();
                    SendMessage(entry.Form.Handle, WM_NCLBUTTONDOWN, HTCAPTION, 0);
                }
                else if (op == "resizeStart")
                {
                    BeginResize(entry, S(cmd, "edge", ""));
                }
                else if (op == "dragLock")
                {
                    entry.DragLocked = B(cmd, "value", false);
                }
                else if (op == "minimize")
                {
                    entry.Form.WindowState = FormWindowState.Minimized;
                }
                else if (op == "close")
                {
                    entry.Form.Close();
                }
                else if (op == "move")
                {
                    entry.Form.Location = new Point(I(cmd, "x", entry.Form.Left),
                                                   I(cmd, "y", entry.Form.Top));
                }
                else if (op == "resize")
                {
                    entry.Form.Size = new Size(I(cmd, "w", entry.Form.Width),
                                               I(cmd, "h", entry.Form.Height));
                    if (entry.Frameless && !entry.DynamicRegion)
                        ApplyRoundedRegion(entry.Form);
                }
                else if (op == "hide")
                {
                    entry.Form.Hide();
                }
                else if (op == "show")
                {
                    entry.Form.Show();
                    if (entry.Form.WindowState == FormWindowState.Minimized)
                        entry.Form.WindowState = FormWindowState.Normal;
                    if (entry.ActivateOnShow && B(cmd, "activate", true))
                        entry.Form.Activate();
                }
                else if (op == "topmost")
                {
                    entry.Form.TopMost = B(cmd, "value", false);
                }
                else if (op == "layer")
                {
                    // Used by windows that must follow another application's
                    // foreground state.  Unlike Form.TopMost, SetWindowPos
                    // with SWP_NOACTIVATE never pulls keyboard focus away
                    // from the WeChat window when the reply panel returns.
                    uint flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                                 | SWP_NOOWNERZORDER;
                    if (S(cmd, "value", "back") == "front")
                    {
                        SetWindowPos(entry.Form.Handle, HWND_TOPMOST,
                                     0, 0, 0, 0, flags);
                    }
                    else
                    {
                        // HWND_NOTOPMOST drops the topmost band; HWND_BOTTOM
                        // then makes sure it really is behind the foreground
                        // application instead of at the top of the normal band.
                        SetWindowPos(entry.Form.Handle, HWND_NOTOPMOST,
                                     0, 0, 0, 0, flags);
                        SetWindowPos(entry.Form.Handle, HWND_BOTTOM,
                                     0, 0, 0, 0, flags);
                    }
                }
                else if (op == "region")
                {
                    ApplyRegionMessage(entry.Form, cmd);
                }
                else if (op == "capture")
                {
                    entry.HideFromCapture = B(cmd, "value", false);
                    ApplyCaptureHidden(entry);
                }
            }
            catch (Exception ex)
            {
                Emit(new Dictionary<string, object>
                {
                    { "event", "error" }, { "id", entry.Id },
                    { "message", ex.ToString() }
                });
            }
        }

        private static string NormalizeEdge(string edge)
        {
            string value = (edge ?? "").ToLowerInvariant();
            if (value == "n" || value == "s" || value == "e" || value == "w"
                || value == "nw" || value == "ne" || value == "sw" || value == "se")
                return value;
            return "";
        }

        private static void StopResize(Entry entry)
        {
            if (entry == null) return;
            if (entry.ResizeTimer != null)
            {
                try
                {
                    entry.ResizeTimer.Stop();
                    entry.ResizeTimer.Dispose();
                }
                catch { }
                entry.ResizeTimer = null;
            }
            entry.ResizeEdge = "";
        }

        private static void EmitBounds(Entry entry)
        {
            try
            {
                if (entry == null || entry.Form == null || entry.Form.IsDisposed) return;
                Emit(new Dictionary<string, object>
                {
                    { "event", "bounds" }, { "id", entry.Id },
                    { "x", entry.Form.Left }, { "y", entry.Form.Top },
                    { "w", entry.Form.ClientSize.Width },
                    { "h", entry.Form.ClientSize.Height }
                });
            }
            catch { }
        }

        // Borderless WinForms windows don't reliably enter the native sizing
        // loop through WM_NCLBUTTONDOWN, so resize from the cursor position
        // with a short UI-thread timer while the left button is held.
        private static void BeginResize(Entry entry, string edge)
        {
            if (entry == null || entry.Form == null || entry.Form.IsDisposed) return;
            StopResize(entry);
            if (entry.Form.WindowState != FormWindowState.Normal) return;
            string normalized = NormalizeEdge(edge);
            if (normalized.Length == 0) return;
            entry.ResizeEdge = normalized;
            entry.ResizeStartBounds = entry.Form.Bounds;
            entry.ResizeStartCursor = Cursor.Position;
            System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
            timer.Interval = 15;
            entry.ResizeTimer = timer;
            timer.Tick += delegate
            {
                if (entry.Form == null || entry.Form.IsDisposed)
                {
                    StopResize(entry);
                    return;
                }
                Point cursor = Cursor.Position;
                int dx = cursor.X - entry.ResizeStartCursor.X;
                int dy = cursor.Y - entry.ResizeStartCursor.Y;
                Rectangle b = entry.ResizeStartBounds;
                int minW = entry.Form.MinimumSize.Width > 0
                    ? entry.Form.MinimumSize.Width : 160;
                int minH = entry.Form.MinimumSize.Height > 0
                    ? entry.Form.MinimumSize.Height : 120;
                int left = b.Left, top = b.Top, right = b.Right, bottom = b.Bottom;
                if (entry.ResizeEdge.Contains("w"))
                    left = Math.Min(right - minW, left + dx);
                if (entry.ResizeEdge.Contains("e"))
                    right = Math.Max(left + minW, right + dx);
                if (entry.ResizeEdge.Contains("n"))
                    top = Math.Min(bottom - minH, top + dy);
                if (entry.ResizeEdge.Contains("s"))
                    bottom = Math.Max(top + minH, bottom + dy);
                Rectangle next = new Rectangle(left, top, Math.Max(1, right - left),
                                               Math.Max(1, bottom - top));
                if (next != entry.Form.Bounds)
                {
                    entry.Form.Bounds = next;
                    if (entry.Frameless && !entry.DynamicRegion)
                        ApplyRoundedRegion(entry.Form);
                }
                if ((Control.MouseButtons & MouseButtons.Left) == 0)
                    StopResize(entry);
            };
            timer.Start();
        }

        private static void ApplyRoundedRegion(Form form)
        {
            try
            {
                int radius = 20;
                using (GraphicsPath path = new GraphicsPath())
                {
                    int w = form.Width;
                    int h = form.Height;
                    path.StartFigure();
                    path.AddArc(0, 0, radius, radius, 180, 90);
                    path.AddArc(w - radius, 0, radius, radius, 270, 90);
                    path.AddArc(w - radius, h - radius, radius, radius, 0, 90);
                    path.AddArc(0, h - radius, radius, radius, 90, 90);
                    path.CloseFigure();
                    form.Region = new Region(path);
                }
            }
            catch { }
        }

        private static void ApplyRegionMessage(Form form,
                                               Dictionary<string, object> cmd)
        {
            Region region = new Region();
            region.MakeEmpty();
            try
            {
                object rawRects;
                if (cmd.TryGetValue("rects", out rawRects)
                    && rawRects is IEnumerable)
                {
                    foreach (object item in (IEnumerable)rawRects)
                    {
                        Dictionary<string, object> rect =
                            item as Dictionary<string, object>;
                        if (rect == null) continue;
                        float x = F(rect, "x");
                        float y = F(rect, "y");
                        float w = F(rect, "w");
                        float h = F(rect, "h");
                        float r = F(rect, "r");
                        if (w <= 0 || h <= 0) continue;
                        using (GraphicsPath path = new GraphicsPath())
                        {
                            if (r > 0) AddRoundedRectangle(path, x, y, w, h, r);
                            else path.AddRectangle(new RectangleF(x, y, w, h));
                            using (Region part = new Region(path))
                                region.Union(part);
                        }
                    }
                }
                object rawPolys;
                if (cmd.TryGetValue("polys", out rawPolys)
                    && rawPolys is IEnumerable)
                {
                    foreach (object rawPoly in (IEnumerable)rawPolys)
                    {
                        IEnumerable poly = rawPoly as IEnumerable;
                        if (poly == null) continue;
                        List<PointF> points = new List<PointF>();
                        foreach (object rawPoint in poly)
                        {
                            Dictionary<string, object> point =
                                rawPoint as Dictionary<string, object>;
                            if (point == null) continue;
                            points.Add(new PointF(F(point, "x"), F(point, "y")));
                        }
                        if (points.Count < 3) continue;
                        using (GraphicsPath path = new GraphicsPath())
                        {
                            path.AddPolygon(points.ToArray());
                            using (Region part = new Region(path))
                                region.Union(part);
                        }
                    }
                }
            }
            catch
            {
                region.Dispose();
                return;
            }
            Region old = form.Region;
            form.Region = region;
            if (old != null) old.Dispose();
        }

        private static void AddRoundedRectangle(GraphicsPath path,
                                               float x, float y,
                                               float w, float h, float r)
        {
            float radius = Math.Min(r, Math.Min(w, h) / 2f);
            if (radius <= 0)
            {
                path.AddRectangle(new RectangleF(x, y, w, h));
                return;
            }
            float d = radius * 2f;
            path.AddArc(x, y, d, d, 180, 90);
            path.AddArc(x + w - d, y, d, d, 270, 90);
            path.AddArc(x + w - d, y + h - d, d, d, 0, 90);
            path.AddArc(x, y + h - d, d, d, 90, 90);
            path.CloseFigure();
        }

        private static Task<CoreWebView2Environment> environmentTask;

        private static async Task<CoreWebView2Environment> EnsureEnvironmentAsync()
        {
            if (environment != null) return environment;
            Exception failure = null;
            for (int attempt = 1; attempt <= 3; attempt++)
            {
                bool retry = false;
                try
                {
                    Task<CoreWebView2Environment> task = environmentTask;
                    if (task == null)
                    {
                        task = CoreWebView2Environment.CreateAsync(null, userDataFolder);
                        environmentTask = task;
                    }
                    environment = await task;
                    return environment;
                }
                catch (Exception ex)
                {
                    environmentTask = null;
                    failure = ex;
                    if (attempt >= 3 || !IsTransientWebViewFailure(ex))
                        throw;
                    retry = true;
                }
                if (retry) await Task.Delay(350 * attempt);
            }
            throw failure;
        }

        // The WebView2 runtime can briefly fail while Edge is being updated or
        // its browser processes are being shut down.  Those failures are
        // retryable; a missing/disabled runtime is not.
        private static bool IsTransientWebViewFailure(Exception ex)
        {
            for (Exception current = ex; current != null; current = current.InnerException)
            {
                int hr = current.HResult;
                if (hr == unchecked((int)0x80004004) ||  // E_ABORT
                    hr == unchecked((int)0x80040154) ||  // REGDB_E_CLASSNOTREG
                    hr == unchecked((int)0x8000FFFF) ||  // E_UNEXPECTED
                    hr == unchecked((int)0x80070005))    // E_ACCESSDENIED
                    return true;
            }
            return false;
        }

        private static void ResetWebViewEnvironment()
        {
            environment = null;
            environmentTask = null;
        }

        private static void ApplyCaptureHidden(Entry entry)
        {
            try
            {
                if (entry == null || entry.Form == null || entry.Form.IsDisposed
                    || !entry.Form.IsHandleCreated)
                    return;
                if (!entry.HideFromCapture)
                {
                    SetWindowDisplayAffinity(entry.Form.Handle, 0);
                    return;
                }
                // WDA_EXCLUDEFROMCAPTURE is supported on Windows 10 2004+.
                // Older systems fall back to WDA_MONITOR, which still keeps
                // the bubble out of ordinary screenshots.
                if (!SetWindowDisplayAffinity(entry.Form.Handle, 0x00000011))
                    SetWindowDisplayAffinity(entry.Form.Handle, 0x00000001);
            }
            catch
            {
            }
        }

        private static async void Prewarm()
        {
            try
            {
                await EnsureEnvironmentAsync();
            }
            catch (Exception ex)
            {
                Emit(new Dictionary<string, object>
                {
                    { "event", "error" }, { "message", "prewarm: " + ex.Message }
                });
            }
        }

        private static async void InitView(Entry entry, string url)
        {
            const int maxAttempts = 4;
            Exception failure = null;
            for (int attempt = 1; attempt <= maxAttempts; attempt++)
            {
                bool retry = false;
                try
                {
                    if (entry.Form.IsDisposed) return;
                    CoreWebView2Environment env = await EnsureEnvironmentAsync();
                    if (entry.Form.IsDisposed) return;
                    await entry.View.EnsureCoreWebView2Async(env);
                    entry.View.DefaultBackgroundColor = entry.Transparent
                        ? Color.Transparent : Color.White;
                    ApplyCaptureHidden(entry);
                    StartView(entry, url);
                    return;
                }
                catch (Exception ex)
                {
                    failure = ex;
                    if (attempt >= maxAttempts || !IsTransientWebViewFailure(ex))
                    {
                        FailEntry(entry, ex);
                        return;
                    }
                    retry = true;
                }
                if (!retry) continue;
                try
                {
                    if (entry.Form.IsDisposed) return;
                    entry.Form.Controls.Remove(entry.View);
                    entry.View.Dispose();
                    ResetWebViewEnvironment();
                }
                catch
                {
                    FailEntry(entry, failure);
                    return;
                }
                await Task.Delay(400 * attempt);
                if (entry.Form.IsDisposed) return;
                try
                {
                    WebView2 replacement = new WebView2();
                    replacement.Dock = DockStyle.Fill;
                    replacement.DefaultBackgroundColor = entry.Transparent
                        ? Color.Transparent : Color.White;
                    entry.View = replacement;
                    entry.Form.Controls.Add(replacement);
                    entry.Form.PerformLayout();
                }
                catch
                {
                    FailEntry(entry, failure);
                    return;
                }
            }
            if (failure != null)
                FailEntry(entry, failure);
        }

        private static void FailEntry(Entry entry, Exception ex)
        {
            if (entry == null || ex == null) return;
            Emit(new Dictionary<string, object>
            {
                { "event", "error" }, { "id", entry.Id },
                { "message", ex.ToString() }
            });
            // Let the Python-side window wrapper reopen a fresh window later
            // instead of keeping a permanently blank WebView2 form around.
            try
            {
                if (entry.Form != null && !entry.Form.IsDisposed) entry.Form.Close();
            }
            catch
            {
            }
        }

        private static void OpenWindow(Dictionary<string, object> cmd)
        {
            string id = S(cmd, "id", "");
            if (id.Length == 0 || Find(id) != null) return;
            string url = S(cmd, "url", "about:blank");
            string title = S(cmd, "title", "BigFatFish");
            int x = I(cmd, "x", 200);
            int y = I(cmd, "y", 160);
            int w = I(cmd, "w", 960);
            int h = I(cmd, "h", 740);
            int minW = I(cmd, "minWidth", 0);
            int minH = I(cmd, "minHeight", 0);
            bool frameless = B(cmd, "frameless", true);
            bool topmost = B(cmd, "topmost", false);
            bool showInTaskbar = B(cmd, "showInTaskbar", true);
            bool closeOnBlur = B(cmd, "closeOnBlur", false);
            bool shadow = B(cmd, "shadow", true);
            bool transparent = B(cmd, "transparent", false);
            bool noActivate = B(cmd, "noActivate", false);
            bool noActivateShadow = B(cmd, "noActivateShadow", false);
            bool dynamicRegion = B(cmd, "dynamicRegion", false);
            bool hideFromCapture = B(cmd, "hideFromCapture", false);
            string iconPath = S(cmd, "icon", "");

            Form form;
            if (noActivateShadow) form = new NoActivateShadowForm();
            else if (noActivate) form = new NoActivateForm();
            else if (shadow && frameless && !transparent) form = new ShadowForm();
            else form = new Form();
            form.Text = title;
            form.StartPosition = FormStartPosition.Manual;
            // Apply the border style before the requested client size.  A
            // 44x44 tray window otherwise gets clamped to the minimum width
            // of the default sizable frame and becomes a 136px-wide empty bar.
            form.FormBorderStyle = frameless ? FormBorderStyle.None : FormBorderStyle.Sizable;
            form.AutoScaleMode = AutoScaleMode.None;
            form.Location = new Point(x, y);
            form.ClientSize = new Size(w, h);
            if (minW > 0 || minH > 0)
                form.MinimumSize = new Size(minW, minH);
            form.ShowInTaskbar = showInTaskbar;
            form.TopMost = topmost;
            if (transparent)
            {
                Color key = Color.FromArgb(255, 255, 0, 255);
                form.BackColor = key;
                form.TransparencyKey = key;
                form.ShowInTaskbar = false;
            }
            if (frameless)
            {
                form.MaximizeBox = false;
                form.MinimizeBox = false;
                if (dynamicRegion)
                {
                    using (GraphicsPath path = new GraphicsPath())
                    {
                        path.AddRectangle(new Rectangle(0, 0, 1, 1));
                        form.Region = new Region(path);
                    }
                }
                else
                {
                    ApplyRoundedRegion(form);
                }
            }

            WebView2 view = new WebView2();
            view.Dock = DockStyle.Fill;
            view.DefaultBackgroundColor = transparent ? Color.Transparent : Color.White;
            form.Controls.Add(view);

            Entry entry = new Entry();
            entry.Id = id;
            entry.Form = form;
            entry.View = view;
            entry.CloseOnBlur = closeOnBlur;
            entry.Frameless = frameless;
            entry.Transparent = transparent;
            entry.DynamicRegion = dynamicRegion;
            entry.ActivateOnShow = !noActivate && !noActivateShadow;
            entry.HideFromCapture = hideFromCapture;
            lock (WindowsLock) Windows[id] = entry;
            if (!string.IsNullOrEmpty(iconPath) && File.Exists(iconPath))
            {
                try
                {
                    entry.OwnedIcon = new Icon(iconPath);
                    form.Icon = entry.OwnedIcon;
                }
                catch
                {
                    entry.OwnedIcon = null;
                }
            }

            form.Load += delegate
            {
                InitView(entry, url);
            };
            form.Move += delegate
            {
                EmitBounds(entry);
            };
            form.Resize += delegate
            {
                EmitBounds(entry);
            };

            form.FormClosed += delegate
            {
                StopResize(entry);
                lock (WindowsLock) Windows.Remove(id);
                try { if (entry.OwnedIcon != null) entry.OwnedIcon.Dispose(); } catch { }
                if (!entry.ClosedSent)
                {
                    entry.ClosedSent = true;
                    Emit(new Dictionary<string, object>
                    {
                        { "event", "closed" }, { "id", id }
                    });
                }
            };
            // Settings dialogs reuse the main window coordinates.  Keep
            // Python's stored position current when the user drags a window,
            // otherwise the modal overlay and live background end up at the
            // old position.
            form.LocationChanged += delegate
            {
                if (entry.ClosedSent) return;
                Emit(new Dictionary<string, object>
                {
                    { "event", "moved" }, { "id", id },
                    { "x", form.Left }, { "y", form.Top },
                    { "width", form.Width }, { "height", form.Height }
                });
            };
            if (closeOnBlur)
            {
                form.Deactivate += delegate
                {
                    if (entry.CloseOnBlur && form.Visible) form.BeginInvoke((Action)(delegate
                    {
                        if (entry.CloseOnBlur && form.Visible) form.Close();
                    }));
                };
            }
            form.Show();
            ApplyCaptureHidden(entry);
            if (entry.ActivateOnShow) form.Activate();
        }

        private static void StartView(Entry entry, string url)
        {
            try
            {
                CoreWebView2 core = entry.View.CoreWebView2;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.IsZoomControlEnabled = false;
                core.Settings.AreBrowserAcceleratorKeysEnabled = false;
                core.Settings.IsSwipeNavigationEnabled = false;
                core.WebMessageReceived += delegate (object sender, CoreWebView2WebMessageReceivedEventArgs e)
                {
                    object payload = null;
                    try
                    {
                        payload = Json.DeserializeObject(e.WebMessageAsJson);
                    }
                    catch
                    {
                        payload = e.WebMessageAsJson;
                    }
                    Dictionary<string, object> message = payload as Dictionary<string, object>;
                    if (message != null)
                    {
                        object kind;
                        if (message.TryGetValue("type", out kind)
                            && Convert.ToString(kind) == "window")
                        {
                            HandleWindow(entry, message);
                            return;
                        }
                    }
                    Emit(new Dictionary<string, object>
                    {
                        { "event", "message" }, { "id", entry.Id },
                        { "payload", payload }
                    });
                };
                core.NavigationCompleted += delegate (object sender, CoreWebView2NavigationCompletedEventArgs e)
                {
                    if (!e.IsSuccess)
                    {
                        Emit(new Dictionary<string, object>
                        {
                            { "event", "error" }, { "id", entry.Id },
                            { "message", "navigation failed: " + e.WebErrorStatus.ToString() }
                        });
                    }
                };
                core.Navigate(url);
            }
            catch (Exception ex)
            {
                Emit(new Dictionary<string, object>
                {
                    { "event", "error" }, { "id", entry.Id }, { "message", ex.ToString() }
                });
            }
        }
    }
}
