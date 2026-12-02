namespace RadioGolha;

internal static class Profile
{
    private static readonly string ProductionCopyPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RadioGolha.FfmpegExperiment");

    public static string? TestProfile { get; set; }
    private static string DirectoryPath => TestProfile ?? ProductionCopyPath;

    public static string FileFor(string name) => Path.Combine(DirectoryPath, name);

    public static void ImportProductionFiles()
    {
        try
        {
            Directory.CreateDirectory(DirectoryPath);
            if (TestProfile is not null) return;
            var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            foreach (var name in new[] { ".radio_golha_url", ".radio_golha_settings.json", ".radio_golha_stations.json" })
            {
                var destination = FileFor(name);
                var source = Path.Combine(home, name);
                if (!File.Exists(destination) && File.Exists(source))
                    File.Copy(source, destination, overwrite: false);
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
