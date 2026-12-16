// Opt-in test against Vidoryn serving the production export and a public CC0 source.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || undefined,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(process.env.FLUX_URL || "http://127.0.0.1:8000");
  const input = page.getByLabel("Media URL");
  const submit = page.getByRole("button", { name: "Get formats" });
  await input.fill(
    "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
  );
  await submit.click();
  await page.getByText("Direct media").waitFor();
  await page
    .getByText(/960 × 540/)
    .filter({ visible: true })
    .first()
    .waitFor();
  await page.setViewportSize({ width: 375, height: 812 });
  assert.equal(
    await page.evaluate(() => document.body.scrollWidth <= innerWidth),
    true,
  );
  assert.ok(await page.getByLabel(/Stream directly/).isChecked());
  const videoDownload = page.waitForEvent("download", { timeout: 60000 });
  await page.getByRole("button", { name: "Download MP4" }).click();
  const video = await videoDownload;
  await page.getByText("Sent to browser downloads").waitFor();
  assert.equal(await video.failure(), null);
  assert.match(video.suggestedFilename(), /\.mp4$/);
  await page.getByRole("button", { name: "Back to formats" }).click();
  await page.getByRole("button", { name: "Audio", exact: true }).click();
  const menu = page.getByLabel("Audio format");
  const mp3 = await menu
    .locator("option")
    .filter({ hasText: "MP3" })
    .first()
    .getAttribute("value");
  await menu.selectOption(mp3);
  const download = page.waitForEvent("download", { timeout: 60000 });
  await page.getByRole("button", { name: "Download MP3" }).click();
  const file = await download;
  assert.match(file.suggestedFilename(), /\.mp3$/);
  assert.equal(
    execFileSync("ffprobe", [
      "-v",
      "error",
      "-show_entries",
      "stream=codec_name",
      "-of",
      "csv=p=0",
      await file.path(),
    ])
      .toString()
      .trim(),
    "mp3",
  );
  assert.equal((await page.request.get(file.url())).status(), 404);
  await page.getByRole("button", { name: "Download another" }).click();
  await input.fill("http://127.0.0.1/private");
  await submit.click();
  await page.locator("main [role=alert]").waitFor();
  await input.fill("https://example.org/new");
  assert.equal(await page.locator("main [role=alert]").count(), 0);
  assert.equal(await menu.count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS desktop lookup, mobile layout, default MP4 streaming, MP3 conversion, delivery, expiry and invalid link",
  );
} finally {
  await browser.close();
}
