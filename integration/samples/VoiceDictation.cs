// OPTIONAL reference sample (owned by the HIS team). Server-side term correction already happens in the API,
// so no client-side dictionary is needed. Use text as returned.
using System;
using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using NAudio.Wave;

namespace HisVoice
{
    public class DictationOptions
    {
        public string ServerUrl { get; set; } = "http://his-stt:8000";
        public string ApiKey { get; set; } = "";
        public int SoftChunkSec { get; set; } = 20;   // after this, cut at first silence
        public int HardChunkSec { get; set; } = 40;   // absolute max chunk length
        public float SilenceLevel { get; set; } = 0.02f;
        public int TimeoutSec { get; set; } = 60;
    }

    public class VoiceDictation : IDisposable
    {
        private const int MinChunkBytes = 16000; // ignore chunks shorter than ~0.5s

        private readonly DictationOptions _opt;
        private readonly HttpClient _http;
        private readonly SynchronizationContext _ui;
        private readonly object _lock = new object();

        private WaveInEvent _waveIn;
        private WaveFileWriter _writer;
        private string _file;
        private DateTime _chunkStart;
        private Task _chain = Task.CompletedTask; // keeps output order

        public bool IsRecording { get; private set; }
        public event Action<float> LevelChanged;   // 0..1 (raised on audio thread)
        public event Action<string> TextReady;     // raised on UI thread, in speech order
        public event Action<Exception> Failed;     // raised on UI thread

        public VoiceDictation(DictationOptions options)
        {
            _opt = options;
            _ui = SynchronizationContext.Current ?? new SynchronizationContext();
            _http = new HttpClient { BaseAddress = new Uri(_opt.ServerUrl), Timeout = TimeSpan.FromSeconds(_opt.TimeoutSec) };
            _http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", _opt.ApiKey);
        }

        public void Start()
        {
            if (IsRecording) return;
            _waveIn = new WaveInEvent { WaveFormat = new WaveFormat(16000, 16, 1), BufferMilliseconds = 100 };
            _waveIn.DataAvailable += OnData;
            lock (_lock) OpenNewChunk();
            IsRecording = true;
            _waveIn.StartRecording();
        }

        private void OpenNewChunk()
        {
            _file = Path.Combine(Path.GetTempPath(), "dict_" + Guid.NewGuid().ToString("N") + ".wav");
            _writer = new WaveFileWriter(_file, _waveIn.WaveFormat);
            _chunkStart = DateTime.UtcNow;
        }

        private void OnData(object s, WaveInEventArgs e)
        {
            float peak = 0;
            for (int i = 0; i + 1 < e.BytesRecorded; i += 2)
            {
                float v = Math.Abs((short)(e.Buffer[i] | (e.Buffer[i + 1] << 8)) / 32768f);
                if (v > peak) peak = v;
            }
            LevelChanged?.Invoke(peak);

            lock (_lock)
            {
                if (_writer == null) return;
                _writer.Write(e.Buffer, 0, e.BytesRecorded);

                double elapsed = (DateTime.UtcNow - _chunkStart).TotalSeconds;
                if ((elapsed >= _opt.SoftChunkSec && peak < _opt.SilenceLevel) || elapsed >= _opt.HardChunkSec)
                {
                    CloseChunkAndQueue();
                    OpenNewChunk();
                }
            }
        }

        // call inside lock
        private void CloseChunkAndQueue()
        {
            string file = _file;
            _writer.Dispose();
            _writer = null;

            if (new FileInfo(file).Length < MinChunkBytes) { TryDelete(file); return; }
            _chain = _chain.ContinueWith(_ => TranscribeAsync(file)).Unwrap();
        }

        private async Task TranscribeAsync(string file)
        {
            try
            {
                using (var form = new MultipartFormDataContent())
                using (var fs = File.OpenRead(file))
                {
                    form.Add(new StreamContent(fs), "file", "audio.wav");
                    var resp = await _http.PostAsync("/v1/transcribe", form).ConfigureAwait(false);
                    resp.EnsureSuccessStatusCode();
                    string json = await resp.Content.ReadAsStringAsync().ConfigureAwait(false);
                    using (var doc = JsonDocument.Parse(json))
                    {
                        string text = doc.RootElement.GetProperty("text").GetString() ?? "";
                        if (text.Length > 0) _ui.Post(_ => TextReady?.Invoke(text), null);
                    }
                }
            }
            catch (Exception ex)
            {
                _ui.Post(_ => Failed?.Invoke(ex), null);
            }
            finally
            {
                TryDelete(file); // patient audio must not stay on disk
            }
        }

        public async Task StopAsync()
        {
            if (!IsRecording) return;
            IsRecording = false;

            var tcs = new TaskCompletionSource<bool>();
            _waveIn.RecordingStopped += (s, e) => tcs.TrySetResult(true);
            _waveIn.StopRecording();
            await tcs.Task;

            lock (_lock)
            {
                if (_writer != null) CloseChunkAndQueue();
            }
            _waveIn.Dispose();
            _waveIn = null;

            await _chain; // wait for all chunks
        }

        private static void TryDelete(string f) { try { File.Delete(f); } catch { } }

        public void Dispose()
        {
            try { _waveIn?.Dispose(); } catch { }
            lock (_lock) { _writer?.Dispose(); _writer = null; }
            _http.Dispose();
        }
    }
}
