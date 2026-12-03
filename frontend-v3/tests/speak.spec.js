const { test, expect } = require('@playwright/test');
const { mockDataHost, pressSoftKey, goToSearchFromDiary } = require('./helpers');

// Fakes the microphone + Web Audio so no real hardware is touched.
// window.__micDeny = true makes getUserMedia reject (permission denied);
// window.__feedAudio(seconds, amplitude) pushes that much fake audio
// through the ScriptProcessor the app created.
async function mockMic(page) {
  await page.addInitScript(function () {
    window.__tracksStopped = 0;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: function () {
          if (window.__micDeny) return Promise.reject(new Error('NotAllowedError'));
          return Promise.resolve({ getTracks: function () { return [{ stop: function () { window.__tracksStopped++; } }]; } });
        }
      }
    });
    function FakeAudioContext() { this.sampleRate = 48000; this.destination = {}; }
    FakeAudioContext.prototype.createMediaStreamSource = function () { return { connect: function () {}, disconnect: function () {} }; };
    FakeAudioContext.prototype.createScriptProcessor = function (size) {
      var proc = { bufferSize: size, connect: function () {}, disconnect: function () {}, onaudioprocess: null };
      window.__proc = proc;
      return proc;
    };
    FakeAudioContext.prototype.resume = function () { return Promise.resolve(); };
    FakeAudioContext.prototype.close = function () { return Promise.resolve(); };
    window.AudioContext = FakeAudioContext;
    window.__feedAudio = function (seconds, amplitude) {
      var size = window.__proc.bufferSize;
      var buffers = Math.ceil(seconds * 48000 / size);
      for (var b = 0; b < buffers; b++) {
        var data = new Float32Array(size);
        for (var i = 0; i < size; i++) data[i] = amplitude * Math.sin(i / 10);
        if (window.__proc.onaudioprocess) window.__proc.onaudioprocess({ inputBuffer: { getChannelData: function () { return data; } } });
      }
    };
  });
}

async function openSpeakAndRecord(page) {
  await goToSearchFromDiary(page);
  await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
  await pressSoftKey(page, 'SoftLeft');
  await expect(page.locator('#panel-speak')).toHaveAttribute('data-state', 'recording');
}

var THREE_ITEMS = {
  transcript: 'an apple, a quest bar and some pad thai',
  items: [
    { spoken: 'an apple', kind: 'food', foodId: '0de56cfb-14a5-5bc1-ad1b-c93cceb61a2b', name: 'Apple, Raw', servingName: '1 medium', quantity: 2, calories: 190 },
    { spoken: 'a quest bar', kind: 'branded', name: 'QUEST BAR', servingName: 'bar', quantity: 1, calories: 180,
      food: { name: 'QUEST BAR', upc: '000123', servings: [{ name: 'bar', quantity: 1, calories: 180, fat: 7, carbohydrates: 22, protein: 21 }] } },
    { spoken: 'some pad thai', kind: 'guess', name: 'Pad thai', calories: 650 }
  ]
};

test.beforeEach(async ({ page }) => {
  await mockDataHost(page);
  await mockMic(page);
  await page.goto('/');
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
});

test('Search\'s left softkey is Speak; it opens a red, recording mic, and Backspace on Search still goes back', async ({ page }) => {
  await goToSearchFromDiary(page);
  await expect(page.locator('#sk-left')).toHaveText('Speak');

  await page.locator('#input-search').blur();
  await page.keyboard.press('Backspace');
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');

  await openSpeakAndRecord(page);
  await expect(page.locator('#sk-left')).toHaveText('Cancel');
  await expect(page.locator('#sk-center')).toHaveText('Done');
  await expect(page.locator('#btn-speak-mic')).toHaveCSS('color', 'rgb(211, 47, 47)');

  // The level fill rises with the input.
  await page.evaluate(function () { window.__feedAudio(0.5, 0.2); });
  var height = await page.locator('#speak-mic-level').getAttribute('height');
  expect(parseFloat(height)).toBeGreaterThan(1);

  // Cancel stops the mic and goes back to Search.
  await pressSoftKey(page, 'SoftLeft');
  await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
  expect(await page.evaluate(function () { return window.__tracksStopped; })).toBe(1);
});

test('Done uploads a WAV and adds every item straight to the diary', async ({ page }) => {
  var body = null;
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) {
    body = route.request().postDataJSON();
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(THREE_ITEMS) });
  });

  await openSpeakAndRecord(page);
  await page.evaluate(function () { window.__feedAudio(1.5, 0.2); });
  await page.locator('#sk-center').click();

  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  await expect(page.locator('.status-toast')).toHaveText('Added 3 items (1 estimated)');
  await expect(page.locator('#panel-diary .food-row-name')).toHaveText(['Apple, Raw', 'QUEST BAR', 'Pad thai']);
  await expect(page.locator('#panel-diary .food-row-serving').first()).toHaveText('2 1 medium');
  await expect(page.locator('#sum-calories')).toHaveText('1020');

  expect(body.mimeType).toBe('audio/wav');
  expect(body.csrf).toBe('test-csrf');
  // "RIFF....WAVE" — and 1.5 s of 16 kHz 16-bit mono is ~48 KB of samples.
  var header = Buffer.from(body.audio, 'base64');
  expect(header.toString('ascii', 0, 4)).toBe('RIFF');
  expect(header.toString('ascii', 8, 12)).toBe('WAVE');
  expect(header.readUInt32LE(24)).toBe(16000);
  expect(header.length).toBeGreaterThan(44 + 1.4 * 16000 * 2);
});

test('a matched food this device does not have falls back to a guesstimate', async ({ page }) => {
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) {
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ transcript: '', items: [
      { spoken: 'my chili', kind: 'food', foodId: 'not-on-this-device', name: 'Chili', servingName: 'serving', quantity: 1, calories: 400 }
    ] }) });
  });
  await openSpeakAndRecord(page);
  await page.evaluate(function () { window.__feedAudio(1, 0.2); });
  await page.locator('#sk-center').click();
  await expect(page.locator('.status-toast')).toHaveText('Added 1 item (1 estimated)');
  await expect(page.locator('#panel-diary .food-row-name')).toHaveText(['Chili']);
  await expect(page.locator('#sum-calories')).toHaveText('400');
});

test('recording counts down the last 10 seconds and stops itself at 90', async ({ page }) => {
  var called = false;
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) {
    called = true;
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(THREE_ITEMS) });
  });
  await page.clock.install();
  await openSpeakAndRecord(page);
  await page.evaluate(function () { window.__feedAudio(1, 0.2); });
  await page.clock.runFor(79000);
  await expect(page.locator('#speak-status')).toHaveText('Listening… say what you ate, then press Done');
  await page.clock.runFor(2000);
  await expect(page.locator('#speak-status')).toHaveText('Stopping in 9s… press Done when finished');
  await page.clock.runFor(9000);
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  expect(called).toBe(true);
});

test('a too-short recording is not uploaded', async ({ page }) => {
  var called = false;
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) { called = true; route.abort(); });
  await openSpeakAndRecord(page);
  await page.evaluate(function () { window.__feedAudio(0.1, 0.2); });
  await page.locator('#sk-center').click();
  await expect(page.locator('.status-toast')).toHaveText("Didn't hear anything, please try again");
  await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
  expect(called).toBe(false);
});

test('a silent recording (dead or wrong mic) is not uploaded', async ({ page }) => {
  var called = false;
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) { called = true; route.abort(); });
  await openSpeakAndRecord(page);
  await page.evaluate(function () { window.__feedAudio(2, 0.002); });
  await page.locator('#sk-center').click();
  await expect(page.locator('.status-toast')).toHaveText("Didn't hear anything, check your microphone");
  await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
  expect(called).toBe(false);
});

test('denied microphone permission returns to Search with an error', async ({ page }) => {
  await page.evaluate(function () { window.__micDeny = true; });
  await goToSearchFromDiary(page);
  await pressSoftKey(page, 'SoftLeft');
  await expect(page.locator('.status-toast')).toHaveText('Microphone permission was denied');
  await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
});

test('server errors (daily limit, paywall, empty result) show a message and return to Search', async ({ page }) => {
  var responses = [
    { status: 429, body: { message: 'Daily Speak limit reached, try again tomorrow' }, toast: 'Daily Speak limit reached, try again tomorrow' },
    { status: 402, body: { message: 'This feature is part of the paid plan' }, toast: 'This feature is part of the paid plan' },
    { status: 200, body: { transcript: 'hello there', items: [] }, toast: 'Heard "hello there" but no foods' },
    { status: 200, body: { transcript: '', items: [], silent: true }, toast: "Didn't hear anything, check your microphone" },
    { status: 200, body: { transcript: '', items: [] }, toast: "Didn't catch any foods, please try again" }
  ];
  var current = null;
  await page.route('https://api.calories.elliscode.com/voice/log', function (route) {
    route.fulfill({ status: current.status, contentType: 'application/json', body: JSON.stringify(current.body) });
  });
  for (var r of responses) {
    current = r;
    await page.evaluate(function () { showDiaryPanel(); });
    await openSpeakAndRecord(page);
    await page.evaluate(function () { window.__feedAudio(1, 0.2); });
    await page.locator('#sk-center').click();
    await expect(page.locator('.status-toast')).toHaveText(r.toast);
    await expect(page.locator('#panel-search')).toHaveAttribute('active', 'true');
  }
});

test('picking a recipe ingredient keeps Back on the left softkey and hides the mic button', async ({ page }) => {
  await page.evaluate(function () { showSearchPanelForRecipeIngredient(); });
  await expect(page.locator('#sk-left')).toHaveText('Back');
  await expect(page.locator('#btn-speak')).toBeHidden();
});

test.describe('touch layout', () => {
  test.use({ viewport: { width: 400, height: 700 } });

  test('Search shows a mic button; the top bar back arrow still goes back', async ({ page }) => {
    await goToSearchFromDiary(page);
    await expect(page.locator('#btn-speak')).toBeVisible();
    await expect(page.locator('#topbar-back')).toHaveAttribute('aria-label', 'Back');

    await page.locator('#btn-speak').click();
    await expect(page.locator('#panel-speak')).toHaveAttribute('data-state', 'recording');
    await expect(page.locator('#btn-speak')).toBeHidden(); // lives on Search only

    // Tapping the mic means Done.
    await page.route('https://api.calories.elliscode.com/voice/log', function (route) {
      route.fulfill({ contentType: 'application/json', body: JSON.stringify(THREE_ITEMS) });
    });
    await page.evaluate(function () { window.__feedAudio(1, 0.2); });
    await page.locator('#btn-speak-mic').click();
    await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');

    await goToSearchFromDiary(page);
    await page.locator('#topbar-back').click();
    await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  });
});
