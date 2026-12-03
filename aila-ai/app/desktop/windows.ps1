# Windows UI Automation 进程。一轮对话复用它，标准输入输出只传 JSON。
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase, System.Drawing, System.Windows.Forms
$desktopCode = @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

public static class AilaDesktop {
    public delegate bool EnumProc(IntPtr window, IntPtr lParam);
    public delegate IntPtr HookProc(int code, IntPtr wParam, IntPtr lParam);
    [StructLayout(LayoutKind.Sequential)] public struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct Point { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] public struct Key { public ushort Vk, Scan; public uint Flags, Time; public UIntPtr Extra; }
    [StructLayout(LayoutKind.Sequential)] public struct Mouse { public int X, Y; public uint Data, Flags, Time; public UIntPtr Extra; }
    [StructLayout(LayoutKind.Explicit)] public struct InputData {
        [FieldOffset(0)] public Key Key;
        [FieldOffset(0)] public Mouse Mouse;
    }
    [StructLayout(LayoutKind.Sequential)] public struct Input { public uint Type; public InputData Data; }
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc callback, IntPtr data);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out Rect rectangle);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr window, StringBuilder text, int max);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr window, StringBuilder text, int max);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr window, uint flags);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr dc, uint flags);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] public static extern uint SendInput(uint count, Input[] input, int size);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Point point);
    [DllImport("user32.dll")] static extern IntPtr SetWindowsHookEx(int id, HookProc proc, IntPtr module, uint thread);
    [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool UnhookWindowsHookEx(IntPtr hook);
    [DllImport("kernel32.dll")] static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern bool AttachThreadInput(uint attach, uint to, bool on);
    [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr window);

    static volatile bool armed, watching, stopped, stopOnMouse;
    static Form strip;
    static Label stripLabel;
    static PointerMark pointer;
    static DateTime pointerUntil;
    static IntPtr mouseHook, keyHook;
    static HookProc watchMouse = MouseInput, watchKey = KeyInput;
    static ManualResetEvent ready = new ManualResetEvent(false);

    class Notice : Form {
        protected override bool ShowWithoutActivation { get { return true; } }
        protected override CreateParams CreateParams {
            get { var p = base.CreateParams; p.ExStyle |= 0x08000000 | 0x80 | 0x20; return p; }
        }
    }

    // 独立于系统光标的标记：图层不激活窗口，也不接收鼠标输入。
    class PointerMark : Notice {
        static readonly System.Drawing.Point[] Shape = {
            new System.Drawing.Point(1, 1), new System.Drawing.Point(9, 24),
            new System.Drawing.Point(14, 16), new System.Drawing.Point(23, 14)
        };
        public PointerMark() {
            TopMost = true;
            ShowInTaskbar = false;
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            ClientSize = new Size(26, 26);
            BackColor = Color.FromArgb(65, 38, 139);
            Opacity = 0.98;
            using (var path = new System.Drawing.Drawing2D.GraphicsPath()) {
                path.AddPolygon(Shape);
                Region = new Region(path);
            }
        }
        protected override void OnPaint(PaintEventArgs e) {
            using (var fill = new SolidBrush(Color.FromArgb(168, 113, 255)))
                e.Graphics.FillPolygon(fill, Shape);
            using (var border = new Pen(Color.White, 3))
                e.Graphics.DrawPolygon(border, Shape);
        }
    }

    static IntPtr MouseInput(int code, IntPtr what, IntPtr data) {
        if (armed && stopOnMouse && code >= 0 && (Marshal.ReadInt32(data, 12) & 1) == 0) stopped = true;
        return CallNextHookEx(mouseHook, code, what, data);
    }
    static IntPtr KeyInput(int code, IntPtr what, IntPtr data) {
        if (watching && code >= 0 && what.ToInt32() == 0x100 && Marshal.ReadInt32(data) == 27 && (Marshal.ReadInt32(data, 8) & 16) == 0) stopped = true;
        return CallNextHookEx(keyHook, code, what, data);
    }

    public static bool Watch(string title, bool background) {
        if (strip == null) {
            var thread = new Thread(ShowStrip);
            thread.IsBackground = true; thread.SetApartmentState(ApartmentState.STA); thread.Start();
        }
        if (!ready.WaitOne(3000) || mouseHook == IntPtr.Zero || keyHook == IntPtr.Zero || stopped) return false;
        stopOnMouse = !background;
        watching = true;
        armed = true;
        strip.Invoke(new Action(delegate {
            stripLabel.Text = title;
            if (!background) pointer.Hide();
            strip.Show();
        }));
        return !stopped;
    }
    public static void Pause() {
        armed = false;
        if (strip != null && strip.IsHandleCreated) strip.Invoke(new Action(delegate { pointer.Hide(); strip.Hide(); }));
    }
    /// <summary>对话里用：指针位置交给桌面端那只「艾拉指针」（打印成一行 {"pointer":[x,y]}），不画自己的标记</summary>
    public static bool StreamPointer;
    public static bool Stopped { get { return stopped; } }
    public static bool CanAct { get { return armed && !stopped; } }
    public static bool CanPoint { get { return CanAct && !stopOnMouse; } }

    static void ShowStrip() {
        try {
            var module = GetModuleHandle(null);
            mouseHook = SetWindowsHookEx(14, watchMouse, module, 0);
            keyHook = SetWindowsHookEx(13, watchKey, module, 0);
            strip = new Notice {
                TopMost = true, ShowInTaskbar = false, FormBorderStyle = FormBorderStyle.None,
                StartPosition = FormStartPosition.Manual, Width = 460, Height = 42,
                BackColor = Color.FromArgb(30, 37, 48), ForeColor = Color.White
            };
            var area = Screen.PrimaryScreen.WorkingArea;
            strip.Location = new System.Drawing.Point(area.Right - strip.Width - 16, area.Bottom - strip.Height - 16);
            stripLabel = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, Font = SystemFonts.MessageBoxFont };
            strip.Controls.Add(stripLabel);
            pointer = new PointerMark();
            var handle = strip.Handle;
            var timer = new System.Windows.Forms.Timer { Interval = 25 };
            timer.Tick += delegate {
                if (stopped || DateTime.UtcNow >= pointerUntil) pointer.Hide();
                if (stopped) strip.Hide();
            };
            timer.Start(); ready.Set();
            Application.Run();
        } finally {
            ready.Set();
            if (mouseHook != IntPtr.Zero) UnhookWindowsHookEx(mouseHook);
            if (keyHook != IntPtr.Zero) UnhookWindowsHookEx(keyHook);
        }
    }

    public static void ShowPointer(IntPtr window, int x, int y) {
        if (!CanPoint || strip == null) return;
        strip.Invoke(new Action(delegate {
            if (!CanAct || At(x, y) != window) { pointer.Hide(); return; }
            pointer.Location = new System.Drawing.Point(x, y);
            pointerUntil = DateTime.UtcNow.AddMilliseconds(850);
            pointer.Show();
        }));
    }

    public static bool Focus(IntPtr window) {
        if (!armed || stopped || IsIconic(window)) return false;
        if (GetForegroundWindow() != window) SetForegroundWindow(window);
        if (GetForegroundWindow() != window) {
            // 你正在用别的程序时，Windows 不让后台进程把窗口提到前面（前台锁）：
            // 暂时接上前台窗口的输入线程再提一次，提完马上断开。只在你确认过要做的这一步时走到这里
            uint ignored;
            uint them = GetWindowThreadProcessId(GetForegroundWindow(), out ignored);
            uint me = GetCurrentThreadId();
            if (them != 0 && them != me && AttachThreadInput(me, them, true)) {
                try { BringWindowToTop(window); SetForegroundWindow(window); }
                finally { AttachThreadInput(me, them, false); }
            }
        }
        return !stopped && GetForegroundWindow() == window;
    }

    static bool Send(IntPtr window, Input[] input) {
        return armed && !stopped && GetForegroundWindow() == window &&
            SendInput((uint)input.Length, input, Marshal.SizeOf(typeof(Input))) == input.Length;
    }
    static Input Keyboard(ushort key, ushort scan, uint flags) {
        return new Input { Type = 1, Data = new InputData { Key = new Key { Vk = key, Scan = scan, Flags = flags } } };
    }
    public static bool Text(IntPtr window, string text) {
        foreach (char letter in text) {
            if (!Send(window, new [] { Keyboard(0, letter, 4), Keyboard(0, letter, 6) })) return false;
        }
        return true;
    }
    public static bool Press(IntPtr window, ushort key, bool control) {
        return Send(window, control ?
            new [] { Keyboard(17, 0, 0), Keyboard(key, 0, 0), Keyboard(key, 0, 2), Keyboard(17, 0, 2) } :
            new [] { Keyboard(key, 0, 0), Keyboard(key, 0, 2) });
    }
    public static IntPtr At(int x, int y) {
        return GetAncestor(WindowFromPoint(new Point { X = x, Y = y }), 2);
    }
    static Input Move(int x, int y) {
        var screen = SystemInformation.VirtualScreen;
        var point = new Mouse { X = (int)(((long)(x - screen.Left) * 65536 + 32768) / screen.Width),
                                Y = (int)(((long)(y - screen.Top) * 65536 + 32768) / screen.Height), Flags = 0xc001 };
        return new Input { Data = new InputData { Mouse = point } };
    }
    static Input Button(uint flags) {
        return new Input { Data = new InputData { Mouse = new Mouse { Flags = flags } } };
    }
    // ---- 她挪你的鼠标（点截图坐标、拖动）：看得见地滑过去，紫色指针跟着走，你一眼看出是她在动 ----

    /// <summary>紫色指针标在 (x, y)：对话里交给桌面端的「艾拉指针」，别处画自己的标记（停下不动 850 毫秒后自己消失）</summary>
    static void Mark(int x, int y) {
        if (!CanAct) return;
        if (StreamPointer) {
            Console.Out.WriteLine("{\"pointer\":[" + x + "," + y + "]}");
            Console.Out.Flush();
            return;
        }
        if (strip == null || !strip.IsHandleCreated) return;
        strip.Invoke(new Action(delegate {
            pointer.Location = new System.Drawing.Point(x, y);
            pointerUntil = DateTime.UtcNow.AddMilliseconds(850);
            pointer.Show();
        }));
    }
    static double Ease(double t) {
        return t < 0.5 ? 2 * t * t : 1 - Math.Pow(-2 * t + 2, 2) / 2;
    }
    /// <summary>按距离定时长：一像素约 0.8 毫秒，限在 [min, max]</summary>
    static int Duration(int x1, int y1, int x2, int y2, int min, int max) {
        double d = Math.Sqrt((double)(x2 - x1) * (x2 - x1) + (double)(y2 - y1) * (y2 - y1));
        return Math.Max(min, Math.Min(max, (int)(d * 0.8)));
    }
    /// <summary>
    /// 光标从 (x1, y1) 先慢后快再慢地滑到 (x2, y2)，每 12 毫秒一步，指针隔一步跟一次。
    /// inside：每一步都得还在这个窗口上（拖动时按着键，不能拖到别的程序上）；滑过去的路上不按键，经过别的窗口没关系
    /// </summary>
    static bool Glide(IntPtr window, int x1, int y1, int x2, int y2, int ms, bool inside) {
        int steps = Math.Max(6, ms / 12);
        for (int step = 1; step <= steps; step++) {
            double t = Ease((double)step / steps);
            int x = x1 + (int)Math.Round((x2 - x1) * t), y = y1 + (int)Math.Round((y2 - y1) * t);
            if (inside && At(x, y) != window) return false;
            if (!Send(window, new [] { Move(x, y) })) return false;
            if (step % 2 == 0 || step == steps) Mark(x, y);
            Thread.Sleep(12);
        }
        return CanAct;
    }
    /// <summary>从光标现在的位置滑到 (x, y)；离得很近就直接过去</summary>
    static bool Approach(IntPtr window, int x, int y) {
        Point now;
        if (!GetCursorPos(out now)) return Send(window, new [] { Move(x, y) });
        return Glide(window, now.X, now.Y, x, y, Duration(now.X, now.Y, x, y, 120, 420), false);
    }
    public static bool Click(IntPtr window, int x, int y) {
        if (At(x, y) != window || !Approach(window, x, y)) return false;
        Thread.Sleep(60); // 停一下再按：看得清点在哪
        return At(x, y) == window && Send(window, new [] { Move(x, y), Button(2), Button(4) });
    }
    /// <summary>
    /// 按住拖动：拖地图和画布平移页面、拖滑块、框选文字、拖动排序。
    /// 先滑到起点；按下后先挪 6 像素（过了系统的拖动门槛，程序才认这是拖），再慢慢拖到终点，停一下再松开
    /// （有的程序要鼠标在落点上停住才认放下的位置）。全程只在这一个窗口里。
    /// </summary>
    public static bool Drag(IntPtr window, int x1, int y1, int x2, int y2) {
        int distance = Math.Max(Math.Abs(x2 - x1), Math.Abs(y2 - y1));
        if (distance == 0) return false;
        for (int i = 0; i <= distance; i++) {
            if (!CanAct || At(x1 + (x2 - x1) * i / distance, y1 + (y2 - y1) * i / distance) != window) return false;
        }
        if (!Approach(window, x1, y1)) return false;
        Thread.Sleep(60);
        if (At(x1, y1) != window || !Send(window, new [] { Move(x1, y1), Button(2) })) return false;
        try {
            int nudge = Math.Min(6, distance);
            int nx = x1 + (x2 - x1) * nudge / distance, ny = y1 + (y2 - y1) * nudge / distance;
            Thread.Sleep(40);
            if (!Send(window, new [] { Move(nx, ny) })) return false;
            Mark(nx, ny);
            Thread.Sleep(40);
            if (!Glide(window, nx, ny, x2, y2, Duration(nx, ny, x2, y2, 250, 900), true)) return false;
            Thread.Sleep(80);
            if (!Send(window, new [] { Move(x2, y2) })) return false; // 在落点上再「动」一下，让程序更新放下的位置
            Thread.Sleep(40);
            return CanAct;
        } finally {
            // 停止时也释放已经按下的按钮，停止后不再移动鼠标。
            SendInput(1, new [] { Button(4) }, Marshal.SizeOf(typeof(Input)));
        }
    }
}
'@
$backgroundCode = [IO.File]::ReadAllText([IO.Path]::Combine([IO.Path]::GetDirectoryName($env:AILA_DESKTOP_SCRIPT), 'background.cs'))
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition ($desktopCode + "`n" + $backgroundCode)
[AilaDesktop]::StreamPointer = ($env:AILA_DESKTOP_POINTER_STREAM -eq '1')

try { [void][AilaDesktop]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch {}

function WindowInfo([IntPtr]$window, [switch]$Mask) {
    if (-not [AilaDesktop]::IsWindowVisible($window) -or [AilaDesktop]::IsIconic($window)) { return }
    $caption = New-Object System.Text.StringBuilder 512
    if ([AilaDesktop]::GetWindowText($window, $caption, $caption.Capacity) -le 0 -and -not $Mask) { return }
    $owner = [uint32]0
    [void][AilaDesktop]::GetWindowThreadProcessId($window, [ref]$owner)
    $rect = New-Object 'AilaDesktop+Rect'
    if (-not [AilaDesktop]::GetWindowRect($window, [ref]$rect)) { return }
    $path = ''; $started = ''
    try { $process = [Diagnostics.Process]::GetProcessById($owner); $path = $process.MainModule.FileName; $started = $process.StartTime.ToFileTimeUtc().ToString() } catch { if (-not $Mask) { return } }
    if ($Mask -and [IO.Path]::GetFileName($path) -ieq 'explorer.exe') {
        $className = New-Object System.Text.StringBuilder 128
        [void][AilaDesktop]::GetClassName($window, $className, $className.Capacity)
        if ($className.ToString() -in @('Progman', 'WorkerW')) { return }
    }
    if ($rect.Right -le $rect.Left -or $rect.Bottom -le $rect.Top) { return }
    if (-not $Mask -and (-not $path -or $rect.Right - $rect.Left -lt 80 -or $rect.Bottom - $rect.Top -lt 60)) { return }
    return @{ hwnd = $window.ToInt64().ToString(); process = [IO.Path]::GetFileName($path); pid = $owner; started = $started;
              title = $caption.ToString(); rect = @($rect.Left, $rect.Top, $rect.Right, $rect.Bottom) }
}

function SameWindow($requested) {
    $win = WindowInfo ([IntPtr]([long]$requested.hwnd))
    if (-not $win -or $win.pid -ne $requested.pid -or $win.started -cne $requested.started -or
        $win.process -cne $requested.process -or $win.title -cne $requested.title -or
        ($win.rect -join ',') -ne ($requested.rect -join ',')) { throw 'changed' }
    return $win
}

function DesktopWindows([switch]$Mask) {
    $items = New-Object System.Collections.Generic.List[object]
    [void][AilaDesktop]::EnumWindows({ param($window,$unused)
        $win = WindowInfo $window -Mask:$Mask
        if ($win) { $items.Add($win) }
        return $items.Count -lt $(if ($Mask) { 512 } else { 160 })
    }, [IntPtr]::Zero)
    if ($Mask -and $items.Count -ge 512) { throw 'changed' }
    return ,$items.ToArray()
}

function Details($element) {
    $current = $element.Current
    $rect = $current.BoundingRectangle
    if ($rect.IsEmpty -or $rect.Width -lt 2 -or $rect.Height -lt 2) { return }
    $patterns = @($element.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName })
    $id = $element.GetRuntimeId() -join '.'
    if (-not $id) { return }
    return @{ id = $id; name = $current.Name; kind = $current.ControlType.ProgrammaticName -replace '^ControlType\.', '';
              sensitive = $current.IsPassword; enabled = $current.IsEnabled; visible = -not $current.IsOffscreen;
              patterns = $patterns; rect = @([int]$rect.Left,[int]$rect.Top,[int]$rect.Right,[int]$rect.Bottom) }
}

function Walk($window, $id) {
    $root = [Windows.Automation.AutomationElement]::FromHandle($window)
    $walker = [Windows.Automation.TreeWalker]::ControlViewWalker
    $nodes = New-Object System.Collections.Generic.Queue[object]
    $items = New-Object System.Collections.Generic.List[object]
    $nodes.Enqueue($root)
    for ($count = 0; $nodes.Count -gt 0 -and $count -lt 600; $count++) {
        if ([AilaDesktop]::Stopped) { throw 'stopped' }
        $element = $nodes.Dequeue()
        try {
            $detail = Details $element
            if ($id -and $detail -and $detail.id -ceq $id) { return $element }
            if (-not $id -and $detail -and $element -ne $root) { $items.Add($detail) }
            if ($detail -and $detail.sensitive) { continue }
            $child = $walker.GetFirstChild($element)
            while ($child -and $nodes.Count -lt 600) {
                $nodes.Enqueue($child)
                $child = $walker.GetNextSibling($child)
            }
        } catch [Windows.Automation.ElementNotAvailableException] { continue }
    }
    if ($id) { throw 'changed' }
    return ,$items.ToArray()
}

function Shot($win) {
    $left,$top,$right,$bottom = $win.rect
    $w = $right - $left; $h = $bottom - $top
    if ($w -gt 4096 -or $h -gt 3072) { throw 'changed' }
    $bitmap = New-Object Drawing.Bitmap($w,$h)
    try {
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        try {
            $dc = $graphics.GetHdc()
            try { $ok = [AilaDesktop]::PrintWindow([IntPtr]([long]$win.hwnd),$dc,2) } finally { $graphics.ReleaseHdc($dc) }
        } finally { $graphics.Dispose() }
        if (-not $ok) { throw 'changed' }
        $stream = New-Object IO.MemoryStream
        try { $bitmap.Save($stream,[Drawing.Imaging.ImageFormat]::Jpeg); return [Convert]::ToBase64String($stream.ToArray()) }
        finally { $stream.Dispose() }
    } finally { $bitmap.Dispose() }
}

function ScreenShot {
    $screen = [System.Windows.Forms.SystemInformation]::VirtualScreen
    if ($screen.Width -lt 1 -or $screen.Height -lt 1 -or [long]$screen.Width * $screen.Height -gt 16000000) { throw 'changed' }
    $before = DesktopWindows -Mask
    $bitmap = New-Object Drawing.Bitmap($screen.Width,$screen.Height,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
    try {
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        try { $graphics.CopyFromScreen($screen.Location, [Drawing.Point]::Empty, $screen.Size) }
        finally { $graphics.Dispose() }
        $after = DesktopWindows -Mask
        $stream = New-Object IO.MemoryStream
        try {
            $bitmap.Save($stream, [Drawing.Imaging.ImageFormat]::Png)
            return @{ image = [Convert]::ToBase64String($stream.ToArray()); before = $before; after = $after;
                      rect = @($screen.Left,$screen.Top,$screen.Right,$screen.Bottom) }
        } finally { $stream.Dispose() }
    } finally { $bitmap.Dispose() }
}

function Apps {
    return ,@(Get-StartApps | Where-Object { $_.AppID -match '^[a-zA-Z0-9_.!{} -]{1,250}$' } |
        Sort-Object Name,AppID -Unique | Select-Object -First 300 Name,AppID)
}

function CheckInputs($window) {
    $current = Walk $window ''
    if ($current | Where-Object { $_.sensitive -or ($_.kind -in @('Edit','Document') -and $_.name -match 'password|passwd|passcode|verification|security code|card (number|code)|\b(pin|otp|cvv|cvc)\b|密码|口令|验证码|校验码|卡号|安全码|动态码|银行账户') }) { throw 'changed' }
}

function SameControl($window, $expected) {
    $element = Walk $window $expected.id
    $now = Details $element
    if (-not $now -or $now.sensitive -or -not $now.enabled -or -not $now.visible -or
        $now.name -cne $expected.name -or $now.kind -cne $expected.kind -or
        ($now.rect -join ',') -ne ($expected.rect -join ',')) { throw 'changed' }
    return @{ element = $element; detail = $now }
}

function PointAtControl($window, $detail) {
    if (-not [AilaDesktop]::CanPoint) { return }
    $x = $detail.rect[0] + [int][Math]::Floor(($detail.rect[2] - $detail.rect[0]) / 2)
    $y = $detail.rect[3] - 2
    if ($env:AILA_DESKTOP_POINTER_STREAM -eq '1') {
        # 由桌面端移动同一个常驻指针。这里仅传位置，遮挡时回到空闲位。
        $point = if ([AilaDesktop]::At($x, $y) -eq $window) { @($x, $y) }
        [Console]::WriteLine((ConvertTo-Json -InputObject @{ pointer = $point } -Compress))
    } else {
        [AilaDesktop]::ShowPointer($window, $x, $y)
    }
}

function TargetTookFocus($prior, $pidOfTarget) {
    $foreground = [AilaDesktop]::GetForegroundWindow()
    if ($foreground -eq $prior -or $foreground -eq [IntPtr]::Zero) { return $false }
    $owner = [uint32]0
    [void][AilaDesktop]::GetWindowThreadProcessId($foreground, [ref]$owner)
    return $owner -eq $pidOfTarget
}

function FillForm($r, $window) {
    $verified = 0
    try {
        foreach ($field in $r.fields) {
            if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
            [void](SameWindow $r.window)
            if (-not [AilaDesktop]::IsWindowEnabled($window)) { throw 'changed' }
            CheckInputs $window
            $target = SameControl $window $field.element
            if ($target.detail.kind -notin @('Edit','Document') -or
                $target.detail.patterns -notcontains 'ValuePatternIdentifiers.Pattern') {
                return @{ verified = $verified; status = 'readonly' }
            }
            PointAtControl $window $target.detail
            [void](SameWindow $r.window)
            if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
            if (-not [AilaDesktop]::IsWindowEnabled($window)) { throw 'changed' }
            $prior = [AilaDesktop]::GetForegroundWindow()
            try {
                $status = [AilaUi.AilaBackground]::Fill($window, $target.detail.id, [string]$field.text)
                if ($status -eq 'done') { $verified++ }
            } finally {
                if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
                if (TargetTookFocus $prior $r.window.pid) { throw 'focused' }
            }
            [void](SameWindow $r.window)
            if ($status -ne 'done') { return @{ verified = $verified; status = $status } }
        }
        return @{ verified = $verified; status = 'done' }
    } catch {
        $status = if ([AilaDesktop]::Stopped -or $_.Exception.Message -eq 'stopped') { 'stopped' }
                  elseif ($_.Exception.Message -eq 'focused') { 'focused' } else { 'changed' }
        return @{ verified = $verified; status = $status }
    }
}

function Act($r, $window) {
    if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
    [void](SameWindow $r.window)
    CheckInputs $window
    if ($r.mode -eq 'key') {
        if (-not [AilaDesktop]::Focus($window)) { throw 'changed' }
        [void](SameWindow $r.window)
        $focus = [System.Windows.Automation.AutomationElement]::FocusedElement
        if (-not $focus -or $focus.Current.IsPassword -or $focus.Current.Name -match 'password|passcode|verification|\b(pin|otp|cvv|cvc)\b|密码|口令|验证码|卡号') { throw 'changed' }
        if (-not [AilaDesktop]::Press($window,[ushort]$r.key,[bool]$r.control)) { throw 'changed' }
        return
    }
    if ($r.mode -in @('ocr', 'click_at', 'drag')) {
        if (-not [AilaDesktop]::Focus($window)) { throw 'changed' }
        [void](SameWindow $r.window)
        if ($r.mode -eq 'drag') {
            if (-not [AilaDesktop]::Drag($window,[int]$r.x,[int]$r.y,[int]$r.end_x,[int]$r.end_y)) { throw 'changed' }
            return
        }
        if (-not [AilaDesktop]::Click($window,[int]$r.x,[int]$r.y)) { throw 'changed' }
        return
    }
    $target = SameControl $window $r.element
    $element = $target.element
    $now = $target.detail
    [void](SameWindow $r.window)
    if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
    PointAtControl $window $now
    switch ($r.mode) {
        'click' {
            $pattern = @('Invoke', 'Toggle', 'SelectionItem', 'ExpandCollapse') |
                Where-Object { $now.patterns -contains ("${_}PatternIdentifiers.Pattern") } | Select-Object -First 1
            if ($pattern) {
                [AilaUi.AilaBackground]::Click($window, $now.id, $pattern)
            } else {
                if (-not $r.foreground) { throw 'changed' }
                if (-not [AilaDesktop]::Focus($window)) { throw 'changed' }
                [void](SameWindow $r.window)
                $point = New-Object Windows.Point
                if (-not $element.TryGetClickablePoint([ref]$point) -or
                    $point.X -lt $now.rect[0] -or $point.Y -lt $now.rect[1] -or
                    $point.X -ge $now.rect[2] -or $point.Y -ge $now.rect[3] -or
                    -not [AilaDesktop]::Click($window, [int]$point.X, [int]$point.Y)) { throw 'changed' }
            }
        }
        'type' {
            $hasValue = $now.patterns -contains 'ValuePatternIdentifiers.Pattern'
            if (-not ($hasValue -or $r.foreground -or $r.submit)) { throw 'changed' }
            if ($r.submit -or -not $hasValue) {
                if (-not [AilaDesktop]::Focus($window)) { throw 'changed' }
                [void](SameWindow $r.window)
                $element.SetFocus()
                $focus = [Windows.Automation.AutomationElement]::FocusedElement
                if (($focus.GetRuntimeId() -join '.') -cne $now.id -or $focus.Current.IsPassword) { throw 'changed' }
            }
            if (-not [AilaDesktop]::CanAct) { throw 'stopped' }
            if ($hasValue) {
                if ([AilaUi.AilaBackground]::Fill($window, $now.id, [string]$r.text) -ne 'done') { throw 'changed' }
            } elseif (-not [AilaDesktop]::Text($window,[string]$r.text)) { throw 'changed' }
            if ($r.submit -and -not [AilaDesktop]::Press($window,13,$false)) { throw 'changed' }
        }
        'scroll' {
            [AilaUi.AilaBackground]::ScrollVertical($window, $now.id, $r.direction -eq 'up')
        }
        default { throw 'changed' }
    }
}

function Request($r) {
    if ([AilaDesktop]::Stopped -and $r.op -ne 'pause') { throw 'stopped' }
    switch ($r.op) {
        'windows' { return ,(DesktopWindows) }
        'foreground' { return WindowInfo ([AilaDesktop]::GetForegroundWindow()) }
        'at' { return WindowInfo ([AilaDesktop]::At([int]$r.x,[int]$r.y)) }
        'apps' { return ,(Apps) }
        'pause' { [AilaDesktop]::Pause(); return $null }
        'watch' { if (-not [AilaDesktop]::Watch([string]$r.notice, [bool]$r.background)) { throw 'stopped' }; return $null }
        'status' { return $null }
        'read' { [void](SameWindow $r.window); return ,(Walk ([IntPtr]([long]$r.window.hwnd)) '') }
        'shot' { return Shot (SameWindow $r.window) }
        'screen_shot' { return ScreenShot }
        'act' {
            [void](SameWindow $r.window)
            $window = [IntPtr]([long]$r.window.hwnd)
            $prior = [AilaDesktop]::GetForegroundWindow()
            try { Act $r $window }
            finally {
                if ($r.mode -in @('click', 'type', 'scroll') -and -not ($r.foreground -or $r.submit) -and
                    (TargetTookFocus $prior $r.window.pid)) { throw 'focused' }
            }
            return $null
        }
        'fill_form' { return FillForm $r ([IntPtr]([long]$r.window.hwnd)) }
        'launch' {
            $registered = @((Apps) | Where-Object { $_.AppID -ceq $r.app.AppID -and $_.Name -ceq $r.app.Name })
            if ($registered.Length -ne 1 -or -not [AilaDesktop]::CanAct) { throw 'changed' }
            $shell = New-Object -ComObject Shell.Application
            $item = $shell.NameSpace('shell:AppsFolder').ParseName($registered[0].AppID)
            if (-not $item -or $item.Path -cne $registered[0].AppID -or -not [AilaDesktop]::CanAct) { throw 'changed' }
            $item.InvokeVerb()
            return $null
        }
        default { throw 'changed' }
    }
}

while ($null -ne ($line = [Console]::ReadLine())) {
    try { $data = Request ($line | ConvertFrom-Json); $reply = @{ ok = $true; data = $data } }
    catch {
        $reason = if ([AilaDesktop]::Stopped -or $_.Exception.Message -eq 'stopped') { 'stopped' }
                  elseif ($_.Exception.Message -eq 'focused') { 'focused' } else { 'changed' }
        $reply = @{ ok = $false; reason = $reason }
    }
    [Console]::WriteLine((ConvertTo-Json -InputObject $reply -Compress -Depth 10))
}
