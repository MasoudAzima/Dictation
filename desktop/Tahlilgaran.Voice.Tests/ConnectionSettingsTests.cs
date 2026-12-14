using Tahlilgaran.Voice.Core.Models;
using Xunit;

namespace Tahlilgaran.Voice.Tests;

public sealed class ConnectionSettingsTests
{
    [Theory]
    [InlineData("https://speech.internal:8443", "https://speech.internal:8443/")]
    [InlineData("https://speech.internal/gateway/", "https://speech.internal/gateway/")]
    [InlineData("http://127.0.0.1:8765", "http://127.0.0.1:8765/")]
    public void NormalizesBaseAddressesAndPreservesProxyPaths(string input, string expected)
    {
        Assert.Equal(expected, new ConnectionSettings { ServerUrl = input }.GetBaseAddress().AbsoluteUri);
    }

    [Theory]
    [InlineData("file:///C:/secret")]
    [InlineData("https://user:secret@speech.internal")]
    [InlineData("https://speech.internal/?key=secret")]
    [InlineData("https://speech.internal/#secret")]
    [InlineData("not an address")]
    public void RejectsInvalidOrCredentialBearingAddresses(string input)
    {
        Assert.Throws<VoiceClientException>(() => new ConnectionSettings { ServerUrl = input }.GetBaseAddress());
    }

    [Fact]
    public void RemoteHttpRequiresAnExplicitSetting()
    {
        var settings = new ConnectionSettings { ServerUrl = "http://192.168.1.10:8000" };
        Assert.Equal("HttpConsentRequired", Assert.Throws<VoiceClientException>(() => settings.GetBaseAddress()).Code);
        Assert.Equal("http", (settings with { AllowHttp = true }).GetBaseAddress().Scheme);
    }

    [Theory]
    [InlineData(9)]
    [InlineData(601)]
    public void RejectsTimeoutsOutsideTheSupportedRange(int timeout)
    {
        Assert.Throws<VoiceClientException>(() => new ConnectionSettings { TimeoutSeconds = timeout }.GetBaseAddress());
    }

    [Theory]
    [InlineData("")]
    [InlineData("secret\r\nInjected: value")]
    [InlineData("a key")]
    public void RejectsBlankOrMalformedKeys(string key)
    {
        Assert.Throws<VoiceClientException>(() => new ConnectionSettings { ApiKey = key }.ValidateApiKey());
    }

    [Fact]
    public void InspectingSettingsDoesNotExposeTheKey()
    {
        Assert.DoesNotContain("private-key", new ConnectionSettings { ApiKey = "private-key" }.ToString());
    }
}
