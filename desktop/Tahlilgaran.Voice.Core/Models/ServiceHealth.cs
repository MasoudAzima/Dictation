using System.Text.Json.Serialization;

namespace Tahlilgaran.Voice.Core.Models;

public sealed record ServiceHealth
{
    [JsonPropertyName("status")] public required string Status { get; init; }
    [JsonPropertyName("model")] public required string Model { get; init; }
    [JsonPropertyName("device")] public required string Device { get; init; }
    [JsonPropertyName("queue")] public int Queue { get; init; }
}
