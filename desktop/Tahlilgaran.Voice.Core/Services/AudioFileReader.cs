using System.Security.Cryptography;
using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

public sealed class AudioFileReader : IAudioFileReader
{
    public async Task<AudioClip> ReadAsync(string path, CancellationToken cancellationToken)
    {
        var mediaType = Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".wav" => "audio/wav", ".mp3" => "audio/mpeg", ".m4a" or ".mp4" => "audio/mp4",
            ".ogg" => "audio/ogg", ".webm" => "audio/webm", ".flac" => "audio/flac",
            _ => throw new VoiceClientException("unsupported_audio"),
        };
        await using var file = new FileStream(Path.GetFullPath(path), FileMode.Open, FileAccess.Read, FileShare.Read,
            81920, FileOptions.Asynchronous | FileOptions.SequentialScan);
        if (file.Length == 0) throw new VoiceClientException("EmptyAudio");
        if (file.Length > AudioClip.MaxBytes) throw new VoiceClientException("payload_too_large");
        var data = new byte[checked((int)file.Length)];
        try { await file.ReadExactlyAsync(data, cancellationToken); }
        catch { CryptographicOperations.ZeroMemory(data); throw; }
        return new AudioClip(data, mediaType);
    }
}
