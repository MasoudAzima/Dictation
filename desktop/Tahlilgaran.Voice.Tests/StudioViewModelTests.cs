using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Resources;
using Tahlilgaran.Voice.Core.Services;
using Tahlilgaran.Voice.Core.ViewModels;
using Xunit;

namespace Tahlilgaran.Voice.Tests;

public sealed class StudioViewModelTests
{
    [Fact]
    public async Task EndingRecordingAutomaticallyConvertsExactlyOnceAndReleasesAudio()
    {
        var services = new TestServices();
        using var model = await services.CreateAsync();
        var changedProperties = new List<string?>();
        model.PropertyChanged += (_, args) => changedProperties.Add(args.PropertyName);
        model.Language = "en";
        model.ApplyCorrections = false;
        var operation = model.StartRecordingCommand.ExecuteAsync(null);
        await services.RecordingStarted.Task;
        Assert.True(model.IsRecording);
        Assert.True(model.CanCancel);
        Assert.Contains(nameof(StudioViewModel.CanCancel), changedProperties);
        Assert.True(model.Connection.IsLocked);
        Assert.False(model.OpenFileCommand.CanExecute(null));
        model.StopRecordingCommand.Execute(null);
        await operation;
        Assert.Equal(1, services.Transcriptions);
        Assert.Equal("en", services.LastLanguage);
        Assert.False(services.LastCorrections);
        Assert.Equal("Synthetic test speech.", model.Text);
        Assert.True(services.LastClip?.IsDisposed);
        Assert.False(model.CanRetry);
        Assert.True(model.IsIdle);
        Assert.False(model.CanCancel);
    }

    [Fact]
    public async Task SilentRecordingsAreNotSentToTheApi()
    {
        var services = new TestServices { HasSignal = false };
        using var model = await services.CreateAsync();
        var operation = model.StartRecordingCommand.ExecuteAsync(null);
        await services.RecordingStarted.Task;
        model.StopRecordingCommand.Execute(null);
        await operation;
        Assert.Equal(0, services.Transcriptions);
        Assert.Equal(UiText.Get("NoSignal"), model.Status);
        Assert.True(model.HasError);
        Assert.False(model.CanRetry);
    }

    [Fact]
    public async Task NetworkFailureKeepsOnlyAnInMemoryClipForRetry()
    {
        var services = new TestServices { TranscriptionError = new VoiceClientException("NetworkError") };
        using var model = await services.CreateAsync();
        var operation = model.StartRecordingCommand.ExecuteAsync(null);
        await services.RecordingStarted.Task;
        model.StopRecordingCommand.Execute(null);
        await operation;
        Assert.True(model.CanRetry);
        Assert.False(services.LastClip?.IsDisposed);
        services.TranscriptionError = null;
        await model.RetryCommand.ExecuteAsync(null);
        Assert.Equal(2, services.Transcriptions);
        Assert.True(services.LastClip?.IsDisposed);
        Assert.False(model.CanRetry);
        Assert.False(model.HasError);
    }

    [Fact]
    public async Task CancellingRecordingDoesNotSendAudioAndUnlocksTheForm()
    {
        var services = new TestServices();
        using var model = await services.CreateAsync();
        var operation = model.StartRecordingCommand.ExecuteAsync(null);
        await services.RecordingStarted.Task;
        model.CancelCommand.Execute(null);
        await operation;
        Assert.Equal(0, services.Transcriptions);
        Assert.True(model.IsIdle);
        Assert.False(model.Connection.IsLocked);
        Assert.Equal(UiText.Get("Cancelled"), model.Status);
    }

    [Fact]
    public async Task InvalidTimeoutTextCannotSilentlyUseThePreviousValue()
    {
        var services = new TestServices();
        using var model = await services.CreateAsync();
        model.Connection.TimeoutSeconds = "not a number";
        await model.StartRecordingCommand.ExecuteAsync(null);
        Assert.False(services.RecordingStarted.Task.IsCompleted);
        Assert.Equal(UiText.Get("InvalidTimeout"), model.Status);
    }

    [Fact]
    public async Task InvalidConnectionDoesNotOpenTheMicrophone()
    {
        var services = new TestServices();
        using var model = await services.CreateAsync();
        model.Connection.ApiKey = "";
        await model.StartRecordingCommand.ExecuteAsync(null);
        Assert.False(services.RecordingStarted.Task.IsCompleted);
        Assert.True(model.HasError);
        Assert.True(model.IsIdle);
    }

    [Fact]
    public async Task SelectingAFileConvertsItAndDoesNotNeedAMicrophone()
    {
        var services = new TestServices { HasDevice = false };
        using var model = await services.CreateAsync();
        Assert.False(model.StartRecordingCommand.CanExecute(null));
        await model.OpenFileCommand.ExecuteAsync(null);
        Assert.Equal(1, services.Transcriptions);
        Assert.Equal("Synthetic test speech.", model.Text);
        Assert.True(services.LastClip?.IsDisposed);
    }

    [Fact]
    public async Task HealthAloneDoesNotCountAsAValidConnection()
    {
        var services = new TestServices { KeyError = new VoiceClientException("unauthorized") };
        using var model = await services.CreateAsync();
        await model.Connection.TestConnectionCommand.ExecuteAsync(null);
        Assert.False(model.Connection.IsConnected);
        Assert.True(model.Connection.HasError);
        services.KeyError = null;
        await model.Connection.TestConnectionCommand.ExecuteAsync(null);
        Assert.True(model.Connection.IsConnected);
        model.Connection.ServerUrl = "https://another-server.internal/";
        Assert.False(model.Connection.IsConnected);
    }

    [Fact]
    public async Task ClearingTheFormDisposesAFailedClipAndRemovesText()
    {
        var services = new TestServices { TranscriptionError = new VoiceClientException("server_busy") };
        using var model = await services.CreateAsync();
        await model.OpenFileCommand.ExecuteAsync(null);
        Assert.True(model.CanRetry);
        model.Text = "Private text in memory";
        model.ClearCommand.Execute(null);
        Assert.True(services.LastClip?.IsDisposed);
        Assert.Empty(model.Text);
        Assert.False(model.CanRetry);
    }

    private sealed class TestServices : ISettingsStore, ITranscriptionClient, IAudioRecorder, IAudioFileReader, IUserInteraction
    {
        public bool HasSignal { get; init; } = true;
        public bool HasDevice { get; init; } = true;
        public VoiceClientException? TranscriptionError { get; set; }
        public VoiceClientException? KeyError { get; set; }
        public int Transcriptions { get; private set; }
        public string? LastLanguage { get; private set; }
        public bool LastCorrections { get; private set; }
        public AudioClip? LastClip { get; private set; }
        public TaskCompletionSource RecordingStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        private readonly TaskCompletionSource<AudioClip> _recording = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public async Task<StudioViewModel> CreateAsync()
        {
            var connection = new ConnectionViewModel(this, this, this);
            var model = new StudioViewModel(connection, this, this, this, this);
            await model.InitializeAsync(CancellationToken.None);
            return model;
        }

        public Task<ConnectionSettings?> LoadAsync(CancellationToken cancellationToken) => Task.FromResult<ConnectionSettings?>(
            new ConnectionSettings { ServerUrl = "https://speech.internal/", ApiKey = "test-key" });
        public Task SaveAsync(ConnectionSettings settings, bool rememberKey, CancellationToken cancellationToken) => Task.CompletedTask;
        public Task<ServiceHealth> CheckHealthAsync(ConnectionSettings settings, CancellationToken cancellationToken) => Task.FromResult(
            new ServiceHealth { Status = "ok", Model = "large-v3", Device = "cuda" });
        public Task VerifyKeyAsync(ConnectionSettings settings, CancellationToken cancellationToken) =>
            KeyError is null ? Task.CompletedTask : Task.FromException(KeyError);

        public Task<TranscriptionResult> TranscribeAsync(ConnectionSettings settings, AudioClip clip, string language,
            bool applyCorrections, CancellationToken cancellationToken)
        {
            LastClip = clip;
            LastLanguage = language;
            LastCorrections = applyCorrections;
            Transcriptions++;
            if (TranscriptionError is not null) return Task.FromException<TranscriptionResult>(TranscriptionError);
            return Task.FromResult(new TranscriptionResult
            {
                Text = "Synthetic test speech.", RawText = "Synthetic test speech.", Language = language,
                DurationSeconds = 3, LatencyMilliseconds = 100, RequestId = "synthetic",
            });
        }

        public IReadOnlyList<MicrophoneDevice> GetDevices() => HasDevice ? [new(0, "Synthetic microphone")] : [];
        public async Task<AudioClip> RecordAsync(int deviceId, IProgress<RecordingProgress> progress, CancellationToken cancellationToken)
        {
            RecordingStarted.TrySetResult();
            return await _recording.Task.WaitAsync(cancellationToken);
        }
        public void Stop() => _recording.TrySetResult(new AudioClip(new byte[32000], "audio/wav", 1, HasSignal));
        public Task<AudioClip> ReadAsync(string path, CancellationToken cancellationToken) => Task.FromResult(new AudioClip(new byte[32], "audio/wav"));
        public string? ChooseAudioFile() => "synthetic.wav";
        public Task CopyTextAsync(string text) => Task.CompletedTask;
        public void Dispose() { }
    }
}
