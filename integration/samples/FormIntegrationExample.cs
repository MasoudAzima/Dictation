// Reference only: adapt to the real HIS pilot form (names: btnMic, waveform, lblStatus, txtNotes).
using System;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using HisVoice;

public partial class DictationDemoForm : Form
{
    private readonly VoiceDictation _voice;
    private bool _f9Down;

    public DictationDemoForm()
    {
        InitializeComponent();
        KeyPreview = true;

        // TODO: load from config file (ServerUrl, Token). Never hardcode the API key.
        _voice = new VoiceDictation(new DictationOptions { ServerUrl = "http://his-stt:8000", ApiKey = "" });

        _voice.LevelChanged += lv => { if (waveform.IsHandleCreated) waveform.BeginInvoke(new Action(() => waveform.Push(lv))); };
        _voice.TextReady += text => txtNotes.SelectedText = text + " ";
        _voice.Failed += ex => lblStatus.Text = "خطا در تبدیل گفتار؛ می‌توانید دستی تایپ کنید";

        FormClosing += async (s, e) => { if (_voice.IsRecording) await _voice.StopAsync(); _voice.Dispose(); };
    }

    private async void btnMic_Click(object sender, EventArgs e) { await ToggleAsync(); }

    private async Task ToggleAsync()
    {
        if (!_voice.IsRecording)
        {
            _voice.Start();
            btnMic.Text = "⏹ پایان";
            lblStatus.Text = "🎤 در حال ضبط...";
            txtNotes.Focus();
        }
        else
        {
            btnMic.Enabled = false;
            lblStatus.Text = "در حال تبدیل گفتار...";
            await _voice.StopAsync();
            waveform.Clear();
            btnMic.Text = "🎤 شروع";
            btnMic.Enabled = true;
            lblStatus.Text = "آماده";
        }
    }

    protected override async void OnKeyDown(KeyEventArgs e)
    {
        base.OnKeyDown(e);
        if (e.KeyCode == Keys.F9 && !_f9Down && btnMic.Enabled)
        {
            _f9Down = true;
            e.SuppressKeyPress = true;
            await ToggleAsync();
        }
    }

    protected override void OnKeyUp(KeyEventArgs e)
    {
        base.OnKeyUp(e);
        if (e.KeyCode == Keys.F9) _f9Down = false;
    }
}
