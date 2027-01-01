import {expect, test} from "@playwright/test";

test.use({trace: "off"});

test("a new visitor goes from the home page to the photo check and back in after signing out", async ({page}, info) => {
  const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
  const name = `journey-${Date.now()}`;
  const password = `test-only-journey-password-${Date.now()}`;
  const fill = async () => {
    await page.getByLabel("Username or email-like identifier").fill(name);
    await page.getByLabel("Password", {exact: true}).fill(password);
  };
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "How a photo check works"})).toBeVisible();
  for (const width of [360, 900, 1440]) {
    await page.setViewportSize({width, height: 900});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}px`).toBe(true);
    await page.screenshot({path: info.outputPath(`home-${width}.png`), fullPage: true});
  }
  await page.setViewportSize({width: 390, height: 844});
  await page.locator(".hero").getByRole("link", {name: "Sign in", exact: true}).click();
  await expect(page).toHaveURL(/\/login\?next=%2Fphoto-check$/);
  // Changing their mind keeps the destination.
  await page.locator("#main").getByRole("link", {name: "Create account"}).click();
  await expect(page).toHaveURL(/\/register\?next=%2Fphoto-check$/);
  await fill();
  await page.getByRole("button", {name: "Create account", exact: true}).click();
  await expect(page).toHaveURL(/\/photo-check$/);
  await expect(page.getByRole("heading", {name: "Choose a photo check"})).toBeVisible();
  // The navigation follows the session without a reload.
  await page.getByRole("button", {name: "Menu", exact: true}).click();
  const nav = page.getByRole("navigation", {name: "Main navigation"});
  await expect(nav.getByRole("link", {name: "Sign in"})).toHaveCount(0);
  await nav.getByRole("link", {name: "Account"}).click();
  await page.getByRole("button", {name: "Sign out"}).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByRole("button", {name: "Menu", exact: true}).click();
  await expect(nav.getByRole("link", {name: "Account"})).toHaveCount(0);
  await page.goto("/photo-check/gemini");
  await page.locator("#main").getByRole("link", {name: "Sign in", exact: true}).click();
  await fill();
  await page.getByRole("button", {name: "Sign in", exact: true}).click();
  await expect(page).toHaveURL(/\/photo-check\/gemini$/);
  expect(errors).toEqual([]);
});

test("an outage offers a retry instead of a sign-in", async ({page}) => {
  let down = true;
  await page.route("**/api/v1/account", route => down
    ? route.fulfill({status: 503, json: {detail: "Service temporarily unavailable"}})
    : route.fulfill({status: 401, json: {detail: "Sign in required"}}));
  await page.goto("/account");
  await expect(page.locator("#main").getByRole("link", {name: "Sign in"})).toHaveCount(0);
  await expect(page.locator("#main").getByRole("alert")).toBeVisible();
  down = false;
  await page.getByRole("button", {name: "Try again"}).click();
  await expect(page.locator("#main").getByRole("link", {name: "Sign in"})).toHaveAttribute("href", "/login?next=%2Faccount");
});

test("an unknown address keeps the site around it", async ({page}) => {
  const response = await page.goto("/no-such-page");
  expect(response!.status()).toBe(404);
  await expect(page.getByRole("heading", {name: "Page not found"})).toBeVisible();
  await expect(page.locator("#main").getByRole("link", {name: "Check your photos"})).toBeVisible();
});

test("files that can't be used are named as left out, and cancelling keeps the selection", async ({page}) => {
  await page.route("**/api/v1/photo-check/status", route => route.fulfill({json: {available: true, reason: "ready", consent_version: "gemini-paid-v2", consent_required: false,
    free_checks_now: 3, free_signup_remaining: 3, next_free_on: null, credit_cost: 1, credit_balance: 0, roast_available: false, max_photos: 5}}));
  await page.goto("/photo-check/gemini");
  const input = page.getByLabel("Choose 1 to 5 photos of yourself (JPEG or PNG)");
  const file = (name: string, mimeType: string) => ({name, mimeType, buffer: Buffer.from("x")});
  await input.setInputFiles([file("a.jpg", "image/jpeg"), file("b.webp", "image/webp")]);
  await expect(page.getByText("Some files were left out. Use JPEG or PNG photos.")).toBeVisible();
  await expect(page.locator("#main li img")).toHaveCount(1);
  await input.setInputFiles([]);
  await expect(page.locator("#main li img")).toHaveCount(1);
});

test("research links appear on the Account page only for accounts with access", async ({page}, info) => {
  await page.route("**/api/v1/account", route => route.fulfill({json: {user: {public_user_id: "usr_1", login_identifier: "someone", role: "user"}, wallet: {balance: 0, transactions: []}, analyses: []}}));
  let authorized = false;
  await page.route("**/api/v1/research/status", route => route.fulfill({json: {enabled: true, authorized, synthetic_available: false, providers: []}}));
  const link = page.locator("#main").getByRole("link", {name: "Research workspace"});
  const checked = page.waitForResponse("**/api/v1/research/status");
  await page.goto("/account");
  await checked;
  await expect(page.getByText("Balance: 0 Credits")).toBeVisible();
  await expect(link).toHaveCount(0);
  authorized = true;
  await page.reload();
  await link.click();
  await expect(page.getByRole("heading", {name: "Start small. Learn as you go."})).toBeVisible();
  await expect(page.locator(".guide-list li")).toHaveCount(9);
  for (const width of [390, 1440]) {
    await page.setViewportSize({width, height: 900});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({path: info.outputPath(`research-${width}.png`), fullPage: true});
  }
  // The desktop menu fits on one line.
  const tops = await page.getByRole("navigation", {name: "Main navigation"}).getByRole("link").evaluateAll(links => links.map(item => item.getBoundingClientRect().height));
  expect(Math.max(...tops)).toBeLessThan(45);
});
