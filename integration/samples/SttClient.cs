using System.Collections.Generic;
using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Threading.Tasks;

namespace HisVoice
{
    public class SttResult
    {
        public string Text { get; set; }
        public string RawText { get; set; }
        public string Language { get; set; }
        public double DurationSec { get; set; }
        public int LatencyMs { get; set; }
        public string RequestId { get; set; }
    }

    public class SttApiException : Exception
    {
        public int StatusCode { get; }
        public string Code { get; }
        public string RequestId { get; }
        public SttApiException(int status, string code, string message, string requestId)
            : base(message) { StatusCode = status; Code = code; RequestId = requestId; }
    }

    /// <summary>Thin typed client for the HIS STT API (/v1). Keep ONE instance per application.</summary>
    public class SttClient : IDisposable
    {
        private readonly HttpClient _http;
        private readonly int _maxRetries;

        public SttClient(string baseUrl, string apiKey, int timeoutSec = 60, int maxRetries = 2)
        {
            _maxRetries = maxRetries;
            _http = new HttpClient { BaseAddress = new Uri(baseUrl), Timeout = TimeSpan.FromSeconds(timeoutSec) };
            _http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
        }

        public async Task<bool> IsHealthyAsync()
        {
            try { return (await _http.GetAsync("/v1/health")).IsSuccessStatusCode; }
            catch { return false; }
        }

        public async Task<SttResult> TranscribeAsync(string wavPath, bool applyCorrections = true)
        {
            for (int attempt = 0; ; attempt++)
            {
                using (var form = new MultipartFormDataContent())
                using (var fs = File.OpenRead(wavPath))
                {
                    form.Add(new StreamContent(fs), "file", Path.GetFileName(wavPath));
                    form.Add(new StringContent(applyCorrections ? "true" : "false"), "apply_corrections");

                    var resp = await _http.PostAsync("/v1/transcribe", form).ConfigureAwait(false);
                    string body = await resp.Content.ReadAsStringAsync().ConfigureAwait(false);

                    if (resp.IsSuccessStatusCode)
                    {
                        using (var doc = JsonDocument.Parse(body))
                        {
                            var r = doc.RootElement;
                            return new SttResult
                            {
                                Text = r.GetProperty("text").GetString() ?? "",
                                RawText = r.GetProperty("raw_text").GetString() ?? "",
                                Language = r.GetProperty("language").GetString(),
                                DurationSec = r.GetProperty("duration_sec").GetDouble(),
                                LatencyMs = r.GetProperty("latency_ms").GetInt32(),
                                RequestId = r.GetProperty("request_id").GetString()
                            };
                        }
                    }

                    int status = (int)resp.StatusCode;
                    bool retryable = status == 429 || status == 503;
                    if (retryable && attempt < _maxRetries)
                    {
                        int wait = 2;
                        IEnumerable<string> vals;
                        if (resp.Headers.TryGetValues("Retry-After", out vals))
                            int.TryParse(System.Linq.Enumerable.FirstOrDefault(vals), out wait);
                        await Task.Delay(TimeSpan.FromSeconds(Math.Max(1, Math.Min(wait, 30)))).ConfigureAwait(false);
                        continue;
                    }
                    throw ParseError(status, body);
                }
            }
        }

        private static SttApiException ParseError(int status, string body)
        {
            try
            {
                using (var doc = JsonDocument.Parse(body))
                {
                    var e = doc.RootElement.GetProperty("error");
                    return new SttApiException(status, e.GetProperty("code").GetString(),
                        e.GetProperty("message").GetString(), e.GetProperty("request_id").GetString());
                }
            }
            catch { return new SttApiException(status, "unknown", "Unexpected response", null); }
        }

        public void Dispose() { _http.Dispose(); }
    }
}
