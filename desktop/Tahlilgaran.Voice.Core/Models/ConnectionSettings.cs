using System.Net;

namespace Tahlilgaran.Voice.Core.Models;

public sealed record ConnectionSettings
{
    public string ServerUrl { get; init; } = "https://stt-server:8443/";
    public string ApiKey { get; init; } = "";
    public int TimeoutSeconds { get; init; } = 180;
    public bool AllowHttp { get; init; }

    public Uri GetBaseAddress()
    {
        if (!Uri.TryCreate(ServerUrl.Trim(), UriKind.Absolute, out var address)
            || address.Scheme is not ("https" or "http")
            || !string.IsNullOrEmpty(address.UserInfo)
            || !string.IsNullOrEmpty(address.Query)
            || !string.IsNullOrEmpty(address.Fragment))
            throw new VoiceClientException("InvalidAddress");

        if (address.Scheme == "http" && !address.IsLoopback && !AllowHttp)
            throw new VoiceClientException("HttpConsentRequired");

        if (TimeoutSeconds is < 10 or > 600)
            throw new VoiceClientException("InvalidTimeout");

        return new Uri(address.AbsoluteUri.TrimEnd('/') + "/");
    }

    public void ValidateApiKey()
    {
        if (string.IsNullOrWhiteSpace(ApiKey)
            || ApiKey.Length > 512 || ApiKey.Any(char.IsWhiteSpace)
            || ApiKey.Any(character => character is < '!' or > '~'))
            throw new VoiceClientException("InvalidKey");
    }

    // Do not include credentials when a settings object is inspected or logged.
    public override string ToString() => nameof(ConnectionSettings);
}
