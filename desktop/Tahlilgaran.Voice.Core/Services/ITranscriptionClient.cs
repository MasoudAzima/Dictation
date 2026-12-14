using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

public interface ITranscriptionClient
{
    Task<ServiceHealth> CheckHealthAsync(ConnectionSettings settings, CancellationToken cancellationToken);
    Task VerifyKeyAsync(ConnectionSettings settings, CancellationToken cancellationToken);
    Task<TranscriptionResult> TranscribeAsync(ConnectionSettings settings, AudioClip clip, string language,
        bool applyCorrections, CancellationToken cancellationToken);
}
