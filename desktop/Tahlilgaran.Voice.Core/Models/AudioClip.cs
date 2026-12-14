using System.Security.Cryptography;

namespace Tahlilgaran.Voice.Core.Models;

/// <summary>Audio lives in memory and is cleared when released; it is never written to disk.</summary>
public sealed class AudioClip(byte[] data, string mediaType, double? durationSeconds = null, bool hasSignal = true) : IDisposable
{
    public const int MaxBytes = 25 * 1024 * 1024;
    public const int MaxSeconds = 120;
    public byte[] Data { get; } = data;
    public string MediaType { get; } = mediaType;
    public double? DurationSeconds { get; } = durationSeconds;
    public bool HasSignal { get; } = hasSignal;
    public bool IsDisposed { get; private set; }

    public void Validate()
    {
        ObjectDisposedException.ThrowIf(IsDisposed, this);
        if (Data.Length == 0) throw new VoiceClientException("EmptyAudio");
        if (Data.Length > MaxBytes) throw new VoiceClientException("payload_too_large");
        if (DurationSeconds > MaxSeconds) throw new VoiceClientException("audio_too_long");
    }

    public void Dispose()
    {
        if (IsDisposed) return;
        CryptographicOperations.ZeroMemory(Data);
        IsDisposed = true;
    }
}
