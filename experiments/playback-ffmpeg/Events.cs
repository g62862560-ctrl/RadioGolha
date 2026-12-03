using System.Text.Json;

internal static class Events
{
    private static readonly object Gate = new();
    // Configure once before playback starts. The caller owns the writer.
    public static TextWriter Writer { get; set; } = Console.Out;

    public static void Log(string kind, object? fields = null)
    {
        var row = new Dictionary<string, object?> { ["event"] = kind, ["utc"] = DateTimeOffset.UtcNow, ["pid"] = Environment.ProcessId };
        if (fields is not null)
            foreach (var field in fields.GetType().GetProperties()) row.Add(field.Name, field.GetValue(fields));
        lock (Gate)
        {
            Writer.WriteLine(JsonSerializer.Serialize(row));
            Writer.Flush();
        }
    }
}
