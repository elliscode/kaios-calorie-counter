const path = require('path');

// `opts.afterAddFood` seeds the "After I add a food…" setting (app.js's
// getAfterAddFood/'afterAddFood' localStorage key) before the app boots, via
// addInitScript so it's in place before any of the app's own code runs.
// Defaults to 'direct' (today's instant-add behavior) since that's what
// every test written before that setting existed already assumes — pass
// `{ afterAddFood: null }` to skip seeding entirely and exercise the app's
// real default ('modify') instead, as after-add-food.spec.js does.
//
// `opts.mealsEnabled` similarly seeds app.js's getMealsEnabled/'mealsEnabled'
// key. Defaults to 'false' since every test written before Meals defaulted
// on assumes a flat, ungrouped diary list — pass `{ mealsEnabled: null }` to
// skip seeding entirely and exercise the app's real default (on) instead, as
// meals.spec.js's own default-behavior test does. Unlike afterAddFood above,
// this only seeds when nothing is stored yet (addInitScript reruns on every
// navigation, and several meals.spec.js tests toggle the setting via the UI
// then reload mid-test to check it persisted — an unconditional
// localStorage.setItem here would silently stomp that real change back to
// the seed on every such reload).
// Seeds a fake CSRF token once per tab (sessionStorage guards reloads, so a
// test that logs out and reloads stays logged out).
async function seedLoggedIn(page) {
  await page.addInitScript(function () {
    if (localStorage.getItem('csrf') === null && !sessionStorage.getItem('csrfSeeded')) {
      localStorage.setItem('csrf', 'test-csrf');
      sessionStorage.setItem('csrfSeeded', '1');
    }
  });
}

async function mockDataHost(page, opts) {
  opts = opts || {};
  var afterAddFood = 'afterAddFood' in opts ? opts.afterAddFood : 'direct';
  if (afterAddFood) {
    await page.addInitScript(function (mode) {
      localStorage.setItem('afterAddFood', mode);
    }, afterAddFood);
  }
  var mealsEnabled = 'mealsEnabled' in opts ? opts.mealsEnabled : 'false';
  if (mealsEnabled !== null) {
    await page.addInitScript(function (val) {
      if (localStorage.getItem('mealsEnabled') === null) localStorage.setItem('mealsEnabled', val);
    }, mealsEnabled);
  }
  // `opts.loggedIn` (default true) seeds a fake CSRF token — the app now
  // requires login for everything, so without one every test would land on
  // the login screen. Pass `{ loggedIn: false }` to start logged out. Same
  // "only if unset" rule as mealsEnabled, so a test that logs out and
  // reloads stays logged out.
  var loggedIn = 'loggedIn' in opts ? opts.loggedIn : true;
  if (loggedIn) await seedLoggedIn(page);
  // Catch-all for every API call (login means boot-time sync, account
  // refresh, etc. now always fire) — aborted, which the app treats as a
  // non-fatal network error. Registered first so any test's own, more
  // specific page.route('https://api.calories.elliscode.com/...') wins.
  await page.route('https://api.calories.elliscode.com/**', function (route) {
    route.abort();
  });
  await page.route('https://calories.elliscode.com/manifest.json', function (route) {
    route.fulfill({ path: path.join(__dirname, 'fixtures/manifest.json') });
  });
  await page.route('https://calories.elliscode.com/sample-foods.json', function (route) {
    route.fulfill({ path: path.join(__dirname, 'fixtures/sample-foods.json') });
  });
  // Default catch-all for /search — showSearchPanel() fires a warm request
  // the instant Search opens (see triggerWarmSearch in app.js), so every
  // test that navigates to Search now issues a /search call whether or not
  // it cares about remote search. Without this, that call would fall
  // through to the real network. { warmed: true } is a safe default response
  // for a real query too — it's not an array, so triggerRemoteSearch treats
  // it as zero remote results (see its `Array.isArray(res.data)` check).
  // Tests that care about remote search results/warm-call timing override
  // this with their own more specific page.route('.../search', ...) — the
  // most recently registered route wins.
  await page.route('https://api.calories.elliscode.com/search', function (route) {
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ warmed: true }) });
  });
}

// KaiOS softkeys ('SoftLeft'/'SoftRight') aren't real browser keys Playwright
// can synthesize via keyboard.press, so dispatch them directly against the
// same document-level 'keydown' listener the app registers.
async function pressSoftKey(page, key) {
  await page.evaluate(function (k) {
    document.dispatchEvent(new KeyboardEvent('keydown', { key: k }));
  }, key);
}

// Diary -> Search is via the permanent "+ Add Food" button at ≤240px, or
// its >240px touchscreen-UI replacement, the Diary bottom nav's Add button
// (see css/bottom-nav.css) — both call the same showSearchPanel action.
// The `:visible` selector + Playwright's built-in auto-waiting picks
// whichever one the current viewport actually shows, without a one-shot
// isVisible() check racing the Diary panel's own show/hide transition.
async function goToSearchFromDiary(page) {
  await page.locator('#btn-diary-add-food:visible, #btn-bottom-nav-add:visible').click();
}

// Replaces the vendored ZXing build with tests/fixtures/fake-zxing.js so
// scan tests never touch real camera hardware — see that file for what it
// exposes. Must be called before page.goto('/'), same as mockDataHost.
async function mockZxing(page) {
  await page.route('**/js/vendor/zxing.min.js', function (route) {
    route.fulfill({ path: path.join(__dirname, 'fixtures/fake-zxing.js'), contentType: 'application/javascript' });
  });
}

// Clicks the scan button, waits for showScanPanel() to have actually started
// a "scan" (i.e. fake-zxing.js's decodeFromConstraints has run and installed
// its hook), then simulates a successful decode of `upc`. `format` is a
// ZXing.BarcodeFormat key (e.g. 'UPC_E', 'EAN_13') — omit for the default
// (UPC_A), which is all most tests care about.
async function scanBarcode(page, upc, format) {
  await page.locator('#btn-scan-upc').click();
  await page.waitForFunction(function () { return typeof window.__zxingEmit === 'function'; });
  await page.evaluate(function (args) {
    var fmt = args.format ? window.ZXing.BarcodeFormat[args.format] : undefined;
    window.__zxingEmit(args.code, fmt);
  }, { code: upc, format: format });
}

module.exports = {
  seedLoggedIn: seedLoggedIn,
  mockDataHost: mockDataHost,
  pressSoftKey: pressSoftKey,
  goToSearchFromDiary: goToSearchFromDiary,
  mockZxing: mockZxing,
  scanBarcode: scanBarcode
};
