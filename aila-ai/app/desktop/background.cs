// 后台动作使用单独的 Windows UI Automation 客户端，关闭控件操作时的自动聚焦。
namespace AilaUi {
using System;
using System.Runtime.InteropServices;

public static class AilaBackground {
    // 槽位、接口和属性编号来自 Windows SDK 的 UIAutomationClient.h。
    const int ElementFromHandle = 6, CreatePropertyCondition = 23, AutoSetFocus = 59;
    const int FindFirst = 5, GetCurrentPatternAs = 14;
    const int Descendants = 4, RuntimeIdProperty = 30000;
    const int Invoke = 10000, Value = 10002, Scroll = 10004, ExpandCollapse = 10005,
              SelectionItem = 10010, Toggle = 10015;
    const int FirstPatternMethod = 3, CurrentValue = 4, CurrentIsReadOnly = 5,
              Collapse = 4, CurrentExpandState = 5;

    [DllImport("ole32.dll")]
    static extern int CoCreateInstance(ref Guid clsid, IntPtr outer, uint context, ref Guid iid, out IntPtr instance);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int FromHandle(IntPtr self, IntPtr window, out IntPtr element);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int PropertyCondition(IntPtr self, int property, [MarshalAs(UnmanagedType.Struct)] object value, out IntPtr condition);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int Find(IntPtr self, int scope, IntPtr condition, out IntPtr element);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int Pattern(IntPtr self, int id, ref Guid iid, out IntPtr pattern);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int ReadNumber(IntPtr self, out int value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int ReadString(IntPtr self, out IntPtr value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int WriteString(IntPtr self, [MarshalAs(UnmanagedType.BStr)] string value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int WriteNumber(IntPtr self, int value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int Execute(IntPtr self);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int ExecuteScroll(IntPtr self, int horizontal, int vertical);

    sealed class Reference : IDisposable {
        public readonly IntPtr Handle;
        public Reference(int result, IntPtr handle) {
            Marshal.ThrowExceptionForHR(result);
            if (handle == IntPtr.Zero) throw new InvalidOperationException("changed");
            Handle = handle;
        }
        public T Method<T>(int slot) where T : class {
            var table = Marshal.ReadIntPtr(Handle);
            var address = Marshal.ReadIntPtr(table, slot * IntPtr.Size);
            return (T)(object)Marshal.GetDelegateForFunctionPointer(address, typeof(T));
        }
        public void Dispose() { Marshal.Release(Handle); }
    }

    // PowerShell 在同一 STA 上串行调用，客户端随界面助手进程退出。
    static Reference automation;

    static Reference OpenPattern(IntPtr window, string runtimeId, int pattern, string interfaceId) {
        if (automation == null) {
            var clsid = new Guid("e22ad333-b25f-460c-83d0-0581107395c9"); // CUIAutomation8
            var iid = new Guid("34723aff-0c9d-49d0-9896-7ab52df8cd8a"); // IUIAutomation2
            IntPtr native;
            var client = new Reference(CoCreateInstance(ref clsid, IntPtr.Zero, 1, ref iid, out native), native);
            try { Marshal.ThrowExceptionForHR(client.Method<WriteNumber>(AutoSetFocus)(client.Handle, 0)); }
            catch { client.Dispose(); throw; }
            automation = client;
        }

        IntPtr root, condition, target, controlPattern;
        var id = Array.ConvertAll(runtimeId.Split('.'), int.Parse);
        var patternInterface = new Guid(interfaceId);
        using (var windowRoot = new Reference(automation.Method<FromHandle>(ElementFromHandle)(automation.Handle, window, out root), root))
        using (var match = new Reference(automation.Method<PropertyCondition>(CreatePropertyCondition)(automation.Handle, RuntimeIdProperty, id, out condition), condition))
        using (var element = new Reference(windowRoot.Method<Find>(FindFirst)(root, Descendants, condition, out target), target)) {
            return new Reference(element.Method<Pattern>(GetCurrentPatternAs)(target, pattern, ref patternInterface, out controlPattern), controlPattern);
        }
    }

    public static string Fill(IntPtr window, string id, string text) {
        using (var field = OpenPattern(window, id, Value, "a94cd8b1-0844-4cd6-9d2d-640537ab39e9")) {
            int readOnly;
            Marshal.ThrowExceptionForHR(field.Method<ReadNumber>(CurrentIsReadOnly)(field.Handle, out readOnly));
            if (readOnly != 0) return "readonly";
            if (!AilaDesktop.CanAct) throw new InvalidOperationException("stopped");
            Marshal.ThrowExceptionForHR(field.Method<WriteString>(FirstPatternMethod)(field.Handle, text));
            IntPtr actual;
            Marshal.ThrowExceptionForHR(field.Method<ReadString>(CurrentValue)(field.Handle, out actual));
            try { return string.Equals(text, Marshal.PtrToStringBSTR(actual), StringComparison.Ordinal) ? "done" : "mismatch"; }
            finally { Marshal.FreeBSTR(actual); }
        }
    }

    public static void Click(IntPtr window, string id, string pattern) {
        int patternId;
        string interfaceId;
        switch (pattern) {
            case "Invoke": patternId = Invoke; interfaceId = "fb377fbe-8ea6-46d5-9c73-6499642d3059"; break;
            case "Toggle": patternId = Toggle; interfaceId = "94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70"; break;
            case "SelectionItem": patternId = SelectionItem; interfaceId = "a8efa66a-0fda-421a-9194-38021f3578ea"; break;
            case "ExpandCollapse": patternId = ExpandCollapse; interfaceId = "619be086-1f4e-4ee4-bafa-210128738730"; break;
            default: throw new InvalidOperationException("changed");
        }
        using (var control = OpenPattern(window, id, patternId, interfaceId)) {
            int slot = FirstPatternMethod;
            if (patternId == ExpandCollapse) {
                int state;
                Marshal.ThrowExceptionForHR(control.Method<ReadNumber>(CurrentExpandState)(control.Handle, out state));
                if (state == 1) slot = Collapse;
            }
            if (!AilaDesktop.CanAct) throw new InvalidOperationException("stopped");
            Marshal.ThrowExceptionForHR(control.Method<Execute>(slot)(control.Handle));
        }
    }

    public static void ScrollVertical(IntPtr window, string id, bool up) {
        using (var control = OpenPattern(window, id, Scroll, "88f4d42a-e881-459d-a77c-73bbbb7e02dc")) {
            if (!AilaDesktop.CanAct) throw new InvalidOperationException("stopped");
            // 水平不动，竖直滚一小步。
            Marshal.ThrowExceptionForHR(control.Method<ExecuteScroll>(FirstPatternMethod)(control.Handle, 2, up ? 1 : 4));
        }
    }
}
}
