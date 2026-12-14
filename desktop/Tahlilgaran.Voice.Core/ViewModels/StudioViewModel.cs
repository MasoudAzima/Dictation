using System.ComponentModel;
using System.Globalization;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Resources;
using Tahlilgaran.Voice.Core.Services;

namespace Tahlilgaran.Voice.Core.ViewModels;

public partial class StudioViewModel : ObservableObject, IDisposable
{
    private readonly ITranscriptionClient _client;
    private readonly IAudioRecorder _recorder;
    private readonly IAudioFileReader _files;
    private readonly IUserInteraction _interaction;
    private readonly CancellationTokenSource _lifetime = new();
    private CancellationTokenSource? _operation;
    private AudioClip? _pendingAudio;
    private TranscriptionResult? _result;

    public StudioViewModel(ConnectionViewModel connection, ITranscriptionClient client, IAudioRecorder recorder,
        IAudioFileReader files, IUserInteraction interaction)
    {
        Connection = connection;
        _client = client;
        _recorder = recorder;
        _files = files;
        _interaction = interaction;
        connection.PropertyChanged += ConnectionChanged;
    }

    public ConnectionViewModel Connection { get; }
    [ObservableProperty] private IReadOnlyList<MicrophoneDevice> _microphones = [];
    [ObservableProperty] private MicrophoneDevice? _selectedMicrophone;
    [ObservableProperty] private string _language = "fa";
    [ObservableProperty] private bool _applyCorrections = true;
    [ObservableProperty] private bool _showRaw;
    [ObservableProperty] private string _text = "";
    [ObservableProperty] private string _status = UiText.Get("Ready");
    [ObservableProperty] private string _metrics = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private double _inputLevel;
    [ObservableProperty] private string _elapsed = "00:00";
    [ObservableProperty] [NotifyCanExecuteChangedFor(nameof(StartRecordingCommand), nameof(OpenFileCommand),
        nameof(RefreshMicrophonesCommand), nameof(RetryCommand), nameof(ClearCommand), nameof(CancelCommand))]
    private bool _isBusy;
    [ObservableProperty] [NotifyCanExecuteChangedFor(nameof(StartRecordingCommand), nameof(StopRecordingCommand),
        nameof(OpenFileCommand), nameof(RefreshMicrophonesCommand), nameof(RetryCommand), nameof(ClearCommand), nameof(CancelCommand))]
    private bool _isRecording;
    [ObservableProperty] [NotifyCanExecuteChangedFor(nameof(RetryCommand))] private bool _canRetry;

    public bool CanStart => IsIdle && SelectedMicrophone is not null;
    public bool CanStop => IsRecording;
    public bool IsIdle => !IsBusy && !IsRecording && !Connection.IsBusy;
    public bool CanCancel => IsBusy || IsRecording;
    private bool CanSendAgain => IsIdle && CanRetry;

    public async Task InitializeAsync(CancellationToken cancellationToken)
    {
        await Connection.InitializeAsync(cancellationToken);
        RefreshMicrophones();
    }

    [RelayCommand(CanExecute = nameof(IsIdle))]
    private void RefreshMicrophones()
    {
        try
        {
            var previous = SelectedMicrophone?.Id;
            Microphones = _recorder.GetDevices();
            SelectedMicrophone = Microphones.FirstOrDefault(device => device.Id == previous) ?? Microphones.FirstOrDefault();
            if (SelectedMicrophone is null) SetError(new VoiceClientException("NoMicrophone"));
        }
        catch (Exception) { SetError(new VoiceClientException("MicrophoneError")); }
    }

    [RelayCommand(CanExecute = nameof(CanStart))]
    private async Task StartRecordingAsync()
    {
        if (!CanStart || SelectedMicrophone is null) return;
        await RunAsync(async cancellationToken =>
        {
            ValidateConnection();
            ClearPendingAudio();
            IsRecording = true;
            IsBusy = false;
            Elapsed = "00:00";
            Status = UiText.Get("Recording");
            try
            {
                var progress = new Progress<RecordingProgress>(UpdateProgress);
                _pendingAudio = await _recorder.RecordAsync(SelectedMicrophone.Id, progress, cancellationToken);
            }
            finally { IsRecording = false; InputLevel = 0; }
            IsBusy = true;
            if (!_pendingAudio.HasSignal) { ClearPendingAudio(); throw new VoiceClientException("NoSignal"); }
            await ConvertPendingAudioAsync(cancellationToken);
        });
    }

    [RelayCommand(CanExecute = nameof(CanStop))]
    private void StopRecording() => _recorder.Stop();

    [RelayCommand(CanExecute = nameof(IsIdle))]
    private async Task OpenFileAsync()
    {
        var path = _interaction.ChooseAudioFile();
        if (path is null) return;
        await RunAsync(async cancellationToken =>
        {
            ValidateConnection();
            ClearPendingAudio();
            try { _pendingAudio = await _files.ReadAsync(path, cancellationToken); }
            catch (IOException) { throw new VoiceClientException("FileReadError"); }
            catch (UnauthorizedAccessException) { throw new VoiceClientException("FileReadError"); }
            await ConvertPendingAudioAsync(cancellationToken);
        });
    }

    [RelayCommand(CanExecute = nameof(CanSendAgain))]
    private Task RetryAsync() => RunAsync(ConvertPendingAudioAsync);

    [RelayCommand(CanExecute = nameof(CanCancel))]
    private void Cancel() => _operation?.Cancel();

    [RelayCommand]
    private async Task CopyAsync()
    {
        if (string.IsNullOrEmpty(Text)) return;
        try { await _interaction.CopyTextAsync(Text); Status = UiText.Get("Copied"); }
        catch (Exception) { Status = UiText.Get("CopyFailed"); HasError = true; }
    }

    [RelayCommand(CanExecute = nameof(IsIdle))]
    private void Clear()
    {
        ClearPendingAudio();
        _result = null;
        Text = "";
        Metrics = "";
        HasError = false;
        Status = UiText.Get("Ready");
    }

    private async Task ConvertPendingAudioAsync(CancellationToken cancellationToken)
    {
        ValidateConnection();
        if (_pendingAudio is null) throw new VoiceClientException("EmptyAudio");
        CanRetry = false;
        Text = "";
        _result = null;
        Metrics = "";
        Status = UiText.Get("Processing");
        _result = await _client.TranscribeAsync(Connection.Snapshot(), _pendingAudio, Language, ApplyCorrections, cancellationToken);
        Text = ShowRaw ? _result.RawText : _result.Text;
        Status = UiText.Get(string.IsNullOrWhiteSpace(_result.Text) ? "NoSpeech" : "Completed");
        Metrics = string.Create(CultureInfo.InvariantCulture,
            $"{_result.DurationSeconds:0.0} s  ·  {_result.LatencyMilliseconds / 1000.0:0.00} s  ·  {_result.RequestId}");
        ClearPendingAudio();
    }

    private async Task RunAsync(Func<CancellationToken, Task> operation)
    {
        if (!IsIdle || _lifetime.IsCancellationRequested) return;
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(_lifetime.Token);
        _operation = cancellation;
        IsBusy = true;
        Connection.IsLocked = true;
        HasError = false;
        try { await operation(cancellation.Token); }
        catch (OperationCanceledException) { ClearPendingAudio(); Status = UiText.Get("Cancelled"); }
        catch (Exception error) { SetError(error); CanRetry = _pendingAudio is not null; }
        finally
        {
            _operation = null;
            IsRecording = false;
            IsBusy = false;
            Connection.IsLocked = false;
        }
    }

    private void ValidateConnection()
    {
        var settings = Connection.Snapshot();
        settings.GetBaseAddress();
        settings.ValidateApiKey();
    }

    private void UpdateProgress(RecordingProgress progress)
    {
        if (!IsRecording) return;
        InputLevel = Math.Min(100, progress.Level * 1000);
        Elapsed = TimeSpan.FromSeconds(progress.DurationSeconds).ToString(@"mm\:ss", CultureInfo.InvariantCulture);
    }

    private void ClearPendingAudio() { _pendingAudio?.Dispose(); _pendingAudio = null; CanRetry = false; }
    private void SetError(Exception error) { HasError = true; Status = UiText.Error(error); }
    partial void OnSelectedMicrophoneChanged(MicrophoneDevice? value) => StartRecordingCommand.NotifyCanExecuteChanged();
    partial void OnShowRawChanged(bool value) { if (_result is not null) Text = value ? _result.RawText : _result.Text; }
    partial void OnIsBusyChanged(bool value)
    {
        OnPropertyChanged(nameof(IsIdle));
        OnPropertyChanged(nameof(CanCancel));
    }
    partial void OnIsRecordingChanged(bool value)
    {
        OnPropertyChanged(nameof(IsIdle));
        OnPropertyChanged(nameof(CanCancel));
    }

    private void ConnectionChanged(object? sender, PropertyChangedEventArgs arguments)
    {
        if (arguments.PropertyName != nameof(ConnectionViewModel.IsBusy)) return;
        OnPropertyChanged(nameof(IsIdle));
        StartRecordingCommand.NotifyCanExecuteChanged();
        OpenFileCommand.NotifyCanExecuteChanged();
        RefreshMicrophonesCommand.NotifyCanExecuteChanged();
        RetryCommand.NotifyCanExecuteChanged();
        ClearCommand.NotifyCanExecuteChanged();
    }

    public void Dispose()
    {
        Connection.PropertyChanged -= ConnectionChanged;
        _lifetime.Cancel();
        _recorder.Dispose();
        ClearPendingAudio();
        Text = "";
        _result = null;
        Connection.ApiKey = "";
        _lifetime.Dispose();
    }
}
