using System.Globalization;
using System.Resources;
using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Resources;

public static class UiText
{
    private static readonly ResourceManager Resources = new("Tahlilgaran.Voice.Core.Resources.Strings", typeof(UiText).Assembly);
    public static string Get(string key) => Resources.GetString(key, CultureInfo.CurrentUICulture) ?? key;

    public static string Error(Exception error)
    {
        if (error is OperationCanceledException) return Get("Cancelled");
        if (error is not VoiceClientException client) return Get("UnexpectedError");
        var key = client.Code switch
        {
            "unauthorized" => "Unauthorized", "payload_too_large" => "PayloadTooLarge",
            "audio_too_long" => "AudioTooLong", "unsupported_audio" => "UnsupportedAudio",
            "rate_limited" => "RateLimited", "server_busy" => "ServerBusy",
            "internal_error" => "InternalError", "invalid_request" => "EmptyAudio",
            "Timeout" => "TimeoutError", _ => client.Code,
        };
        var message = Resources.GetString(key, CultureInfo.CurrentUICulture) ?? Get("UnexpectedError");
        return client.RequestId is null ? message : $"{message} ({Get("RequestId")}: {client.RequestId})";
    }

    public static string AppTitle => Get(nameof(AppTitle));
    public static string Brand => Get(nameof(Brand));
    public static string Subtitle => Get(nameof(Subtitle));
    public static string MainTitle => Get(nameof(MainTitle));
    public static string MainHint => Get(nameof(MainHint));
    public static string Microphone => Get(nameof(Microphone));
    public static string Refresh => Get(nameof(Refresh));
    public static string StartRecording => Get(nameof(StartRecording));
    public static string StopRecording => Get(nameof(StopRecording));
    public static string ChooseFile => Get(nameof(ChooseFile));
    public static string Language => Get(nameof(Language));
    public static string Persian => Get(nameof(Persian));
    public static string English => Get(nameof(English));
    public static string Corrections => Get(nameof(Corrections));
    public static string LimitHint => Get(nameof(LimitHint));
    public static string OutputTitle => Get(nameof(OutputTitle));
    public static string Copy => Get(nameof(Copy));
    public static string Clear => Get(nameof(Clear));
    public static string ShowRaw => Get(nameof(ShowRaw));
    public static string ReviewHint => Get(nameof(ReviewHint));
    public static string Privacy => Get(nameof(Privacy));
    public static string ConnectionTitle => Get(nameof(ConnectionTitle));
    public static string ConnectionHint => Get(nameof(ConnectionHint));
    public static string ServerAddress => Get(nameof(ServerAddress));
    public static string AddressHint => Get(nameof(AddressHint));
    public static string ApiKey => Get(nameof(ApiKey));
    public static string KeyHint => Get(nameof(KeyHint));
    public static string RememberKey => Get(nameof(RememberKey));
    public static string AllowHttp => Get(nameof(AllowHttp));
    public static string Timeout => Get(nameof(Timeout));
    public static string Save => Get(nameof(Save));
    public static string TestConnection => Get(nameof(TestConnection));
    public static string Cancel => Get(nameof(Cancel));
    public static string Retry => Get(nameof(Retry));
    public static string ConnectionBadge => Get(nameof(ConnectionBadge));
    public static string SignalHint => Get(nameof(SignalHint));
    public static string EmptyOutput => Get(nameof(EmptyOutput));
    public static string DesktopSubtitle => Get(nameof(DesktopSubtitle));
    public static string EditorTitle => Get(nameof(EditorTitle));
    public static string ShortcutHint => Get(nameof(ShortcutHint));
    public static string ConnectionShort => Get(nameof(ConnectionShort));
    public static string DocumentHint => Get(nameof(DocumentHint));
    public static string CopyKey => Get(nameof(CopyKey));
}
