const { test, expect } = require('@playwright/test');
const { mockDataHost } = require('./helpers');

// The diary entry's free-text Note (panel-servings, edit mode). Speak fills
// it with "Transcribed from: …"; anyone can add, change or clear it.

test.beforeEach(async ({ page }) => {
  await mockDataHost(page);
  await page.goto('/');
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
});

async function addGuesstimate(page, extra) {
  await page.evaluate(function (extra) {
    var entry = Object.assign(buildGuesstimateEntry('Snack', 100, null), extra || {});
    return new Promise(function (resolve) {
      dbAddDiaryEntry(entry, function () { showDiaryPanel(); resolve(); });
    });
  }, extra || null);
  await expect(page.locator('#panel-diary .food-row', { hasText: 'Snack' })).toHaveCount(1);
}

async function openSnack(page) {
  await page.locator('#panel-diary .food-row', { hasText: 'Snack' }).click();
  await expect(page.locator('#panel-servings')).toHaveAttribute('active', 'true');
}

test('a note can be added, survives a reload, and can be cleared', async ({ page }) => {
  await addGuesstimate(page);
  await expect(page.locator('#panel-diary .food-row-note-mark')).toHaveCount(0);

  await openSnack(page);
  await expect(page.locator('#input-diary-note')).toBeVisible();
  await expect(page.locator('#input-diary-note')).toHaveValue('');
  await page.locator('#input-diary-note').fill('  from the vending machine  ');
  await page.locator('#sk-center').click();
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  await expect(page.locator('#panel-diary .food-row-note-mark')).toHaveCount(1);

  await page.reload();
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  await openSnack(page);
  await expect(page.locator('#input-diary-note')).toHaveValue('from the vending machine');

  await page.locator('#input-diary-note').fill('');
  await page.locator('#sk-center').click();
  await expect(page.locator('#panel-diary .food-row-note-mark')).toHaveCount(0);
  var hasNote = await page.evaluate(function () {
    return state.diaryEntries.some(function (e) { return 'note' in e; });
  });
  expect(hasNote).toBe(false);
});

test('Enter in the note saves, like the quantity field', async ({ page }) => {
  await addGuesstimate(page);
  await openSnack(page);
  await page.locator('#input-diary-note').fill('typed note');
  await page.locator('#input-diary-note').press('Enter');
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  await expect(page.locator('#panel-diary .food-row-note-mark')).toHaveCount(1);
});

test('editing a guesstimate keeps its note, timestamp and UPC as-is, never as nutrients', async ({ page }) => {
  await addGuesstimate(page, { upc: '000123', createdAt: 1700000000, note: 'Transcribed from: a snack' });
  await openSnack(page);
  await expect(page.locator('#servings-nutrients')).not.toContainText('Upc');
  await expect(page.locator('#servings-nutrients')).not.toContainText('Created');
  await expect(page.locator('#servings-nutrients')).not.toContainText('Note');

  await page.locator('#input-serving-qty').fill('2');
  await page.locator('#sk-center').click();
  await expect(page.locator('#panel-diary')).toHaveAttribute('active', 'true');
  var entry = await page.evaluate(function () {
    return state.diaryEntries.filter(function (e) { return e.foodName === 'Snack'; })[0];
  });
  expect(entry.calories).toBe(200);
  expect(entry.createdAt).toBe(1700000000);
  expect(entry.upc).toBe('000123');
  expect(entry.note).toBe('Transcribed from: a snack');
});

test('the note field is hidden when picking a recipe ingredient amount', async ({ page }) => {
  await page.evaluate(function () {
    showRecipeIngredientQtyPanel(state.foodsById['0de56cfb-14a5-5bc1-ad1b-c93cceb61a2b']);
  });
  await expect(page.locator('#panel-servings')).toHaveAttribute('active', 'true');
  await expect(page.locator('#wrap-diary-note')).toBeHidden();
});
