using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Globalization;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Resources;
using Tahlilgaran.Voice.Core.Services;

namespace Tahlilgaran.Voice.Core.ViewModels;

public partial class ConnectionViewModel(ISettingsStore store, ITranscriptionClient client, IUserInteraction interaction) : ObservableObject
{
    [ObservableProperty] private string _serverUrl = "http://192.168.89.20:8000/";
    [ObservableProperty] private string _apiKey = "";
    [ObservableProperty] private string _timeoutSeconds = "180";
    [ObservableProperty] private bool _rememberKey;
    [ObservableProperty] private bool _allowHttp = true;
    [ObservableProperty] private string _status = UiText.Get("NotChecked");
    [ObservableProperty] private string _serverDetail = "";
    [ObservableProperty] private bool _isConnected;
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] [NotifyCanExecuteChangedFor(nameof(SaveCommand), nameof(TestConnectionCommand))]
    private bool _isBusy;
    [ObservableProperty] [NotifyCanExecuteChangedFor(nameof(SaveCommand), nameof(TestConnectionCommand))]
    private bool _isLocked;

    public bool CanChange => !IsBusy && !IsLocked;

    public ConnectionSettings Snapshot()
    {
        if (!int.TryParse(TimeoutSeconds, NumberStyles.Integer, CultureInfo.InvariantCulture, out var timeout))
            throw new VoiceClientException("InvalidTimeout");
        return new ConnectionSettings
        {
            ServerUrl = ServerUrl.Trim(), ApiKey = ApiKey.Trim(), TimeoutSeconds = timeout, AllowHttp = AllowHttp,
        };
    }

    public async Task InitializeAsync(CancellationToken cancellationToken)
    {
        try
        {
            var saved = await store.LoadAsync(cancellationToken);
            if (saved is null) return;
            ServerUrl = saved.ServerUrl;
            ApiKey = saved.ApiKey;
            TimeoutSeconds = saved.TimeoutSeconds.ToString(CultureInfo.InvariantCulture);
            AllowHttp = saved.AllowHttp;
            RememberKey = !string.IsNullOrEmpty(saved.ApiKey);
            Status = UiText.Get("SettingsLoaded");
        }
        catch (Exception error) when (error is not OperationCanceledException)
        {
            HasError = true;
            Status = UiText.Get("SettingsLoadFailed");
        }
    }

    [RelayCommand(CanExecute = nameof(CanChange))]
    private async Task CopyKeyAsync()
    {
        if (string.IsNullOrEmpty(ApiKey)) return;
        try { await interaction.CopyTextAsync(ApiKey); HasError = false; Status = UiText.Get("KeyCopied"); }
        catch (Exception) { HasError = true; Status = UiText.Get("CopyFailed"); }
    }

    [RelayCommand(CanExecute = nameof(CanChange))]
    private async Task SaveAsync(CancellationToken cancellationToken)
    {
        IsBusy = true;
        HasError = false;
        try
        {
            var settings = Snapshot();
            settings.GetBaseAddress();
            if (!string.IsNullOrEmpty(settings.ApiKey)) settings.ValidateApiKey();
            await store.SaveAsync(settings, RememberKey, cancellationToken);
            Status = UiText.Get("SettingsSaved");
        }
        catch (VoiceClientException error) { HasError = true; Status = UiText.Error(error); }
        catch (OperationCanceledException) { Status = UiText.Get("Cancelled"); }
        catch (Exception) { HasError = true; Status = UiText.Get("SettingsSaveFailed"); }
        finally { IsBusy = false; }
    }

    [RelayCommand(CanExecute = nameof(CanChange))]
    private async Task TestConnectionAsync(CancellationToken cancellationToken)
    {
        IsBusy = true;
        HasError = false;
        IsConnected = false;
        ServerDetail = "";
        Status = UiText.Get("CheckingConnection");
        try
        {
            var settings = Snapshot();
            settings.GetBaseAddress();
            settings.ValidateApiKey();
            var health = await client.CheckHealthAsync(settings, cancellationToken);
            await client.VerifyKeyAsync(settings, cancellationToken);
            IsConnected = true;
            Status = UiText.Get("Connected");
            ServerDetail = $"{Path.GetFileName(health.Model.Replace('\\', '/'))} · {health.Device.ToUpperInvariant()} · {health.Queue}";
        }
        catch (Exception error) { HasError = error is not OperationCanceledException; Status = UiText.Error(error); }
        finally { IsBusy = false; }
    }

    partial void OnServerUrlChanged(string value) => InvalidateConnection();
    partial void OnApiKeyChanged(string value) => InvalidateConnection();
    partial void OnAllowHttpChanged(bool value) => InvalidateConnection();
    partial void OnIsBusyChanged(bool value) => OnPropertyChanged(nameof(CanChange));
    partial void OnIsLockedChanged(bool value) => OnPropertyChanged(nameof(CanChange));

    private void InvalidateConnection()
    {
        IsConnected = false;
        ServerDetail = "";
        HasError = false;
        Status = UiText.Get("NotChecked");
    }
}
