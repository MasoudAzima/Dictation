using System.Text;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Services;
using Xunit;

namespace Tahlilgaran.Voice.Tests;

public sealed class ProtectedSettingsTests : IDisposable
{
    private readonly string _directory = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Temp", "opencode", "voice-settings-test-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public async Task RoundTripsSettingsAndEncryptsTheKeyWithWindowsProtection()
    {
        var store = new ProtectedSettingsStore(_directory);
        var settings = new ConnectionSettings { ServerUrl = "https://speech.internal/", ApiKey = "PRIVATE_TEST_KEY" };
        await store.SaveAsync(settings, true, CancellationToken.None);
        var bytes = await File.ReadAllBytesAsync(Path.Combine(_directory, "connection.dat"));
        Assert.DoesNotContain(settings.ApiKey, Encoding.UTF8.GetString(bytes));
        Assert.DoesNotContain("speech.internal", Encoding.UTF8.GetString(bytes));
        Assert.Equal(settings, await store.LoadAsync(CancellationToken.None));
        Assert.Single(Directory.GetFiles(_directory));
    }

    [Fact]
    public async Task UncheckingRememberRemovesThePreviouslyStoredKey()
    {
        var store = new ProtectedSettingsStore(_directory);
        var settings = new ConnectionSettings { ApiKey = "PRIVATE_TEST_KEY" };
        await store.SaveAsync(settings, true, CancellationToken.None);
        await store.SaveAsync(settings, false, CancellationToken.None);
        Assert.Empty((await store.LoadAsync(CancellationToken.None))?.ApiKey ?? "unexpected missing settings");
    }

    [Fact]
    public async Task MissingSettingsDoNotCreateAFile()
    {
        Assert.Null(await new ProtectedSettingsStore(_directory).LoadAsync(CancellationToken.None));
        Assert.False(Directory.Exists(_directory));
    }

    public void Dispose()
    {
        if (Directory.Exists(_directory)) Directory.Delete(_directory, recursive: true);
    }
}
