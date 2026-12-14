const $ = (id) => document.getElementById(id);
const fa = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 1 });
const state = {
  key: '', file: null, audioURL: '', audioSource: null, mode: 'record', result: null, raw: false, busy: false,
  recording: false, requestingMic: false, finishingRecording: false, recorder: null, stream: null,
  audioContext: null, analyser: null, started: 0, stopped: null, clock: null, processingClock: null,
  microphone: '', micSamples: null, inputMeasured: false, soundDetected: false,
  submitRecording: false, retryRecording: false, leaving: false,
  abort: null, sampleBusy: false, selection: 0,
  limits: { max_upload_bytes: 25 * 1024 * 1024, max_audio_sec: 120 },
};
let toastTimer;
let waveformFrame;
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500);
}

function showError(message) {
  $('error-message').textContent = message;
  $('error-message').hidden = false;
}

function clearError() { $('error-message').hidden = true; }
function timeLabel(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}

function controls() {
  const locked = state.busy || state.requestingMic || state.finishingRecording || state.sampleBusy;
  $('record-button').disabled = locked;
  $('microphone-device').disabled = locked || state.recording;
  $('microphone-refresh').disabled = locked || state.recording;
  $('sample-button').disabled = locked || state.recording;
  $('audio-file').disabled = locked || state.recording;
  $('tab-record').disabled = locked || state.recording;
  $('tab-upload').disabled = locked || state.recording;
  $('remove-audio').disabled = locked || state.recording;
  $('apply-corrections').disabled = locked || state.recording;
  $('audio-language').disabled = locked || state.recording;
  $('convert-button').disabled = locked || state.recording || !state.file || !state.key;
  $('convert-button').hidden = state.mode === 'record' && !state.retryRecording;
  $('convert-label').textContent = state.busy ? 'در حال تبدیل…' : state.mode === 'record' ? 'ارسال دوبارهٔ ضبط' : 'تبدیل به متن';
  $('copy-button').disabled = !state.result || state.busy;
  $('clear-button').disabled = !state.result || state.busy;
  $('record-button').classList.toggle('recording', state.recording);
  $('recorder-stage').classList.toggle('recording', state.recording);
  $('record-label').textContent = state.requestingMic ? 'در انتظار اجازهٔ میکروفون…' : state.recording ? 'پایان ضبط' : state.finishingRecording ? 'در حال آماده‌سازی صدا…' : state.busy ? 'در حال تبدیل…' : 'شروع ضبط';
  $('stage-label').textContent = state.recording ? 'در حال شنیدن صدای شما' : state.busy ? 'در حال تبدیل گفتار به متن' : state.file ? 'ضبط پایان یافت' : 'آمادهٔ شنیدن';
  $('record-hint').textContent = state.recording ? 'وقتی صحبتتان تمام شد، پایان ضبط را بزنید تا تبدیل شروع شود.' : state.busy ? 'گفتار شما خودکار در حال تبدیل به متن است.' : 'پس از پایان ضبط، گفتارتان خودکار به متن تبدیل می‌شود.';
}

function drawWave() {
  const canvas = $('waveform');
  const rect = canvas.getBoundingClientRect();
  if (!rect.width) return;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const width = Math.round(rect.width * ratio);
  const height = Math.round(rect.height * ratio);
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width; canvas.height = height;
  }
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, width, height);
  const count = Math.max(28, Math.floor(rect.width / 8));
  let spectrum;
  if (state.analyser && state.recording) {
    spectrum = new Uint8Array(state.analyser.frequencyBinCount);
    state.analyser.getByteFrequencyData(spectrum);
  }
  for (let index = 0; index < count; index++) {
    const position = index / (count - 1);
    const envelope = Math.sin(position * Math.PI) ** 1.3;
    const idle = 0.12 + envelope * (0.28 + Math.abs(Math.sin(index * 1.81)) * 0.55);
    const amplitude = spectrum ? Math.max(0.04, spectrum[Math.floor(position * spectrum.length * 0.55)] / 255) : idle;
    const barHeight = Math.max(4 * ratio, amplitude * height * 0.76);
    const barWidth = 3 * ratio;
    const x = (width - (count - 1) * 7 * ratio) / 2 + index * 7 * ratio;
    ctx.fillStyle = state.recording ? (index % 3 ? '#648d7a' : '#a9c5b4') : (index % 3 ? '#b5cebf' : '#d4e3d8');
    ctx.beginPath();
    ctx.roundRect(x, (height - barHeight) / 2, barWidth, barHeight, 3 * ratio);
    ctx.fill();
  }
  if (state.recording && !reducedMotion.matches) waveformFrame = requestAnimationFrame(drawWave);
}

function tab(name, focus = false) {
  if (state.recording || state.busy || state.requestingMic || state.finishingRecording) return;
  state.mode = name;
  for (const option of ['record', 'upload']) {
    const selected = name === option;
    $(`tab-${option}`).classList.toggle('active', selected);
    $(`tab-${option}`).setAttribute('aria-selected', String(selected));
    $(`tab-${option}`).tabIndex = selected ? 0 : -1;
    $(`${option}-panel`).hidden = !selected;
  }
  if (focus) $(`tab-${name}`).focus();
  controls();
  requestAnimationFrame(drawWave);
}

function clearAudio() {
  state.selection++;
  state.file = null;
  state.audioSource = null;
  state.retryRecording = false;
  $('audio-preview').pause();
  $('audio-preview').removeAttribute('src');
  $('audio-preview').load();
  if (state.audioURL) URL.revokeObjectURL(state.audioURL);
  state.audioURL = '';
  $('audio-file').value = '';
  $('selected-audio').hidden = true;
  $('timer').textContent = '00:00';
  $('microphone-level').value = 0;
  $('microphone-status').textContent = 'سطح صدا هنگام ضبط نمایش داده می‌شود.';
  controls(); drawWave();
}

async function selectAudio(file, duration = null, source = 'upload') {
  if (!file || state.busy || state.recording) return;
  clearError();
  if (!file.size) return showError('فایل صوتی خالی است. فایل دیگری انتخاب کنید.');
  if (file.size > state.limits.max_upload_bytes) return showError(`حجم فایل باید حداکثر ${fa.format(state.limits.max_upload_bytes / 1024 / 1024)} مگابایت باشد.`);
  clearAudio();
  const selection = state.selection;
  state.file = file;
  state.audioSource = source;
  state.audioURL = URL.createObjectURL(file);
  $('audio-preview').src = state.audioURL;
  $('selected-audio').hidden = false;
  $('file-name').textContent = file.name;
  $('file-detail').textContent = `${fa.format(file.size / 1024 / 1024)} مگابایت · آمادهٔ ارسال`;
  if (duration !== null) $('timer').textContent = timeLabel(duration);
  controls();
  // Read duration locally; WebM recordings without duration are checked by the API.
  const audio = $('audio-preview');
  audio.onloadedmetadata = () => {
    if (selection !== state.selection) return;
    const seconds = Number.isFinite(audio.duration) ? audio.duration : duration;
    if (seconds !== null && seconds > state.limits.max_audio_sec + 0.2) {
      clearAudio();
      showError(`این صدا بیش از ${fa.format(state.limits.max_audio_sec)} ثانیه است. بخش کوتاه‌تری انتخاب کنید.`);
      return;
    }
    if (seconds !== null) {
      $('timer').textContent = timeLabel(seconds);
      $('file-detail').textContent = `${fa.format(seconds)} ثانیه · ${fa.format(file.size / 1024 / 1024)} مگابایت`;
    }
  };
}

async function refreshMicrophones() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const inputs = devices.filter((device) => device.kind === 'audioinput' && device.deviceId && !['default', 'communications'].includes(device.deviceId));
    const options = [['', 'پیش‌فرض سیستم'], ...inputs.map((device, index) => [device.deviceId, device.label || `میکروفن ${fa.format(index + 1)}`])];
    const select = $('microphone-device');
    select.replaceChildren(...options.map(([value, label]) => {
      const option = document.createElement('option');
      option.value = value; option.textContent = label;
      return option;
    }));
    if (!inputs.some((device) => device.deviceId === state.microphone)) state.microphone = '';
    select.value = state.microphone;
  } catch { /* Device discovery is optional; recording can still use the default input. */ }
}

function measureMicrophone() {
  if (!state.analyser || !state.micSamples || state.audioContext?.state !== 'running') return;
  state.analyser.getFloatTimeDomainData(state.micSamples);
  const level = Math.sqrt(state.micSamples.reduce((sum, value) => sum + value * value, 0) / state.micSamples.length);
  state.inputMeasured = true;
  const audible = level >= 0.001;
  state.soundDetected ||= audible;
  $('microphone-level').value = Math.min(0.1, level);
  $('microphone-status').textContent = state.stream?.getAudioTracks().some((track) => track.muted)
    ? 'میکروفن متصل است، اما فعلاً صدا به مرورگر نمی‌رسد.'
    : audible ? 'صدا دریافت می‌شود.'
    : !state.soundDetected && performance.now() - state.started >= 2000
      ? 'هنوز صدایی دریافت نشده؛ میکروفن انتخاب‌شده و کلید بی‌صدا را بررسی کنید.'
      : 'در انتظار صدای شما…';
}

function releaseMicrophone() {
  clearInterval(state.clock);
  cancelAnimationFrame(waveformFrame);
  state.stream?.getTracks().forEach((track) => track.stop());
  state.stream = null;
  state.analyser = null;
  state.micSamples = null;
  $('microphone-level').value = 0;
  if (state.audioContext) state.audioContext.close().catch(() => {});
  state.audioContext = null;
}

function stopRecording({ submit = true } = {}) {
  if (!state.recording) return;
  measureMicrophone();
  state.stopped = performance.now();
  state.submitRecording = submit;
  state.recording = false;
  state.finishingRecording = true;
  clearInterval(state.clock);
  cancelAnimationFrame(waveformFrame);
  // Keep the stream alive until MediaRecorder has emitted its final audio data.
  if (state.recorder && state.recorder.state !== 'inactive') state.recorder.stop();
  controls(); drawWave();
}

async function record() {
  if (state.recording) return stopRecording();
  if (state.busy || state.requestingMic || state.finishingRecording || state.sampleBusy) return;
  clearError();
  if (!window.isSecureContext) return showError('ضبط میکروفن به HTTPS یا آدرس محلی localhost نیاز دارد. صفحه را از آدرس محلی باز کنید.');
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    return showError('این مرورگر ضبط میکروفون را پشتیبانی نمی‌کند. از بارگذاری فایل یا نمونهٔ آماده استفاده کنید.');
  }
  state.requestingMic = true; controls();
  try {
    // Capture the selected input without voice-call processing that can suppress dictation.
    const audio = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
    if (state.microphone) audio.deviceId = { exact: state.microphone };
    const stream = await navigator.mediaDevices.getUserMedia({ audio, video: false });
    if (state.leaving || document.hidden) { stream.getTracks().forEach((track) => track.stop()); return; }
    state.stream = stream;
    refreshMicrophones();
    const options = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
    const mimeType = options.find((type) => MediaRecorder.isTypeSupported(type));
    const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    state.recorder = recorder;
    const chunks = [];
    let failed = false;
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onstop = async () => {
      const duration = Math.min(((state.stopped ?? performance.now()) - state.started) / 1000, state.limits.max_audio_sec);
      const silent = state.inputMeasured && !state.soundDetected && duration >= 2;
      const heard = state.soundDetected;
      const submit = state.submitRecording && !state.leaving;
      state.submitRecording = false;
      let readyToSubmit = false;
      state.recording = false;
      releaseMicrophone();
      state.recorder = null;
      try {
        if (!failed && !state.leaving) {
          const type = recorder.mimeType || 'audio/webm';
          const extension = type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm';
          const file = new File(chunks, `ضبط-تحلیل-گران-فارس.${extension}`, { type });
          await selectAudio(file, duration, 'record');
          if (silent) {
            $('microphone-status').textContent = 'در این ضبط صدایی از میکروفن دریافت نشد.';
            showError('صدایی از میکروفن دریافت نشد و ضبط برای تبدیل ارسال نشد. ورودی واقعی مثل Microphone (Realtek) را از فهرست انتخاب کنید و دوباره ضبط کنید.');
          } else if (heard) $('microphone-status').textContent = 'ضبط تمام شد؛ صدا دریافت شد.';
          readyToSubmit = !silent && state.file === file;
        }
      } finally {
        state.finishingRecording = false;
        controls(); drawWave();
      }
      if (readyToSubmit && !state.leaving) {
        if (submit && state.key) await transcribe();
        else {
          state.retryRecording = true;
          if (submit) showError('اتصال سرویس آماده نیست. از تنظیمات، اتصال را برقرار کنید و سپس «ارسال دوبارهٔ ضبط» را بزنید.');
          controls();
        }
      }
    };
    recorder.onerror = () => { failed = true; stopRecording(); showError('ضبط صدا قطع شد. دوباره تلاش کنید یا فایل صوتی انتخاب کنید.'); };
    stream.getAudioTracks().forEach((track) => track.addEventListener('ended', () => {
      if (state.recording) { stopRecording({ submit: false }); toast('اتصال میکروفن قطع شد؛ ضبط پایان یافت. برای ارسال، «ارسال دوبارهٔ ضبط» را بزنید.'); }
    }, { once: true }));
    clearAudio();
    state.inputMeasured = false;
    state.soundDetected = false;
    state.submitRecording = false;
    state.stopped = null;
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      state.audioContext = new AudioContext();
      state.audioContext.resume().catch(() => {});
      const source = state.audioContext.createMediaStreamSource(stream);
      state.analyser = state.audioContext.createAnalyser();
      state.analyser.fftSize = 1024;
      state.micSamples = new Float32Array(state.analyser.fftSize);
      source.connect(state.analyser);
    } catch { /* Recording still works if waveform analysis is unavailable. */ }
    state.recording = true;
    state.started = performance.now();
    recorder.start(250);
    state.clock = setInterval(() => {
      const duration = (performance.now() - state.started) / 1000;
      $('timer').textContent = timeLabel(duration);
      measureMicrophone();
      if (duration >= state.limits.max_audio_sec - 0.5) {
        stopRecording(); toast('ضبط به سقف زمانی رسید؛ تبدیل خودکار شروع می‌شود.');
      }
    }, 200);
    drawWave();
  } catch (error) {
    state.recording = false;
    state.finishingRecording = false;
    state.recorder = null;
    releaseMicrophone();
    const messages = {
      NotAllowedError: 'مرورگر یا ویندوز اجازهٔ میکروفن را نداد. مجوز همین آدرس و دسترسی برنامه‌های دسکتاپ در تنظیمات میکروفن ویندوز را بررسی کنید.',
      NotFoundError: 'میکروفونی پیدا نشد. دستگاه را وصل کنید و فهرست میکروفن‌ها را به‌روز کنید.',
      NotReadableError: 'مرورگر نتوانست میکروفن را باز کند. برنامه‌های ضبط یا تماس دیگر را ببندید و ورودی میکروفن را بررسی کنید.',
      OverconstrainedError: 'میکروفن انتخاب‌شده در دسترس نیست. فهرست را به‌روز و ورودی دیگری انتخاب کنید.',
      NotSupportedError: 'مرورگر نتوانست ضبط را با این قالب شروع کند. نسخهٔ به‌روز Chrome یا Edge را امتحان کنید.',
    };
    const message = messages[error.name] || 'میکروفون آماده نشد. اتصال و ورودی انتخاب‌شده را بررسی کنید.';
    showError(message);
  } finally { state.requestingMic = false; controls(); }
}

function displayResult() {
  const result = state.result;
  $('empty-state').hidden = Boolean(result) || state.busy;
  $('processing-state').hidden = !state.busy;
  $('transcript-state').hidden = !result || state.busy;
  $('result-badge').hidden = !result || state.busy;
  if (result) {
    const text = state.raw ? result.raw_text : result.text;
    $('transcript').textContent = text || 'گفتاری در این فایل تشخیص داده نشد. صدایی واضح‌تر را امتحان کنید.';
    $('transcript').setAttribute('aria-labelledby', state.raw ? 'text-raw' : 'text-final');
    $('metric-duration').textContent = `${fa.format(result.duration_sec)} ثانیه`;
    $('metric-latency').textContent = `${fa.format(result.latency_ms / 1000)} ثانیه`;
    $('metric-words').textContent = fa.format(text.trim() ? text.trim().split(/\s+/u).length : 0);
    $('result-language').textContent = result.language === 'en' ? 'English' : 'فارسی';
  } else {
    $('transcript').textContent = '';
    for (const name of ['duration', 'latency', 'words']) $(`metric-${name}`).textContent = '—';
    $('result-language').textContent = '—';
  }
  for (const name of ['final', 'raw']) {
    const active = (name === 'raw') === state.raw;
    $(`text-${name}`).classList.toggle('active', active);
    $(`text-${name}`).setAttribute('aria-selected', String(active));
    $(`text-${name}`).tabIndex = active ? 0 : -1;
  }
  controls();
}

const errorMessages = {
  unauthorized: 'کلید دسترسی معتبر نیست. از تنظیمات، اتصال خودکار را انتخاب یا کلید معتبر وارد کنید.',
  payload_too_large: 'حجم فایل بیشتر از حد مجاز است. فایل کوچک‌تری انتخاب کنید.',
  audio_too_long: 'مدت صدا بیشتر از حد مجاز است. صدا را به بخش‌های کوتاه‌تر تقسیم کنید.',
  unsupported_audio: 'این فایل صوتی خوانده نشد. یک فایل WAV، MP3 یا WEBM سالم انتخاب کنید.',
  invalid_request: 'فایل صوتی آماده نیست. دوباره فایل را انتخاب یا صدا را ضبط کنید.',
  internal_error: 'تبدیل این صدا انجام نشد. دوباره تلاش کنید؛ در صورت تکرار، وضعیت سرویس را بررسی کنید.',
};

async function transcribe() {
  if (!state.file || !state.key || state.busy || state.recording || state.finishingRecording || state.leaving) return;
  clearError();
  state.busy = true;
  state.retryRecording = false;
  state.raw = false;
  state.result = null;
  state.abort = new AbortController();
  const started = performance.now();
  $('processing-time').textContent = '۰ ثانیه';
  state.processingClock = setInterval(() => {
    $('processing-time').textContent = `${fa.format((performance.now() - started) / 1000)} ثانیه`;
  }, 500);
  displayResult();
  const form = new FormData();
  form.append('file', state.file);
  form.append('language', $('audio-language').value);
  form.append('apply_corrections', String($('apply-corrections').checked));
  const timeout = setTimeout(() => state.abort?.abort(), 180000);
  let succeeded = false;
  try {
    const response = await fetch('/v1/transcribe', { method: 'POST', body: form, headers: { Authorization: `Bearer ${state.key}` }, cache: 'no-store', signal: state.abort.signal });
    const body = await response.json();
    if (!response.ok) {
      const code = body.error?.code;
      const retry = response.headers.get('Retry-After');
      const message = code === 'rate_limited' ? `تعداد درخواست‌ها زیاد است. ${fa.format(Number(retry) || 60)} ثانیه دیگر تلاش کنید.` : code === 'server_busy' ? `سرویس مشغول است. ${fa.format(Number(retry) || 5)} ثانیه دیگر دوباره تلاش کنید.` : errorMessages[code] || 'ارسال صدا انجام نشد. وضعیت سرویس را بررسی کنید.';
      showError(message);
      return;
    }
    state.result = body;
    succeeded = true;
    toast(body.text.trim() ? 'گفتار شما به متن تبدیل شد.' : 'پردازش تمام شد؛ گفتاری تشخیص داده نشد.');
  } catch (error) {
    showError(error.name === 'AbortError' ? 'زمان انتظار تمام شد. اتصال سرویس را بررسی و دوباره تلاش کنید.' : 'ارتباط با سرویس قطع شد. وضعیت اتصال را بررسی کنید.');
  } finally {
    clearTimeout(timeout); clearInterval(state.processingClock);
    state.abort = null; state.busy = false;
    state.retryRecording = state.audioSource === 'record' && !succeeded;
    displayResult(); checkHealth();
  }
}

async function checkHealth() {
  try {
    const response = await fetch('/v1/health', { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error('unavailable');
    const health = await response.json();
    $('service-status').className = 'service-status connected';
    $('service-label').textContent = 'سرویس آماده است';
    $('service-detail').textContent = health.queue ? `${fa.format(health.queue)} درخواست در صف` : 'پردازش محلی · آمادهٔ دریافت صدا';
    const activeDevice = health.device_active || health.device;
    $('model-footer').textContent = `Whisper ${String(health.model).split(/[\\/]/).pop().replace('faster-whisper-', '')} / ${String(activeDevice).toUpperCase()}${health.compute_type ? ` · ${health.compute_type}` : ''}`;
    return true;
  } catch {
    $('service-status').className = 'service-status offline';
    $('service-label').textContent = 'سرویس در دسترس نیست';
    $('service-detail').textContent = 'اتصال به سرور را بررسی کنید';
    return false;
  }
}

async function autoConnect() {
  const response = await fetch('/test/session', { method: 'POST', headers: { 'X-Studio-Test': '1' }, cache: 'no-store' });
  if (!response.ok) throw new Error('session');
  const session = await response.json();
  state.key = session.key;
  $('api-key').value = '';
  $('connection-info').textContent = 'اتصال آزمایشی خودکار فعال است.';
  controls();
}

async function sample() {
  if (state.sampleBusy || state.busy || state.recording) return;
  clearError(); state.sampleBusy = true; controls();
  $('sample-button').firstChild.textContent = 'آماده‌سازی نمونه…';
  try {
    const response = await fetch('/test/sample', { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    if (!response.ok) throw new Error('sample');
    const blob = await response.blob();
    $('audio-language').value = 'fa';
    tab('upload');
    await selectAudio(new File([blob], 'نمونهٔ فارسی.wav', { type: 'audio/wav' }), 16.5);
    toast('نمونه آماده است؛ «تبدیل به متن» را بزنید.');
  } catch { showError('نمونه بارگذاری نشد. دوباره تلاش کنید یا فایل خودتان را انتخاب کنید.'); }
  finally { state.sampleBusy = false; $('sample-button').firstChild.textContent = 'نمونهٔ فارسی آماده'; controls(); }
}

$('tab-record').addEventListener('click', () => tab('record'));
$('tab-upload').addEventListener('click', () => tab('upload'));
for (const name of ['record', 'upload']) $(`tab-${name}`).addEventListener('keydown', (event) => {
  if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
    event.preventDefault(); tab(name === 'record' ? 'upload' : 'record', true);
  }
});
$('record-button').addEventListener('click', record);
$('microphone-device').addEventListener('change', (event) => { state.microphone = event.target.value; clearError(); });
$('microphone-refresh').addEventListener('click', refreshMicrophones);
navigator.mediaDevices?.addEventListener('devicechange', refreshMicrophones);
$('audio-file').addEventListener('change', (event) => selectAudio(event.target.files[0]));
$('remove-audio').addEventListener('click', clearAudio);
$('convert-button').addEventListener('click', transcribe);
$('sample-button').addEventListener('click', sample);
$('health-check').addEventListener('click', checkHealth);
for (const event of ['dragenter', 'dragover']) $('dropzone').addEventListener(event, (e) => { e.preventDefault(); $('dropzone').classList.add('dragover'); });
for (const event of ['dragleave', 'drop']) $('dropzone').addEventListener(event, (e) => { e.preventDefault(); $('dropzone').classList.remove('dragover'); });
$('dropzone').addEventListener('drop', (event) => { if (!state.busy && !state.recording && !state.requestingMic && !state.finishingRecording) selectAudio(event.dataTransfer.files[0]); });
for (const name of ['final', 'raw']) {
  $(`text-${name}`).addEventListener('click', () => { state.raw = name === 'raw'; displayResult(); });
  $(`text-${name}`).addEventListener('keydown', (event) => {
    if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      event.preventDefault(); state.raw = !state.raw; displayResult(); $(`text-${state.raw ? 'raw' : 'final'}`).focus();
    }
  });
}
$('clear-button').addEventListener('click', () => { state.result = null; displayResult(); toast('نتیجه پاک شد.'); });
$('copy-button').addEventListener('click', async () => {
  if (!state.result) return;
  try { await navigator.clipboard.writeText(state.raw ? state.result.raw_text : state.result.text); toast('متن کپی شد.'); }
  catch {
    const range = document.createRange(); range.selectNodeContents($('transcript'));
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    toast('متن انتخاب شد؛ برای کپی از کلیدهای Ctrl+C استفاده کنید.');
  }
});
for (const name of ['help', 'connection']) {
  $(`${name}-open`).addEventListener('click', () => $(`${name}-dialog`).showModal());
  $(`${name}-close`).addEventListener('click', () => $(`${name}-dialog`).close());
  $(`${name}-dialog`).addEventListener('click', (event) => { if (event.target === $(`${name}-dialog`)) { const rect = event.target.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) event.target.close(); } });
}
$('connection-dialog').addEventListener('close', () => { $('api-key').value = ''; });
$('connection-save').addEventListener('click', () => {
  const key = $('api-key').value.trim();
  if (!key) { $('connection-info').textContent = 'ابتدا کلید را وارد کنید یا اتصال خودکار را بزنید.'; return; }
  state.key = key; $('api-key').value = ''; $('connection-info').textContent = 'کلید واردشده برای درخواست بعدی استفاده می‌شود.';
  $('connection-dialog').close(); clearError(); controls(); toast('کلید دسترسی تنظیم شد.');
});
$('connection-reset').addEventListener('click', async () => {
  try { await autoConnect(); $('connection-dialog').close(); clearError(); toast('اتصال خودکار برقرار شد.'); }
  catch { $('connection-info').textContent = 'اتصال خودکار انجام نشد. وضعیت سرور را بررسی کنید.'; }
});
window.addEventListener('resize', () => { if (!state.recording) drawWave(); });
window.addEventListener('pagehide', () => { state.leaving = true; state.submitRecording = false; state.abort?.abort(); releaseMicrophone(); if (state.audioURL) URL.revokeObjectURL(state.audioURL); state.key = ''; });
window.addEventListener('pageshow', (event) => { if (event.persisted) { state.leaving = false; return initialize(); } });
document.addEventListener('visibilitychange', () => { if (document.hidden && state.recording) { stopRecording({ submit: false }); toast('با خروج از صفحه، ضبط متوقف شد. برای ارسال، «ارسال دوبارهٔ ضبط» را بزنید.'); } });

async function initialize() {
  drawWave();
  refreshMicrophones();
  try {
    const response = await fetch('/test/config', { cache: 'no-store' });
    if (!response.ok) throw new Error('config');
    const config = await response.json(); state.limits = config;
    document.querySelector('.time-limit').textContent = `/ ${timeLabel(config.max_audio_sec)}`;
    await autoConnect();
  } catch { showError('اتصال آزمایشی آماده نشد. از تنظیمات اتصال دوباره تلاش کنید.'); }
  await checkHealth(); controls();
}
initialize();
setInterval(() => { if (!document.hidden) checkHealth(); }, 30000);
