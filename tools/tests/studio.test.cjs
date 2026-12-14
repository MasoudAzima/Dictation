const assert = require('node:assert/strict');
const { File } = require('node:buffer');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(path.join(__dirname, '../../web/studio.js'), 'utf8');

// Use synthetic samples only. These tests never open a microphone or make HTTP requests.
async function openStudio(overrides = {}) {
  const settings = {
    level: 0, reducedMotion: false, contextState: 'running',
    devices: [{ kind: 'audioinput', deviceId: 'realtek', label: 'Microphone (Realtek)' }],
    ...overrides,
  };
  const elements = new Map();
  const intervals = new Map();
  const captureRequests = [];
  const transcribeRequests = [];
  const recorders = [];
  const contexts = [];
  const deviceListeners = new Map();
  const windowListeners = new Map();
  const documentListeners = new Map();
  let now = 0;
  let nextTimer = 0;

  class Element {
    constructor(id) {
      this.id = id;
      this.hidden = ['error-message', 'selected-audio'].includes(id);
      this.value = id === 'audio-language' ? 'fa' : '';
      this.checked = id === 'apply-corrections';
      this.textContent = '';
      this.listeners = new Map();
      const classes = new Set();
      this.classList = {
        toggle(name, enabled) { if (enabled) classes.add(name); else classes.delete(name); },
        contains(name) { return classes.has(name); },
      };
    }
    addEventListener(name, listener) { this.listeners.set(name, listener); }
    emit(name) { return this.listeners.get(name)?.({ target: this }); }
    setAttribute() {}
    removeAttribute() {}
    pause() {}
    load() {}
    getBoundingClientRect() { return { width: 0, height: 0 }; }
    replaceChildren(...children) { this.children = children; }
  }

  const element = (id) => {
    if (!elements.has(id)) elements.set(id, new Element(id));
    return elements.get(id);
  };
  const track = {
    stopped: false, muted: false, listeners: new Map(),
    stop() { this.stopped = true; },
    addEventListener(name, listener) { this.listeners.set(name, listener); },
  };
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] };

  class Recorder {
    static isTypeSupported(type) { return type === 'audio/webm;codecs=opus'; }
    constructor(input, options) {
      this.stream = input;
      this.mimeType = options?.mimeType || 'audio/webm';
      this.state = 'inactive';
      recorders.push(this);
    }
    start() {
      if (settings.startError) throw settings.startError;
      this.state = 'recording';
    }
    stop() { this.state = 'inactive'; }
    async finish() {
      this.ondataavailable({ data: new Blob(settings.emptyRecording ? [] : ['synthetic audio']) });
      await this.onstop();
    }
  }

  class AudioContext {
    constructor() { this.state = settings.contextState; contexts.push(this); }
    resume() { this.resumed = true; return Promise.resolve(); }
    close() { this.state = 'closed'; return Promise.resolve(); }
    createMediaStreamSource() { return { connect() {} }; }
    createAnalyser() {
      if (settings.analyserError) throw new Error('Analysis unavailable');
      return { fftSize: 1024, getFloatTimeDomainData(samples) { samples.fill(settings.level); } };
    }
  }

  const mediaDevices = {
    async getUserMedia(constraints) {
      captureRequests.push(JSON.parse(JSON.stringify(constraints)));
      if (settings.captureError) throw settings.captureError;
      return stream;
    },
    async enumerateDevices() { return settings.devices; },
    addEventListener(name, listener) { deviceListeners.set(name, listener); },
  };
  const context = vm.createContext({
    console, Blob, File, FormData, AbortSignal, AbortController,
    performance: { now: () => now },
    navigator: { mediaDevices },
    window: {
      isSecureContext: true, AudioContext, MediaRecorder: Recorder,
      matchMedia: () => ({ matches: settings.reducedMotion }),
      addEventListener(name, listener) { windowListeners.set(name, listener); },
    },
    document: {
      hidden: false, getElementById: element, querySelector: element,
      createElement: (tag) => new Element(tag),
      addEventListener(name, listener) { documentListeners.set(name, listener); },
    },
    MediaRecorder: Recorder,
    URL: { createObjectURL: () => 'blob:synthetic', revokeObjectURL() {} },
    requestAnimationFrame: () => 1, cancelAnimationFrame() {},
    setTimeout: () => ++nextTimer, clearTimeout() {},
    setInterval(fn, delay) { const id = ++nextTimer; intervals.set(id, { fn, delay }); return id; },
    clearInterval(id) { intervals.delete(id); },
    async fetch(url, options) {
      if (url === '/v1/transcribe') {
        transcribeRequests.push(options);
        if (settings.transcribeWait) await settings.transcribeWait;
        if (settings.transcribeError) throw settings.transcribeError;
        return {
          ok: !settings.transcribeStatus || settings.transcribeStatus === 200,
          headers: { get: () => null },
          json: async () => settings.transcribeBody || {
            text: 'Synthetic test speech.', raw_text: 'Synthetic test speech.',
            language: 'fa', duration_sec: 3, latency_ms: 100, request_id: 'test-request',
          },
        };
      }
      const bodies = {
        '/test/config': { max_audio_sec: 120, max_upload_bytes: 25 * 1024 * 1024 },
        '/test/session': { key: 'test-key' },
        '/v1/health': { model: 'test', device: 'cpu', queue: 0 },
      };
      assert.ok(Object.hasOwn(bodies, url), `Unexpected request: ${url}`);
      return { ok: !(url === '/test/session' && settings.noKey), json: async () => bodies[url] };
    },
  });
  vm.runInContext(`${source}\nglobalThis.studio = { record, stopRecording, refreshMicrophones, selectAudio, transcribe, state };`, context);
  await new Promise(setImmediate);
  return {
    ...context.studio, element, settings, track, recorders, contexts, captureRequests, transcribeRequests,
    deviceListeners, windowListeners, documentListeners, document: context.document,
    advance(milliseconds) {
      now += milliseconds;
      for (const interval of intervals.values()) if (interval.delay === 200) interval.fn();
    },
  };
}

test('selects the requested microphone without echo, noise or gain processing', async () => {
  const studio = await openStudio();
  const picker = studio.element('microphone-device');
  assert.equal(picker.children[1].textContent, 'Microphone (Realtek)');
  picker.value = 'realtek';
  picker.emit('change');
  await studio.record();
  assert.deepEqual(studio.captureRequests, [{
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, deviceId: { exact: 'realtek' } },
    video: false,
  }]);
  assert.equal(picker.disabled, true);
  assert.equal(studio.contexts[0].resumed, true);
});

test('keeps the microphone alive until final data arrives and prevents overlapping recordings', async () => {
  const studio = await openStudio({ level: 0.02 });
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  assert.equal(studio.track.stopped, false);
  assert.equal(studio.element('record-button').disabled, true);
  await studio.record();
  assert.equal(studio.captureRequests.length, 1);
  await studio.recorders[0].finish();
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.state.file.size > 0, true);
  assert.equal(studio.element('selected-audio').hidden, false);
  assert.equal(studio.element('convert-button').disabled, false);
  assert.equal(studio.element('record-button').disabled, false);
  assert.equal(studio.contexts[0].state, 'closed');
  assert.equal(studio.transcribeRequests.length, 1);
  assert.equal(studio.element('convert-button').hidden, true);
});

test('warns about a silent input while keeping the recording available for playback', async () => {
  const studio = await openStudio({ level: 0 });
  await studio.record();
  studio.advance(3000);
  assert.match(studio.element('microphone-status').textContent, /هنوز صدایی دریافت نشده/);
  assert.equal(studio.element('microphone-level').value, 0);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.element('error-message').hidden, false);
  assert.match(studio.element('error-message').textContent, /صدایی از میکروفن دریافت نشد/);
  assert.equal(studio.element('selected-audio').hidden, false);
  assert.equal(studio.element('convert-button').disabled, false);
  assert.equal(studio.transcribeRequests.length, 0);
});

test('detects sound with reduced motion enabled and remembers it through a quiet ending', async () => {
  const studio = await openStudio({ level: 0.02, reducedMotion: true });
  await studio.record();
  studio.advance(200);
  assert.ok(studio.element('microphone-level').value > 0);
  assert.match(studio.element('microphone-status').textContent, /صدا دریافت می‌شود/);
  studio.settings.level = 0;
  studio.advance(3000);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.element('error-message').hidden, true);
  assert.match(studio.element('microphone-status').textContent, /ضبط تمام شد؛ صدا دریافت شد/);
});

for (const overrides of [{ analyserError: true }, { contextState: 'suspended' }]) {
  test(`does not report silence when input measurement is unavailable (${Object.keys(overrides)[0]})`, async () => {
    const studio = await openStudio(overrides);
    await studio.record();
    studio.advance(3000);
    studio.stopRecording();
    await studio.recorders[0].finish();
    assert.equal(studio.element('error-message').hidden, true);
    assert.ok(studio.state.file.size > 0);
    assert.equal(studio.track.stopped, true);
  });
}

test('does not retry a denied microphone permission and restores controls', async () => {
  const studio = await openStudio({ captureError: { name: 'NotAllowedError' } });
  await studio.record();
  assert.equal(studio.captureRequests.length, 1);
  assert.equal(studio.element('record-button').disabled, false);
  assert.equal(studio.element('microphone-device').disabled, false);
  assert.equal(studio.element('error-message').hidden, false);
  assert.match(studio.element('error-message').textContent, /مرورگر یا ویندوز/);
});

test('releases resources and clears the recording state when MediaRecorder cannot start', async () => {
  const studio = await openStudio({ startError: { name: 'NotSupportedError' } });
  await studio.record();
  assert.equal(studio.state.recording, false);
  assert.equal(studio.state.finishingRecording, false);
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.contexts[0].state, 'closed');
  assert.equal(studio.element('record-button').disabled, false);
  assert.equal(studio.element('record-label').textContent, 'شروع ضبط');
});

test('a device disconnection finishes the recording and frees its resources', async () => {
  const studio = await openStudio({ level: 0.02 });
  await studio.record();
  studio.advance(3000);
  studio.track.listeners.get('ended')();
  assert.equal(studio.state.recording, false);
  await studio.recorders[0].finish();
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.element('record-button').disabled, false);
  assert.equal(studio.transcribeRequests.length, 0);
  assert.equal(studio.element('convert-button').hidden, false);
});

test('a recorder error is preserved and does not offer partial audio for conversion', async () => {
  const studio = await openStudio();
  await studio.record();
  studio.recorders[0].onerror();
  await studio.recorders[0].finish();
  assert.equal(studio.element('error-message').hidden, false);
  assert.match(studio.element('error-message').textContent, /ضبط صدا قطع شد/);
  assert.equal(studio.element('selected-audio').hidden, true);
  assert.equal(studio.element('record-button').disabled, false);
});

test('device discovery preserves a selected input and falls back when it is removed', async () => {
  const studio = await openStudio();
  const picker = studio.element('microphone-device');
  picker.value = 'realtek';
  picker.emit('change');
  await studio.refreshMicrophones();
  assert.equal(picker.value, 'realtek');
  studio.settings.devices = [{ kind: 'audioinput', deviceId: 'usb', label: 'USB microphone' }];
  await studio.deviceListeners.get('devicechange')();
  assert.equal(picker.value, '');
  assert.equal(picker.children[1].textContent, 'USB microphone');
  assert.equal(studio.captureRequests.length, 0);
});

test('microphone mode converts automatically after stop using the chosen language and corrections', async () => {
  const studio = await openStudio({ level: 0.02 });
  assert.equal(studio.element('convert-button').hidden, true);
  studio.element('audio-language').value = 'en';
  studio.element('apply-corrections').checked = false;
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  assert.equal(studio.transcribeRequests.length, 0);
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 1);
  const request = studio.transcribeRequests[0];
  assert.equal(request.body.get('language'), 'en');
  assert.equal(request.body.get('apply_corrections'), 'false');
  assert.ok(request.body.get('file').size > 0);
  assert.equal(studio.state.result.text, 'Synthetic test speech.');
  assert.equal(studio.element('convert-button').hidden, true);
});

test('file uploads require the convert button and do not start an automatic request', async () => {
  const studio = await openStudio();
  studio.element('tab-upload').emit('click');
  assert.equal(studio.element('convert-button').hidden, false);
  await studio.selectAudio(new File(['synthetic audio'], 'upload.wav', { type: 'audio/wav' }));
  assert.equal(studio.transcribeRequests.length, 0);
  assert.equal(studio.element('convert-button').disabled, false);
  await studio.element('convert-button').emit('click');
  assert.equal(studio.transcribeRequests.length, 1);
});

test('automatic conversion keeps controls locked and ignores duplicate submissions', async () => {
  let release;
  const studio = await openStudio({ level: 0.02, transcribeWait: new Promise(resolve => { release = resolve; }) });
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  const finished = studio.recorders[0].finish();
  await new Promise(setImmediate);
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.element('record-button').disabled, true);
  assert.equal(studio.element('record-label').textContent, 'در حال تبدیل…');
  await studio.record();
  await studio.transcribe();
  assert.equal(studio.captureRequests.length, 1);
  assert.equal(studio.transcribeRequests.length, 1);
  release();
  await finished;
  assert.equal(studio.element('record-button').disabled, false);
});

test('an automatic conversion failure offers retry for the same clip and clears the old result', async () => {
  const studio = await openStudio({ level: 0.02, transcribeError: new TypeError('Network unavailable') });
  studio.state.result = { text: 'Previous result' };
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.state.result, null);
  assert.equal(studio.element('error-message').hidden, false);
  assert.equal(studio.element('convert-button').hidden, false);
  assert.equal(studio.element('convert-label').textContent, 'ارسال دوبارهٔ ضبط');
  const recordedFile = studio.state.file;
  studio.settings.transcribeError = null;
  await studio.element('convert-button').emit('click');
  assert.equal(studio.transcribeRequests.length, 2);
  assert.equal(studio.state.file, recordedFile);
  assert.equal(studio.element('convert-button').hidden, true);
  assert.equal(studio.element('error-message').hidden, true);
});

test('an HTTP error during automatic conversion offers retry', async () => {
  const studio = await openStudio({
    level: 0.02, transcribeStatus: 503, transcribeBody: { error: { code: 'server_busy' } },
  });
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.element('error-message').hidden, false);
  assert.equal(studio.element('convert-button').hidden, false);
  assert.equal(studio.element('record-button').disabled, false);
});

test('a missing API key preserves the clip and explains how to reconnect', async () => {
  const studio = await openStudio({ level: 0.02, noKey: true });
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 0);
  assert.ok(studio.state.file.size > 0);
  assert.match(studio.element('error-message').textContent, /اتصال سرویس آماده نیست/);
  assert.equal(studio.element('convert-button').hidden, false);
});

test('an empty recording is never submitted automatically', async () => {
  const studio = await openStudio({ level: 0.02, emptyRecording: true });
  await studio.record();
  studio.advance(3000);
  studio.stopRecording();
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 0);
  assert.match(studio.element('error-message').textContent, /فایل صوتی خالی/);
});

test('reaching the recording limit automatically converts the completed clip', async () => {
  const studio = await openStudio({ level: 0.02 });
  await studio.record();
  studio.advance(120000);
  assert.equal(studio.state.recording, false);
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 1);
});

test('leaving the tab stops capture without uploading a partial recording', async () => {
  const studio = await openStudio({ level: 0.02 });
  await studio.record();
  studio.advance(3000);
  studio.document.hidden = true;
  studio.documentListeners.get('visibilitychange')();
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 0);
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.element('convert-button').hidden, false);
});

test('closing the page releases the microphone without an automatic upload', async () => {
  const studio = await openStudio({ level: 0.02 });
  await studio.record();
  studio.advance(3000);
  studio.windowListeners.get('pagehide')();
  await studio.recorders[0].finish();
  assert.equal(studio.transcribeRequests.length, 0);
  assert.equal(studio.track.stopped, true);
  assert.equal(studio.state.key, '');
});

test('returning from the browser back-forward cache reconnects the page', async () => {
  const studio = await openStudio();
  studio.windowListeners.get('pagehide')();
  assert.equal(studio.state.leaving, true);
  await studio.windowListeners.get('pageshow')({ persisted: true });
  assert.equal(studio.state.leaving, false);
  assert.equal(studio.state.key, 'test-key');
  await studio.record();
  assert.equal(studio.state.recording, true);
});
