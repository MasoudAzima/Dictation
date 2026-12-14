using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Services;

namespace Tahlilgaran.Voice.Services;

public sealed class ProtectedSettingsStore(string directory) : ISettingsStore
{
    private const string FileName = "connection.dat";
    private static readonly byte[] Entropy = "TahlilgaranVoice.Connection.v1"u8.ToArray();
    private readonly string _filePath = Path.Combine(Path.GetFullPath(directory), FileName);

    public async Task<ConnectionSettings?> LoadAsync(CancellationToken cancellationToken)
    {
        if (!File.Exists(_filePath)) return null;
        if (new FileInfo(_filePath).Length > 64 * 1024) throw new VoiceClientException("SettingsLoadFailed");
        var encrypted = await File.ReadAllBytesAsync(_filePath, cancellationToken);
        var plaintext = ProtectedData.Unprotect(encrypted, Entropy, DataProtectionScope.CurrentUser);
        try
        {
            var settings = JsonSerializer.Deserialize<ConnectionSettings>(plaintext)
                ?? throw new VoiceClientException("SettingsLoadFailed");
            settings.GetBaseAddress();
            return settings;
        }
        finally { CryptographicOperations.ZeroMemory(plaintext); }
    }

    public async Task SaveAsync(ConnectionSettings settings, bool rememberKey, CancellationToken cancellationToken)
    {
        settings.GetBaseAddress();
        var saved = rememberKey ? settings : settings with { ApiKey = "" };
        var plaintext = JsonSerializer.SerializeToUtf8Bytes(saved);
        byte[] encrypted;
        try { encrypted = ProtectedData.Protect(plaintext, Entropy, DataProtectionScope.CurrentUser); }
        finally { CryptographicOperations.ZeroMemory(plaintext); }
        var directory = Path.GetDirectoryName(_filePath) ?? throw new VoiceClientException("SettingsSaveFailed");
        Directory.CreateDirectory(directory);
        var temporaryPath = Path.Combine(directory, $"connection-{Guid.NewGuid():N}.tmp");
        try
        {
            await File.WriteAllBytesAsync(temporaryPath, encrypted, cancellationToken);
            File.Move(temporaryPath, _filePath, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporaryPath)) File.Delete(temporaryPath);
        }
    }
}
