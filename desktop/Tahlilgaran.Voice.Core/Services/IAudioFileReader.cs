using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

public interface IAudioFileReader
{
    Task<AudioClip> ReadAsync(string path, CancellationToken cancellationToken);
}
