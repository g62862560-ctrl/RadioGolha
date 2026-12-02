using System.ComponentModel;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
using System.Text;

// Atomically join the job at CreateProcess; there is no orphan window between start and assignment.
internal sealed class DecoderProcess : IDisposable
{
    private readonly SafeFileHandle job;
    private readonly SafeFileHandle process;
    public int Pid { get; }
    public Stream Pcm { get; }
    public Stream Errors { get; }

    private DecoderProcess(SafeFileHandle job, SafeFileHandle process, int pid, Stream pcm, Stream errors)
        => (this.job, this.process, Pid, Pcm, Errors) = (job, process, pid, pcm, errors);

    public static DecoderProcess Start(string exe, IEnumerable<string> arguments)
    {
        var job = CreateJobObject(IntPtr.Zero, null);
        try
        {
            Check(!job.IsInvalid);
            // JOBOBJECT_EXTENDED_LIMIT_INFORMATION, x64, BasicLimitInformation.LimitFlags at offset 16.
            var limits = new byte[144];
            BitConverter.GetBytes(0x2000u).CopyTo(limits, 16); // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            Check(SetInformationJobObject(job, 9, limits, (uint)limits.Length));
            var inherit = new SecurityAttributes { Length = Marshal.SizeOf<SecurityAttributes>(), Inherit = 1 };
            Check(CreatePipe(out var pcmRead, out var pcmWrite, ref inherit, 0));
            using (pcmWrite)
            {
                try
                {
                    Check(CreatePipe(out var errorRead, out var errorWrite, ref inherit, 0));
                    using (errorWrite)
                    {
                        try
                        {
                            Check(SetHandleInformation(pcmRead, 1, 0));
                            Check(SetHandleInformation(errorRead, 1, 0));
                            using var input = CreateFile("NUL", 0x80000000, 3, ref inherit, 3, 0, IntPtr.Zero);
                            Check(!input.IsInvalid);
                            return Launch(exe, arguments, job, input, pcmRead, pcmWrite, errorRead, errorWrite);
                        }
                        catch { errorRead.Dispose(); throw; }
                    }
                }
                catch { pcmRead.Dispose(); throw; }
            }
        }
        catch { job.Dispose(); throw; }
    }

    private static DecoderProcess Launch(string exe, IEnumerable<string> arguments, SafeFileHandle job,
        SafeFileHandle input, SafeFileHandle pcmRead, SafeFileHandle pcmWrite,
        SafeFileHandle errorRead, SafeFileHandle errorWrite)
    {
        nuint bytes = 0;
        InitializeProcThreadAttributeList(IntPtr.Zero, 2, 0, ref bytes);
        var attributes = Marshal.AllocHGlobal(checked((int)bytes));
        var handles = Marshal.AllocHGlobal(4 * IntPtr.Size);
        try
        {
            Check(InitializeProcThreadAttributeList(attributes, 2, 0, ref bytes));
            try
            {
                var startup = new StartupInfoEx { Size = Marshal.SizeOf<StartupInfoEx>(), Flags = 0x100,
                    StdIn = input.DangerousGetHandle(), StdOut = pcmWrite.DangerousGetHandle(),
                    StdErr = errorWrite.DangerousGetHandle(), Attributes = attributes };
                Marshal.WriteIntPtr(handles, 0, startup.StdIn);
                Marshal.WriteIntPtr(handles, IntPtr.Size, startup.StdOut);
                Marshal.WriteIntPtr(handles, 2 * IntPtr.Size, startup.StdErr);
                Marshal.WriteIntPtr(handles, 3 * IntPtr.Size, job.DangerousGetHandle());
                // PROC_THREAD_ATTRIBUTE_HANDLE_LIST and PROC_THREAD_ATTRIBUTE_JOB_LIST (Win10+).
                Check(UpdateProcThreadAttribute(attributes, 0, 0x20002, handles, (nuint)(3 * IntPtr.Size), IntPtr.Zero, IntPtr.Zero));
                Check(UpdateProcThreadAttribute(attributes, 0, 0x2000d, handles + 3 * IntPtr.Size, (nuint)IntPtr.Size, IntPtr.Zero, IntPtr.Zero));
                var command = new StringBuilder(string.Join(' ', arguments.Prepend(exe).Select(Quote)));
                // Keep direct connections without changing the engine host's environment.
                var environment = Environment.GetEnvironmentVariables();
                foreach (var key in environment.Keys.Cast<string>().ToArray())
                    if (key.Equals("http_proxy", StringComparison.OrdinalIgnoreCase) ||
                        key.Equals("https_proxy", StringComparison.OrdinalIgnoreCase) ||
                        key.Equals("all_proxy", StringComparison.OrdinalIgnoreCase)) environment.Remove(key);
                var block = Encoding.Unicode.GetBytes(string.Join('\0', environment.Keys.Cast<string>()
                    .OrderBy(key => key, StringComparer.OrdinalIgnoreCase).Select(key => $"{key}={environment[key]}")) + "\0\0");
                Check(CreateProcess(exe, command, IntPtr.Zero, IntPtr.Zero, true, 0x08080400,
                    block, null, ref startup, out var created));
                using var thread = new SafeFileHandle(created.Thread, true);
                var process = new SafeFileHandle(created.Process, true);
                try
                {
                    return new DecoderProcess(job, process, created.ProcessId,
                        new FileStream(pcmRead, FileAccess.Read, 1, false),
                        new FileStream(errorRead, FileAccess.Read, 4096, false));
                }
                catch { process.Dispose(); throw; }
            }
            finally { DeleteProcThreadAttributeList(attributes); }
        }
        finally { Marshal.FreeHGlobal(handles); Marshal.FreeHGlobal(attributes); }
    }

    // Windows CRT argv quoting: double runs of backslashes before a quote or closing delimiter.
    private static string Quote(string arg) => "\"" + System.Text.RegularExpressions.Regex.Replace(arg,
        "(\\\\*)(\"|$)", m => m.Groups[1].Value + m.Groups[1].Value + (m.Groups[2].Length == 0 ? "" : "\\\"")) + "\"";

    public void RequestStop() => TerminateJobObject(job, 1);

    public int StopAndReap()
    {
        RequestStop();
        job.Dispose(); // Fallback even if TerminateJobObject failed.
        if (WaitForSingleObject(process, 3000) != 0)
            throw new InvalidOperationException("Decoder was not reaped within 3 s; refusing to switch or retry.");
        Check(GetExitCodeProcess(process, out var code));
        return unchecked((int)code);
    }

    public void Dispose()
    {
        job.Dispose();
        Pcm.Dispose();
        Errors.Dispose();
        process.Dispose();
    }

    private static void Check(bool success)
    {
        if (!success) throw new Win32Exception(Marshal.GetLastWin32Error());
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityAttributes { public int Length; public IntPtr Descriptor; public int Inherit; }

    [StructLayout(LayoutKind.Sequential)]
    private struct StartupInfoEx
    {
        public int Size;
        public IntPtr Reserved, Desktop, Title;
        public int X, Y, XSize, YSize, XCount, YCount, Fill, Flags;
        public short ShowWindow, ReservedSize;
        public IntPtr Reserved2, StdIn, StdOut, StdErr, Attributes;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInformation { public IntPtr Process, Thread; public int ProcessId, ThreadId; }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern SafeFileHandle CreateJobObject(IntPtr security, string? name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(SafeFileHandle job, int type, byte[] info, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateJobObject(SafeFileHandle job, uint exitCode);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CreatePipe(out SafeFileHandle read, out SafeFileHandle write, ref SecurityAttributes security, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetHandleInformation(SafeFileHandle handle, uint mask, uint flags);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern SafeFileHandle CreateFile(string name, uint access, uint share, ref SecurityAttributes security,
        uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref nuint bytes);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, nuint attribute, IntPtr value, nuint size,
        IntPtr previousValue, IntPtr returnSize);
    [DllImport("kernel32.dll")]
    private static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CreateProcess(string app, StringBuilder command, IntPtr processAttributes, IntPtr threadAttributes,
        bool inherit, uint flags, byte[] environment, string? cwd, ref StartupInfoEx startup, out ProcessInformation created);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint WaitForSingleObject(SafeFileHandle handle, uint milliseconds);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetExitCodeProcess(SafeFileHandle process, out uint exitCode);
}
