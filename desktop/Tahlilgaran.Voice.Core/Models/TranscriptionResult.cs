using System.Text.Json.Serialization;

namespace Tahlilgaran.Voice.Core.Models;

public sealed record TranscriptionResult
{
    [JsonPropertyName("text")] public required string Text { get; init; }
    [JsonPropertyName("raw_text")] public required string RawText { get; init; }
    [JsonPropertyName("language")] public required string Language { get; init; }
    [JsonPropertyName("duration_sec")] public double DurationSeconds { get; init; }
    [JsonPropertyName("latency_ms")] public int LatencyMilliseconds { get; init; }
    [JsonPropertyName("request_id")] public required string RequestId { get; init; }

    public override string ToString() => nameof(TranscriptionResult);
}
