using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

/// <summary>Uses the same /v1 multipart contract as integration/samples/SttClient.cs.</summary>
public sealed class TranscriptionClient(IHttpClientFactory httpClientFactory) : ITranscriptionClient
{
    public const string ClientName = "SpeechApi";

    public async Task<ServiceHealth> CheckHealthAsync(ConnectionSettings settings, CancellationToken cancellationToken)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(settings.GetBaseAddress(), "v1/health"));
        using var response = await SendAsync(request, Math.Min(settings.TimeoutSeconds, 10), cancellationToken);
        await EnsureSuccessAsync(response, cancellationToken);
        var health = await ReadJsonAsync<ServiceHealth>(response, cancellationToken);
        if (health.Status != "ok") throw new VoiceClientException("ServiceUnavailable");
        return health;
    }

    public async Task VerifyKeyAsync(ConnectionSettings settings, CancellationToken cancellationToken)
    {
        // /v1 authenticates before rejecting an empty upload. No patient data or GPU work is needed.
        using var request = CreateTranscriptionRequest(settings, new AudioClip([], "audio/wav"), "fa", false);
        using var response = await SendAsync(request, Math.Min(settings.TimeoutSeconds, 10), cancellationToken);
        if (response.StatusCode == HttpStatusCode.BadRequest)
        {
            var error = await ReadErrorAsync(response, cancellationToken);
            if (error.Code == "invalid_request") return;
            throw error;
        }
        if (!response.IsSuccessStatusCode) throw await ReadErrorAsync(response, cancellationToken);
        throw new VoiceClientException("UnexpectedResponse");
    }

    public async Task<TranscriptionResult> TranscribeAsync(ConnectionSettings settings, AudioClip clip,
        string language, bool applyCorrections, CancellationToken cancellationToken)
    {
        clip.Validate();
        if (language is not ("fa" or "en")) throw new VoiceClientException("InvalidLanguage");
        using var request = CreateTranscriptionRequest(settings, clip, language, applyCorrections);
        using var response = await SendAsync(request, settings.TimeoutSeconds, cancellationToken);
        await EnsureSuccessAsync(response, cancellationToken);
        var result = await ReadJsonAsync<TranscriptionResult>(response, cancellationToken);
        if (result.Text is null || result.RawText is null || result.Language is null || result.RequestId is null)
            throw new VoiceClientException("UnexpectedResponse");
        return result;
    }

    private static HttpRequestMessage CreateTranscriptionRequest(ConnectionSettings settings, AudioClip clip,
        string language, bool applyCorrections)
    {
        var address = settings.GetBaseAddress();
        settings.ValidateApiKey();
        var request = new HttpRequestMessage(HttpMethod.Post, new Uri(address, "v1/transcribe"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", settings.ApiKey);
        var form = new MultipartFormDataContent();
        var audio = new ByteArrayContent(clip.Data);
        audio.Headers.ContentType = new MediaTypeHeaderValue(clip.MediaType);
        form.Add(audio, "file", "audio" + GetExtension(clip.MediaType));
        form.Add(new StringContent(language), "language");
        form.Add(new StringContent(applyCorrections ? "true" : "false"), "apply_corrections");
        request.Content = form;
        return request;
    }

    private async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, int timeoutSeconds,
        CancellationToken cancellationToken)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(timeoutSeconds));
        using var client = httpClientFactory.CreateClient(ClientName);
        try
        {
            return await client.SendAsync(request, HttpCompletionOption.ResponseContentRead, timeout.Token);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            throw new VoiceClientException("Timeout");
        }
        catch (HttpRequestException) { throw new VoiceClientException("NetworkError"); }
    }

    private static async Task EnsureSuccessAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        if (!response.IsSuccessStatusCode) throw await ReadErrorAsync(response, cancellationToken);
    }

    private static async Task<T> ReadJsonAsync<T>(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        try
        {
            return await response.Content.ReadFromJsonAsync<T>(cancellationToken)
                ?? throw new VoiceClientException("UnexpectedResponse");
        }
        catch (JsonException) { throw new VoiceClientException("UnexpectedResponse"); }
        catch (NotSupportedException) { throw new VoiceClientException("UnexpectedResponse"); }
    }

    private static async Task<VoiceClientException> ReadErrorAsync(HttpResponseMessage response,
        CancellationToken cancellationToken)
    {
        string? code = null;
        string? requestId = response.Headers.TryGetValues("X-Request-Id", out var values) ? values.FirstOrDefault() : null;
        try
        {
            using var document = await JsonDocument.ParseAsync(await response.Content.ReadAsStreamAsync(cancellationToken),
                cancellationToken: cancellationToken);
            if (document.RootElement.ValueKind == JsonValueKind.Object
                && document.RootElement.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.Object)
            {
                if (error.TryGetProperty("code", out var value) && value.ValueKind == JsonValueKind.String) code = value.GetString();
                if (error.TryGetProperty("request_id", out value) && value.ValueKind == JsonValueKind.String) requestId = value.GetString();
            }
        }
        catch (JsonException) { /* Untrusted proxy bodies are replaced by a local error message. */ }
        code ??= response.StatusCode switch
        {
            HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden => "unauthorized",
            HttpStatusCode.TooManyRequests => "rate_limited",
            HttpStatusCode.ServiceUnavailable => "server_busy",
            _ => "UnexpectedResponse",
        };
        if (code is not ("unauthorized" or "invalid_request" or "payload_too_large" or "audio_too_long"
            or "unsupported_audio" or "rate_limited" or "server_busy" or "internal_error")) code = "UnexpectedResponse";
        var retryAfter = response.Headers.RetryAfter?.Delta;
        return new VoiceClientException(code, SafeRequestId(requestId),
            retryAfter.HasValue ? Math.Clamp((int)retryAfter.Value.TotalSeconds, 1, 600) : null);
    }

    private static string? SafeRequestId(string? value) => value is { Length: > 0 and <= 64 }
        && value.All(character => char.IsAsciiLetterOrDigit(character) || character is '-' or '_') ? value : null;

    private static string GetExtension(string mediaType) => mediaType switch
    {
        "audio/wav" => ".wav", "audio/mpeg" => ".mp3", "audio/mp4" => ".m4a",
        "audio/ogg" => ".ogg", "audio/flac" => ".flac", "audio/webm" => ".webm", _ => ".audio",
    };
}
