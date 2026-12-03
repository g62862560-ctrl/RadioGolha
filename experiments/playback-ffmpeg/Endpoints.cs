using System.Net;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;

internal static class Endpoints
{
    private const string Golha = "mms://www.radiogolha.net/RadioGolha";
    private const string Iran = "https://stream.radiojar.com/iintl_c";

    public sealed record Preset([property: JsonPropertyName("name")] string Name,
        [property: JsonPropertyName("url")] string Url, [property: JsonPropertyName("favorite")] bool Favorite);

    public static IReadOnlyList<Preset> ReadPresets()
    {
        using var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("radios.json")!;
        return Array.AsReadOnly(JsonSerializer.Deserialize<Preset[]>(resource)!);
    }

    public static string[] Attempts(string source)
    {
        if (source == Golha)
            return ["mmsh://www.radiogolha.net:8080/RadioGolha", "mmst://www.radiogolha.net/RadioGolha"];
        var normalized = Validate(source);
        return [normalized, normalized];
    }

    public static string Validate(string source)
    {
        if (string.IsNullOrEmpty(source) || source.Any(c => char.IsControl(c) || char.IsWhiteSpace(c)) ||
            source.IndexOfAny(['\\', '"', '#']) >= 0 ||
            !Uri.TryCreate(source, UriKind.Absolute, out var uri) || uri.Host.Length == 0 ||
            uri.UserInfo.Length != 0 || uri.Scheme is not ("http" or "https" or "mmsh" or "mmst"))
            throw new ArgumentException("Use an uncredentialed HTTP(S), MMSH or MMST URL, or the exact Golha mms preset.");
        if (!source.AsSpan(uri.Scheme.Length).StartsWith("://"))
            throw new ArgumentException("Use an uncredentialed URL with an explicit scheme and host.");
        var authority = source.AsSpan(uri.Scheme.Length + 3);
        var tail = authority.IndexOfAny('/', '?');
        if ((tail < 0 ? authority : authority[..tail]).Contains('@'))
            throw new ArgumentException("Use an uncredentialed URL with an explicit scheme and host.");
        // FFmpeg protocol selection is case-sensitive. Preserve the explicit host, path, query and port.
        return uri.Scheme + source[uri.Scheme.Length..];
    }

    public static string[] DecoderArguments(string source, CancellationToken token)
    {
        bool iran = source == Iran;
        if (iran) source = ResolveIranRedirect(token);
        var scheme = new Uri(source).Scheme;
        var whitelist = scheme switch
        {
            "https" => "https,tls,tcp",
            "http" => "http,https,tls,tcp",
            "mmsh" => "mmsh,http,tcp",
            "mmst" => "mmst,tcp",
            _ => throw new InvalidOperationException("Unsupported transport.")
        };
        var args = new List<string> { "-hide_banner", "-nostdin", "-loglevel", "warning", "-xerror",
            "-rw_timeout", "15000000", "-protocol_whitelist", whitelist };
        if (scheme is "http" or "https")
        {
            args.AddRange(["-max_redirects", iran ? "0" : "3"]);
            // Plain HTTP rejects this unused native option; upgrades rely on the pinned Schannel build's verify-on default.
            if (scheme == "https") args.AddRange(["-tls_verify", "1"]);
        }
        args.AddRange(["-i", source, "-map", "0:a:0", "-vn", "-sn", "-dn", "-ar", "48000", "-ac", "2",
            "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"]);
        return args.ToArray();
    }

    private static string ResolveIranRedirect(CancellationToken token)
    {
        // One verified HTTPS request. Allow this exact seed to downgrade only to a RadioJar edge
        // for the original station path. FFmpeg may not follow any further redirects for this run.
        using var handler = new SocketsHttpHandler { AllowAutoRedirect = false, UseProxy = false, UseCookies = false };
        using var http = new HttpClient(handler);
        using var response = http.GetAsync(Iran, HttpCompletionOption.ResponseHeadersRead, token).GetAwaiter().GetResult();
        if (response.IsSuccessStatusCode) return Iran;
        var location = response.Headers.Location;
        if (response.StatusCode is not (HttpStatusCode.MovedPermanently or HttpStatusCode.Redirect or
                HttpStatusCode.SeeOther or HttpStatusCode.TemporaryRedirect or HttpStatusCode.PermanentRedirect) ||
            location is null || !location.IsAbsoluteUri || location.Scheme is not ("http" or "https") ||
            !location.IsDefaultPort || location.UserInfo.Length != 0 || location.Fragment.Length != 0 ||
            !System.Text.RegularExpressions.Regex.IsMatch(location.IdnHost, @"\An[0-9a-f]{2}\.radiojar\.com\z") ||
            location.AbsolutePath != "/iintl_c")
            throw new HttpRequestException("Iran International did not return an allowed RadioJar redirect.");
        return location.AbsoluteUri;
    }
}
