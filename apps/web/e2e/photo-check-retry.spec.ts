import {expect, test} from "@playwright/test";

test.use({trace: "off"});
const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAACgAAAAyCAIAAACh0Q7HAAAANklEQVR4nO3NQQEAQAQAsHOphRBHQDF4bAUWXfk2/JVVLBaLxWKxWCwWi8VisVgsFovF4iPxAFMlAhwazkQSAAAAAElFTkSuQmCC", "base64");

// Gemini-backed routes are mocked. The last Credit is spent by a check whose response is lost.
test("a lost response is recovered with the same request, even with no Credits left", async ({page}) => {
  let balance = 1;
  const sent: {key: string; body: string}[] = [];
  await page.route("**/api/v1/photo-check/status", route => route.fulfill({json: {available: true, reason: "ready", consent_version: "gemini-paid-v2", consent_required: false,
    free_checks_now: 0, free_signup_remaining: 0, next_free_on: "2030-01-07", credit_cost: 1, credit_balance: balance, roast_available: false, max_photos: 5}}));
  await page.route("**/api/v1/photo-check/analyses", route => {
    sent.push({key: route.request().headers()["idempotency-key"], body: route.request().postData()!});
    if (sent.length === 1) {balance = 0; return route.abort("connectionreset");}
    if (sent.length === 2) return route.fulfill({status: 409, json: {detail: "photo_check_in_progress"}});
    const good = {lighting: 8, sharpness: 8, framing: 8, expression: 8, eye_contact: 8, background: 8};
    return route.fulfill({json: {id: "6b0b2f1e-4b5c-4d3e-9f10-2a3b4c5d6e7f", engine: "gemini-photo-check", model: "test", advanced: true, prompt_version: "test",
      created_at: new Date().toISOString(), funding: "credits", credits_charged: 1, free_checks_now: 0, next_free_on: null, photos: [
        {index: 0, rank: 1, usable: true, refusal_reason: null, scores: good, raw_score: 8, display_score: 8, tips: [], quality_passed: true, appearance: null, roast: null}]}});
  });
  await page.goto("/photo-check/gemini");
  const input = page.getByLabel("Choose 1 to 5 photos of yourself (JPEG or PNG)");
  const file = {name: "a.png", mimeType: "image/png", buffer: png};
  await input.setInputFiles([file]);
  await page.getByLabel("This is me and I'm 18+.").check();
  await page.getByRole("button", {name: "Check my photos (1 Credit)"}).click();
  await expect(page.getByText("the same check is never charged twice", {exact: false})).toBeVisible();
  await expect(page.getByText("You have 0.", {exact: false})).toBeVisible();
  await page.getByRole("button", {name: "Get my result"}).click();
  await expect(page.getByText("Your check is still running.", {exact: false})).toBeVisible();
  await page.getByRole("button", {name: "Get my result"}).click();
  await expect(page.getByText("Best photo")).toBeVisible();
  expect(sent).toHaveLength(3);
  expect(sent[0].key).toMatch(/^[0-9a-f-]{36}$/);
  expect(sent[1]).toEqual(sent[0]);
  expect(sent[2]).toEqual(sent[0]);
  // Other photos are a new check, priced as usual.
  await page.getByRole("button", {name: "Check other photos"}).click();
  await input.setInputFiles([file]);
  await expect(page.getByRole("button", {name: "Get my result"})).toHaveCount(0);
  await expect(page.getByRole("button", {name: "Check my photos (1 Credit)"})).toBeDisabled();
});
