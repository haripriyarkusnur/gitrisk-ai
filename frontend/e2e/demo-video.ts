/** Records docs/demo.webm: npm run video */
import { expect, test, type Page } from "@playwright/test";

const GITHUB = "http://127.0.0.1:8012/control";
const size = { width: 1280, height: 720 };
test.use({ video: { mode: "on", size }, viewport: size });

async function say(page: Page, text: string, seconds = 5) {
  await page.evaluate((caption) => {
    document.getElementById("caption")?.remove();
    const box = Object.assign(document.createElement("div"), { id: "caption", textContent: caption });
    box.style.cssText = "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);max-width:900px;width:max-content;z-index:99;" +
      "background:#191919;color:#fff;padding:12px 20px;border-radius:8px;font:500 19px/1.4 system-ui;border:1px solid #555";
    document.body.append(box);
  }, text);
  await page.waitForTimeout(seconds * 1000);
}
const show = (page: Page, heading: string) =>
  page.getByRole("heading", { name: heading }).evaluate((e) => e.scrollIntoView({ behavior: "smooth", block: "start" }));

test("demo", async ({ page, request }) => {
  test.setTimeout(150_000);
  await page.goto("/");
  await say(page, "GitRisk AI shows what a pull request could affect before you merge it. All data here is simulated.", 5);
  await page.getByLabel("Email").fill("demo@gitrisk.local");
  await page.getByLabel("Password").fill("browser-test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  await request.get(`${GITHUB}/open`);
  await page.goto(`${GITHUB}/pr`);
  await say(page, "A developer opens a pull request that retries card charges. GitHub sends a signed webhook.", 4);
  await expect(async () => {
    await page.reload();
    await expect(page.getByRole("link", { name: "Full report" })).toBeVisible({ timeout: 500 });
  }).toPass({ timeout: 30_000 });
  await say(page, "The analysis runs in the background, and the result appears as a check on that exact commit.", 6);

  await page.getByRole("link", { name: "Full report" }).click();
  await expect(page.getByRole("heading", { name: "What changed" })).toBeVisible();
  await say(page, "The full report gives the risk, the reasons and the evidence behind each finding.", 5);
  await page.getByText("Evidence (").first().click();
  await say(page, "Each finding links to facts taken from the code. Fixed rules set the score.", 5);
  await show(page, "What changed");
  await say(page, "It names the changed function, the new arguments, and everything that depends on it.", 6);
  await show(page, "Recommended tests");
  await say(page, "It suggests which tests to run and where coverage looks thin. It also lists what it could not verify.", 6);

  await page.getByRole("link", { name: "process_payment", exact: true }).first().click();
  await expect(page.getByRole("group", { name: "Dependency graph" })).toBeVisible();
  await say(page, "The dependency explorer shows what the function uses, and what uses it.", 5);

  await page.getByRole("link", { name: "Pull requests", exact: true }).click();
  await page.getByRole("link", { name: "#7 Retry charges" }).click();
  await page.getByRole("link", { name: "aaaaaaaaaa" }).click();
  await request.get(`${GITHUB}/push`);
  await page.reload();
  await expect(page.getByText("This result is outdated.")).toBeVisible();
  await say(page, "When a new commit is pushed, the old result is marked outdated and a new analysis starts.", 5);
  await page.getByRole("link", { name: "Show the latest" }).click();
  await expect(page.getByRole("heading", { name: "Compared with the previous analysis" })).toBeVisible();
  await show(page, "Compared with the previous analysis");
  await say(page, "The new report shows what changed since the last one.", 5);

  await page.getByRole("link", { name: "Overview" }).click();
  await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).click();
  await show(page, "Similar past incidents");
  await say(page, "Where a team has recorded incidents, similar ones appear with their cause and fix.", 5);

  await page.getByRole("link", { name: "Model" }).click();
  await expect(page.getByRole("heading", { name: "Calibration" })).toBeVisible();
  await say(page, "The machine learning model has only seen simulated deployments, so it does not set the score yet.", 6);
  await say(page, "GitRisk AI advises. People decide what to release.", 4);
  const video = page.video()!;
  await page.close();
  await video.saveAs("../docs/demo.webm");
});
