namespace Tahlilgaran.Voice.Core.Models;

public sealed class VoiceClientException(string code, string? requestId = null, int? retryAfterSeconds = null)
    : Exception(code)
{
    public string Code { get; } = code;
    public string? RequestId { get; } = requestId;
    public int? RetryAfterSeconds { get; } = retryAfterSeconds;
}
