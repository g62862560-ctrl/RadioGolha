namespace RadioGolha;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        Events.Writer = TextWriter.Null;
        if (args is ["--test-profile", var profile, "--diagnostics", var log] &&
            Path.IsPathFullyQualified(profile) && Path.IsPathFullyQualified(log))
        {
            Profile.TestProfile = profile;
            try
            {
                using var diagnostics = new StreamWriter(new FileStream(log, FileMode.CreateNew, FileAccess.Write, FileShare.Read));
                Events.Writer = diagnostics;
                Run();
            }
            catch (IOException) { return 2; }
            catch (UnauthorizedAccessException) { return 2; }
        }
        else if (args.Length == 0) Run();
        else return 2;
        return 0;
    }

    private static void Run()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new RadioApp());
    }
}
