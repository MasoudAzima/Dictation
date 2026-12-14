using System.Buffers.Binary;
using System.IO;
using System.Security.Cryptography;
using NAudio.Wave;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Services;

namespace Tahlilgaran.Voice.Services;

public sealed class MicrophoneRecorder : IAudioRecorder
{
    private readonly object _gate = new();
    private readonly SemaphoreSlim _singleRecording = new(1, 1);
    private WaveInEvent? _input;
    private MemoryStream? _pcm;
    private TaskCompletionSource<AudioClip>? _completion;
    private IProgress<RecordingProgress>? _progress;
    private Timer? _stopTimeout;
    private bool _hasSignal;
    private bool _disposed;

    public IReadOnlyList<MicrophoneDevice> GetDevices()
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        return Enumerable.Range(0, WaveInEvent.DeviceCount)
            .Select(index => new MicrophoneDevice(index, WaveInEvent.GetCapabilities(index).ProductName)).ToArray();
    }

    public async Task<AudioClip> RecordAsync(int deviceId, IProgress<RecordingProgress> progress,
        CancellationToken cancellationToken)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (!await _singleRecording.WaitAsync(0, cancellationToken)) throw new VoiceClientException("MicrophoneError");
        AudioClip? clip = null;
        try
        {
            Start(deviceId, progress);
            using var registration = cancellationToken.Register(Stop);
            var completion = _completion ?? throw new VoiceClientException("MicrophoneError");
            clip = await completion.Task;
            cancellationToken.ThrowIfCancellationRequested();
            return clip;
        }
        catch (OperationCanceledException) { clip?.Dispose(); throw; }
        catch (VoiceClientException) { throw; }
        catch (Exception) { throw new VoiceClientException("MicrophoneError"); }
        finally { ReleaseCapture(); _singleRecording.Release(); }
    }

    private void Start(int deviceId, IProgress<RecordingProgress> progress)
    {
        lock (_gate)
        {
            if (deviceId < 0 || deviceId >= WaveInEvent.DeviceCount) throw new VoiceClientException("NoMicrophone");
            _progress = progress;
            _hasSignal = false;
            _completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
            _pcm = new MemoryStream(PcmWaveEncoder.BytesPerSecond * AudioClip.MaxSeconds);
            _input = new WaveInEvent
            {
                DeviceNumber = deviceId, WaveFormat = new WaveFormat(PcmWaveEncoder.SampleRate, 16, 1),
                BufferMilliseconds = 100, NumberOfBuffers = 3,
            };
            _input.DataAvailable += OnDataAvailable;
            _input.RecordingStopped += OnRecordingStopped;
            _input.StartRecording();
        }
    }

    private void OnDataAvailable(object? sender, WaveInEventArgs arguments)
    {
        bool reachedLimit;
        lock (_gate)
        {
            if (_pcm is null || _completion?.Task.IsCompleted != false) return;
            var available = PcmWaveEncoder.BytesPerSecond * AudioClip.MaxSeconds - (int)_pcm.Length;
            var count = Math.Min(available, arguments.BytesRecorded) & ~1;
            _pcm.Write(arguments.Buffer, 0, count);
            var level = GetLevel(arguments.Buffer.AsSpan(0, count));
            _hasSignal |= level >= 0.001;
            _progress?.Report(new RecordingProgress(level, (double)_pcm.Length / PcmWaveEncoder.BytesPerSecond));
            reachedLimit = _pcm.Length >= PcmWaveEncoder.BytesPerSecond * AudioClip.MaxSeconds;
        }
        if (reachedLimit) Stop();
    }

    private void OnRecordingStopped(object? sender, StoppedEventArgs arguments)
    {
        lock (_gate)
        {
            if (_completion is null || _completion.Task.IsCompleted || _pcm is null) return;
            if (arguments.Exception is not null) { _completion.TrySetException(new VoiceClientException("MicrophoneError")); return; }
            if (_pcm.Length == 0) { _completion.TrySetException(new VoiceClientException("EmptyAudio")); return; }
            var wav = PcmWaveEncoder.Encode(_pcm.GetBuffer().AsSpan(0, (int)_pcm.Length));
            _completion.TrySetResult(new AudioClip(wav, "audio/wav", (double)_pcm.Length / PcmWaveEncoder.BytesPerSecond, _hasSignal));
        }
    }

    public void Stop()
    {
        lock (_gate)
        {
            if (_input is null || _completion?.Task.IsCompleted != false) return;
            // A disconnected driver must not leave the UI waiting forever for RecordingStopped.
            _stopTimeout ??= new Timer(_ => FailStop(), null, TimeSpan.FromSeconds(5), Timeout.InfiniteTimeSpan);
            try { _input.StopRecording(); }
            catch (Exception) { _completion.TrySetException(new VoiceClientException("MicrophoneError")); }
        }
    }

    private void FailStop()
    {
        lock (_gate) _completion?.TrySetException(new VoiceClientException("MicrophoneError"));
    }

    private void ReleaseCapture()
    {
        WaveInEvent? input;
        lock (_gate)
        {
            input = _input;
            _input = null;
            if (input is not null) { input.DataAvailable -= OnDataAvailable; input.RecordingStopped -= OnRecordingStopped; }
            _stopTimeout?.Dispose();
            _stopTimeout = null;
            if (_pcm is not null) { CryptographicOperations.ZeroMemory(_pcm.GetBuffer()); _pcm.Dispose(); }
            _pcm = null;
            _progress = null;
        }
        input?.Dispose();
    }

    private static double GetLevel(ReadOnlySpan<byte> pcm)
    {
        if (pcm.IsEmpty) return 0;
        double sum = 0;
        for (var offset = 0; offset + 1 < pcm.Length; offset += 2)
        {
            var sample = BinaryPrimitives.ReadInt16LittleEndian(pcm[offset..]) / 32768.0;
            sum += sample * sample;
        }
        return Math.Sqrt(sum / (pcm.Length / 2));
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        Stop();
        lock (_gate) _completion?.TrySetCanceled();
        ReleaseCapture();
    }
}
