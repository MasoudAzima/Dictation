using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

public interface IAudioRecorder : IDisposable
{
    IReadOnlyList<MicrophoneDevice> GetDevices();
    Task<AudioClip> RecordAsync(int deviceId, IProgress<RecordingProgress> progress, CancellationToken cancellationToken);
    void Stop();
}
