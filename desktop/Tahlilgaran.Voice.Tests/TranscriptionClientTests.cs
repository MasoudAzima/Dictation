using System.Net;
using System.Text;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Services;
using Xunit;

namespace Tahlilgaran.Voice.Tests;

public sealed class TranscriptionClientTests
{
    private static readonly ConnectionSettings Settings = new() { ServerUrl = "https://speech.internal/gateway/", ApiKey = "test-only-key" };
    private const string Success = """{"text":"Synthetic speech.","raw_text":"Synthetic speech.","language":"en","duration_sec":3.5,"latency_ms":120,"request_id":"abc123"}""";

    [Fact]
    public async Task UsesV1MultipartFieldsTheRequestedLanguageAndTheBearerKey()
    {
        var factory = new FakeFactory(async (request, _) =>
        {
            Assert.Equal("https://speech.internal/gateway/v1/transcribe", request.RequestUri?.AbsoluteUri);
            Assert.Equal("Bearer", request.Headers.Authorization?.Scheme);
            Assert.Equal(Settings.ApiKey, request.Headers.Authorization?.Parameter);
            var body = await Assert.IsType<MultipartFormDataContent>(request.Content).ReadAsStringAsync();
            Assert.Contains("name=language", body);
            Assert.Contains("en", body);
            Assert.Contains("name=apply_corrections", body);
            Assert.Contains("false", body);
            Assert.Contains("filename=audio.wav", body);
            Assert.DoesNotContain("test-only-key", body);
            return Json(HttpStatusCode.OK, Success);
        });
        using var clip = new AudioClip(PcmWaveEncoder.Encode(new byte[3200]), "audio/wav");
        var result = await new TranscriptionClient(factory).TranscribeAsync(Settings, clip, "en", false, CancellationToken.None);
        Assert.Equal("Synthetic speech.", result.Text);
        Assert.Equal(3.5, result.DurationSeconds);
        Assert.False(clip.IsDisposed);
    }

    [Fact]
    public async Task ChecksHealthWithoutSendingCredentials()
    {
        var factory = new FakeFactory((request, _) =>
        {
            Assert.Equal("/gateway/v1/health", request.RequestUri?.AbsolutePath);
            Assert.Null(request.Headers.Authorization);
            return Task.FromResult(Json(HttpStatusCode.OK, """{"status":"ok","model":"large-v3","device":"cuda","queue":0}"""));
        });
        var health = await new TranscriptionClient(factory).CheckHealthAsync(Settings, CancellationToken.None);
        Assert.Equal("cuda", health.Device);
    }

    [Fact]
    public async Task VerifiesTheKeyWithAnEmptyUploadWithoutRunningTranscription()
    {
        var factory = new FakeFactory(async (request, _) =>
        {
            var form = Assert.IsType<MultipartFormDataContent>(request.Content);
            var audio = form.First(part => part.Headers.ContentDisposition?.Name?.Trim('"') == "file");
            Assert.Empty(await audio.ReadAsByteArrayAsync());
            Assert.Equal(Settings.ApiKey, request.Headers.Authorization?.Parameter);
            return Json(HttpStatusCode.BadRequest, """{"error":{"code":"invalid_request","message":"Empty file","request_id":"test-id"}}""");
        });
        await new TranscriptionClient(factory).VerifyKeyAsync(Settings, CancellationToken.None);
    }

    [Theory]
    [InlineData(HttpStatusCode.Unauthorized, "unauthorized")]
    [InlineData(HttpStatusCode.TooManyRequests, "rate_limited")]
    [InlineData(HttpStatusCode.ServiceUnavailable, "server_busy")]
    public async Task ReportsErrorsWithoutEchoingServerMessages(HttpStatusCode status, string expectedCode)
    {
        var body = System.Text.Json.JsonSerializer.Serialize(new
        {
            error = new { code = expectedCode, message = "PRIVATE_CONTENT_MUST_NOT_APPEAR", request_id = "abc123" },
        });
        var factory = new FakeFactory((_, _) => Task.FromResult(Json(status, body)));
        var error = await Assert.ThrowsAsync<VoiceClientException>(() => new TranscriptionClient(factory).VerifyKeyAsync(Settings, CancellationToken.None));
        Assert.Equal(expectedCode, error.Code);
        Assert.Equal("abc123", error.RequestId);
        Assert.DoesNotContain("PRIVATE_CONTENT", error.ToString());
    }

    [Fact]
    public async Task ReplacesHtmlProxyErrorsWithASafeLocalError()
    {
        var factory = new FakeFactory((_, _) => Task.FromResult(new HttpResponseMessage(HttpStatusCode.BadGateway)
        {
            Content = new StringContent("<html>PRIVATE_SERVER_DETAIL</html>", Encoding.UTF8, "text/html"),
        }));
        var error = await Assert.ThrowsAsync<VoiceClientException>(() => new TranscriptionClient(factory).CheckHealthAsync(Settings, CancellationToken.None));
        Assert.Equal("UnexpectedResponse", error.Code);
        Assert.DoesNotContain("PRIVATE_SERVER_DETAIL", error.ToString());
    }

    [Fact]
    public async Task DoesNotDisplayUntrustedRequestIds()
    {
        var factory = new FakeFactory((_, _) => Task.FromResult(Json(HttpStatusCode.Unauthorized,
            """{"error":{"code":"unauthorized","request_id":"private text / content"}}""")));
        var error = await Assert.ThrowsAsync<VoiceClientException>(() => new TranscriptionClient(factory).VerifyKeyAsync(Settings, CancellationToken.None));
        Assert.Null(error.RequestId);
    }

    [Fact]
    public async Task CancellationIsPassedToTheRequestWithoutAnAutomaticRetry()
    {
        var count = 0;
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var factory = new FakeFactory(async (_, cancellationToken) =>
        {
            count++;
            entered.SetResult();
            await Task.Delay(Timeout.Infinite, cancellationToken);
            return Json(HttpStatusCode.OK, Success);
        });
        using var cancellation = new CancellationTokenSource();
        var operation = new TranscriptionClient(factory).CheckHealthAsync(Settings, cancellation.Token);
        await entered.Task;
        cancellation.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => operation);
        Assert.Equal(1, count);
    }

    [Fact]
    public async Task ReplacesUntrustedErrorCodesWithASafeLocalCode()
    {
        var factory = new FakeFactory((_, _) => Task.FromResult(Json(HttpStatusCode.BadRequest,
            """{"error":{"code":"PRIVATE_UNTRUSTED_CONTENT"}}""")));
        var error = await Assert.ThrowsAsync<VoiceClientException>(() => new TranscriptionClient(factory).VerifyKeyAsync(Settings, CancellationToken.None));
        Assert.Equal("UnexpectedResponse", error.Code);
        Assert.DoesNotContain("PRIVATE_UNTRUSTED_CONTENT", error.ToString());
    }

    [Theory]
    [InlineData("[]")]
    [InlineData("null")]
    public async Task HandlesInvalidErrorJsonShapes(string body)
    {
        var factory = new FakeFactory((_, _) => Task.FromResult(Json(HttpStatusCode.BadGateway, body)));
        var error = await Assert.ThrowsAsync<VoiceClientException>(() => new TranscriptionClient(factory).CheckHealthAsync(Settings, CancellationToken.None));
        Assert.Equal("UnexpectedResponse", error.Code);
    }

    [Fact]
    public async Task EmptyTextIsAValidSuccessfulResult()
    {
        var factory = new FakeFactory((_, _) => Task.FromResult(Json(HttpStatusCode.OK,
            """{"text":"","raw_text":"","language":"fa","duration_sec":3,"latency_ms":20,"request_id":"silence"}""")));
        using var clip = new AudioClip(new byte[10], "audio/wav");
        var result = await new TranscriptionClient(factory).TranscribeAsync(Settings, clip, "fa", true, CancellationToken.None);
        Assert.Empty(result.Text);
    }

    private static HttpResponseMessage Json(HttpStatusCode status, string body) => new(status)
    {
        Content = new StringContent(body, Encoding.UTF8, "application/json"),
    };

    private sealed class FakeFactory(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> send) : IHttpClientFactory
    {
        private sealed class Handler(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> action) : HttpMessageHandler
        {
            protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) => action(request, cancellationToken);
        }
        public HttpClient CreateClient(string name) => new(new Handler(send)) { Timeout = Timeout.InfiniteTimeSpan };
    }
}
