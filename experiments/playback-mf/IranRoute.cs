using System.Text.RegularExpressions;

static class IranRoute
{
    public const string Seed = "https://stream.radiojar.com/iintl_c";

    public static string Upgrade(Uri? edge)
    {
        if (edge is null || !edge.IsAbsoluteUri || edge.Scheme is not ("http" or "https") ||
            !edge.IsDefaultPort || edge.UserInfo.Length != 0 || edge.Fragment.Length != 0 ||
            edge.AbsolutePath != "/iintl_c" ||
            !Regex.IsMatch(edge.IdnHost, @"\An[0-9a-f]{2}\.radiojar\.com\z", RegexOptions.CultureInvariant))
            throw new InvalidDataException("Iran redirect outside the Radiojar edge policy");
        return new UriBuilder(edge) { Scheme = "https", Port = -1 }.Uri.AbsoluteUri;
    }

    public static async Task<string> Resolve(string location, CancellationToken token)
    {
        if (location != Seed) return location;
        using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
        using var response = await client.GetAsync(Seed, HttpCompletionOption.ResponseHeadersRead, token);
        if ((int)response.StatusCode is not (301 or 302 or 303 or 307 or 308))
            throw new InvalidDataException($"Expected an Iran Radiojar redirect, got {(int)response.StatusCode}");
        var upgraded = Upgrade(response.Headers.Location);
        Log.Line($"iran-route {(int)response.StatusCode} {response.Headers.Location!.Scheme} -> https://{new Uri(upgraded).Host}/iintl_c");
        return upgraded;
    }

    public static void Check()
    {
        if (Upgrade(new Uri("http://n0b.radiojar.com/iintl_c?rj-ttl=5&rj-tok=abc")) !=
            "https://n0b.radiojar.com/iintl_c?rj-ttl=5&rj-tok=abc") throw new Exception("Upgrade lost signed query");
        foreach (var bad in new[] { "http://evil.example/iintl_c", "http://n04.radiojar.com.evil.example/iintl_c",
                     "http://user@n04.radiojar.com/iintl_c", "http://n04.radiojar.com:8080/iintl_c",
                     "http://n04.radiojar.com/other", "http://n04.radiojar.com/iintl_c#x", "/iintl_c" })
        {
            try { Upgrade(new Uri(bad, UriKind.RelativeOrAbsolute)); }
            catch (InvalidDataException) { continue; }
            throw new Exception($"Accepted unexpected edge: {bad}");
        }
    }
}
