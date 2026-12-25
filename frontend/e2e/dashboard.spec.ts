import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const GITHUB = "http://127.0.0.1:8012/control";

async function signIn(page: Page, password = "browser-test-password", email = "demo@gitrisk.local") {
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("sign in and out", async ({ page }) => {
  await signIn(page, "wrong");
  await expect(page.getByRole("alert")).toHaveText("The email or password is incorrect");
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("create a company, add a member and analyze a pull request, all in the browser", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Create a company" }).click();
  await page.getByLabel("Company name").fill("Browser Co");
  await page.getByLabel("Your name").fill("Ada");
  await page.getByLabel("Email").fill("ada@browser.test");
  await page.getByLabel("Password").fill("browser-test-password");
  await page.getByRole("button", { name: "Create company" }).click();
  await expect(page.getByRole("heading", { name: "Analyze your first project" })).toBeVisible();
  await expect(page.getByText("Browser Co")).toBeVisible();
  await page.getByLabel("GitHub link").fill("https://github.com/acme");
  await page.getByRole("button", { name: "Analyze", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Paste the address of a GitHub project");
  await page.getByLabel("GitHub link").fill("https://github.com/acme/shop/pull/7");
  await page.getByRole("button", { name: "Analyze", exact: true }).click();
  await expect(page.getByRole("heading", { name: "#7 Retry charges" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /process_payment/ }).or(page.getByText(/This change edits/)).first()).toBeVisible();
  await page.getByRole("link", { name: "Analyze" }).click();
  await page.getByLabel("GitHub link").fill("https://github.com/acme/shop");
  await page.getByRole("button", { name: "Analyze", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Latest commit: Update shop" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What changed" })).toBeVisible();
  await page.getByRole("link", { name: "Organization" }).click();
  await expect(page.getByText("Added by link")).toBeVisible();
  await page.getByLabel("Name", { exact: true }).fill("Bo");
  await page.getByLabel("Email").fill("bo@browser.test");
  await page.getByLabel("Initial password").fill("another-long-password");
  await page.getByRole("button", { name: "Add member" }).click();
  await page.getByRole("button", { name: "Edit Bo" }).click();
  const edit = page.getByRole("form", { name: "Edit Bo" });
  await edit.getByLabel("Name", { exact: true }).fill("Bob");
  await edit.getByLabel("Role").selectOption("qa");
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("button", { name: "Delete Bob" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete Ada" })).toHaveCount(0); // not yourself
  if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "/members.png", fullPage: true });
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, "another-long-password", "bo@browser.test");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, undefined, "ada@browser.test");
  await page.getByRole("link", { name: "Organization" }).click();
  await page.getByRole("button", { name: "Delete Bob" }).click();
  await page.getByRole("button", { name: "Yes, delete" }).click();
  await expect(page.getByText("bo@browser.test", { exact: true })).toHaveCount(0);
});

test("a private link explains what to do", async ({ page }) => {
  const paste = async () => {
    await page.getByRole("link", { name: "Analyze" }).click();
    await expect(page.getByRole("heading", { name: "Analyze", exact: true })).toBeVisible();
    await page.getByLabel("GitHub link").fill("https://github.com/acme/secret");
    await page.getByRole("button", { name: "Analyze", exact: true }).click();
    await expect(page.getByRole("heading", { name: "We cannot open this project yet" })).toBeVisible();
  };
  await signIn(page, undefined, "new@gitrisk.local");
  await paste(); // not connected
  const guide = page.getByRole("region", { name: "How to open a private project" });
  await expect(guide.getByRole("link", { name: "Connect GitHub" })).toHaveAttribute("href", "/api/github/install");
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page);
  await paste(); // connected, but this project is not allowed
  await expect(guide.getByRole("link", { name: "your installed apps on GitHub" })).toBeVisible();
  await page.route("**/api/settings", async (route) => {
    await route.fulfill({ json: { ...(await (await route.fetch()).json()), github_configured: false, installations: [], github_app: { slug: null, source: null, can_manage: true, webhook_url: "" } } });
  });
  await page.reload();
  await paste(); // the server itself is not set up
  await page.route("**/api/github/app/manifest", (route) => route.fulfill({ json: { action: "https://github.com/settings/apps/new?state=s", manifest: "{}" } }));
  await page.route("https://github.com/**", (route) => route.fulfill({ contentType: "text/html", body: `GitHub got ${route.request().postData()}` }));
  await page.route("**/api/github/app", (route) => route.fulfill({ status: 422, json: { detail: `Checked ${route.request().postData()}` } }));
  await guide.getByText("I already have a GitHub App").click();
  await guide.getByLabel("App ID").fill("123");
  await guide.getByLabel("Client secret").fill("a-client-secret");
  await guide.getByLabel("Private key").setInputFiles({ name: "k.pem", mimeType: "text/plain", buffer: Buffer.from("THE KEY") });
  await guide.getByRole("button", { name: "Check and save" }).click();
  await expect(guide.getByRole("alert")).toContainText('"app_id":"123","client_secret":"a-client-secret","private_key":"THE KEY"');
  await expect(guide.getByText("http://localhost:5174/api/github/callback")).toBeVisible();
  if (process.env.SHOT) {
    await page.waitForTimeout(800);
    await page.screenshot({ path: process.env.SHOT + "/guide.png", fullPage: true });
  }
  await page.setViewportSize({ width: 360, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "/guide-phone.png", fullPage: true });
  await guide.getByRole("button", { name: "Set up with GitHub" }).click();
  await expect(page.getByText("GitHub got manifest=%7B%7D")).toBeVisible();
});

test("a new organization is told what to do first", async ({ page }) => {
  await signIn(page, undefined, "new@gitrisk.local");
  await expect(page.getByRole("heading", { name: "Analyze your first project" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Connect GitHub" })).toHaveAttribute("href", "/api/github/install");
  for (const name of ["Analyze", "Dependencies"]) {
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { name: "Analyze your first project" })).toBeVisible();
  }
});

test.describe("signed in", () => {
  const errors: string[] = [];

  test.beforeEach(async ({ page }) => {
    await signIn(page);
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    errors.length = 0;
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  });
  test.afterEach(() => expect(errors).toEqual([]));

  test("a report shows callers, incident, tests and limits", async ({ page }) => {
    await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).click();
    await expect(page.getByText("payment_gateway.charge(): argument retry=True added")).toBeVisible();
    await expect(page.getByText("process_payment ← complete_order ← complete", { exact: true })).toBeVisible();
    await expect(page.getByText("INC-102: Customers charged twice after payment retry was enabled", { exact: true })).toBeVisible();
    await expect(page.getByText("Run test_complete_order_charges_customer")).toBeVisible();
    await expect(page.getByText("It is not a probability of failure.")).toBeVisible();
    await expect(page.getByText(/simulated data/)).toHaveCount(0);
  });

  test("search and filters", async ({ page }) => {
    await page.getByRole("link", { name: "Analyze", exact: true }).click();
    const rows = page.locator("tbody tr");
    await page.getByLabel("Search").fill("285");
    await expect(rows).toHaveCount(1);
    await page.getByLabel("Search").fill("");
    await page.getByLabel("Risk").selectOption("LOW");
    await expect(rows).toHaveCount(2);
    await page.getByLabel("Search").fill("nothing like this");
    await expect(page.getByText("No report matches.")).toBeVisible();
  });

  test("a webhook creates a report and a new commit outdates it", async ({ page, request }) => {
    await page.getByRole("link", { name: "Analyze", exact: true }).click();
    await request.get(`${GITHUB}/open`);
    await page.reload();
    await page.getByRole("link", { name: "#7 Retry charges" }).click();
    await expect(page.getByText("This change edits process_payment.")).toBeVisible();
    await page.getByRole("link", { name: "aaaaaaaaaa" }).click();
    await request.get(`${GITHUB}/push`);
    await page.reload();
    await expect(page.getByText("This result is outdated.")).toBeVisible();
    await page.getByRole("link", { name: "Show the latest" }).click();
    await expect(page.getByText("This change edits generate_invoice.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Compared with the previous analysis" })).toBeVisible();
    const check = await (await request.get(`${GITHUB}/pr`)).text();
    expect(check).toContain("commit cccccccccccc");
  });

  test("the dependency explorer follows links", async ({ page }) => {
    await page.getByRole("link", { name: "Dependencies" }).click();
    await page.getByLabel("Repository").selectOption({ label: "demo/shop" });
    await page.getByLabel("Find code").fill("process_payment");
    await page.getByRole("button", { name: "services/payment_service.py::process_payment", exact: true }).click();
    const order = page.getByRole("button", { name: "function services/order_service.py::complete_order", exact: true });
    await order.click(); // flies there and keeps the graph
    await expect(page.getByRole("heading", { name: "services/payment_service.py::process_payment" })).toBeVisible();
    const option = page.getByRole("group", { name: "When I select code" });
    await option.getByRole("button", { name: "Show its graph" }).click(); // opens the graph of the code being visited
    await expect(page.getByRole("heading", { name: "services/order_service.py::complete_order" })).toBeVisible();
    await expect(page.getByRole("button", { name: "table table:orders" })).toBeVisible();
    await option.getByRole("button", { name: "Fly to it" }).click(); // flies to the middle at once
    await expect(page.getByRole("button", { name: "Back to whole graph" })).toBeVisible();
    await option.getByRole("button", { name: "Show its graph" }).click();
    await expect(page.getByRole("button", { name: "Back to whole graph" })).toBeHidden();
    await page.getByRole("button", { name: "function services/payment_service.py::process_payment", exact: true }).click();
    await expect(page.getByRole("heading", { name: "services/payment_service.py::process_payment" })).toBeVisible();
  });

  test("incident search ranks the matching incident first", async ({ page }) => {
    await page.getByRole("link", { name: "Incidents" }).click();
    await page.getByLabel("Describe a problem").fill("database connections exhausted");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByText("Similarity").first()).toBeVisible();
    await expect(page.locator("main h2").first()).toContainText("INC-087");
  });

  test("the model page shows no simulated results", async ({ page }) => {
    await page.getByRole("link", { name: "Model", exact: true }).click();
    await expect(page.getByRole("heading", { name: "No trained model yet" })).toBeVisible();
    await expect(page.getByText("Removed code still has callers")).toBeVisible();
    await expect(page.locator("main")).not.toContainText(/simulated|PR-AUC/i);
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "/model.png", fullPage: true });
    await page.goto("/overview");
    await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).click();
    await expect(page.getByText("From fixed rules. This is not a probability.")).toBeVisible();
    await expect(page.getByText(/Model estimate/)).toHaveCount(0);
  });

  test("the model page shows a model trained on real outcomes", async ({ page }) => {
    const folder = "../ml/models", version = readFileSync(`${folder}/CURRENT`, "utf8").trim();
    const model = { ...JSON.parse(readFileSync(`${folder}/${version}/metadata.json`, "utf8")), is_synthetic: false, data_source: "observed" };
    await page.route("**/api/models", async (route) => {
      const body = await (await route.fetch()).json();
      await route.fulfill({ json: { ...body, active_version: version, versions: [model] } });
    });
    await page.getByRole("link", { name: "Model", exact: true }).click();
    await expect(page.getByRole("img", { name: /^Calibration/ })).toBeVisible();
  });

  test("an admin adds a person and creates a coverage token", async ({ page }) => {
    await page.getByRole("link", { name: "Organization" }).click();
    await page.getByLabel("Name", { exact: true }).fill("Test Person");
    await page.getByLabel("Email").fill("person@example.test");
    await page.getByLabel("Initial password").fill("a-long-password");
    await page.getByRole("button", { name: "Add member" }).click();
    await expect(page.getByText("person@example.test", { exact: true })).toBeVisible();
    await page.getByText("Configure").first().click();
    await page.getByRole("button", { name: "Create upload token" }).first().click();
    await expect(page.getByText(/^grc_/)).toBeVisible();
  });

  test("the impact plays step by step", async ({ page }) => {
    await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).click();
    await page.getByRole("button", { name: "Play impact" }).click();
    await expect(page.getByText("The change: process_payment")).toBeVisible();
    await expect(page.getByText(/^Step 2: /)).toBeVisible();
    await expect(page.getByText("The change reaches 6 pieces of code.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Play again" })).toBeEnabled();
  });

  test("a running analysis shows the step the server reports", async ({ page }) => {
    await page.route(/\/api\/pull-requests\/\d+$/, async (route) => {
      const body = await (await route.fetch()).json();
      Object.assign(body.analysis, { status: "running", stage: "scoring" });
      Object.assign(body.history[0], { status: "running", stage: "scoring" });
      await route.fulfill({ json: body });
    });
    await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).click();
    await expect(page.getByRole("status")).toHaveText("Scoring the risk");
    await expect(page.locator("[aria-current=step]")).toContainText("Scoring the risk");
  });

  test("Ctrl+K jumps to a pull request or a page", async ({ page }) => {
    await page.keyboard.press("Control+k");
    await page.getByRole("combobox", { name: "Page or report" }).fill("285");
    await expect(page.getByRole("option")).toHaveCount(1);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "#285 Raise database retry limit" })).toBeVisible();
    await page.keyboard.press("Control+k");
    await page.getByRole("combobox", { name: "Page or report" }).fill("incid");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "Incident history" })).toBeVisible();
  });

  test("the dependency explorer has a flat view", async ({ page }) => {
    await page.getByRole("link", { name: "Dependencies" }).click();
    await page.getByLabel("Repository").selectOption({ label: "demo/shop" });
    await page.getByLabel("Find code").fill("process_payment");
    await page.getByRole("button", { name: "services/payment_service.py::process_payment", exact: true }).click();
    const graph = page.getByRole("group", { name: "Dependency graph" });
    await expect(graph.locator("canvas")).toBeVisible();
    await page.getByRole("button", { name: "Flat" }).click();
    await expect(graph.locator("canvas")).toHaveCount(0);
    await expect(graph.getByRole("button", { name: "function services/order_service.py::complete_order", exact: true })).toBeVisible();
  });

  for (const width of [360, 768, 1024]) {
    test(`pages fit a screen ${width} pixels wide`, async ({ page }) => {
      const report = await page.getByRole("link", { name: "#284 Retry card charges on timeout" }).getAttribute("href");
      await page.setViewportSize({ width, height: 844 });
      for (const path of ["/overview", "/pull-requests", report!, "/dependencies", "/incidents", "/model", "/organization", "/settings"]) {
        await page.goto(path);
        await expect(page.locator("main section").first()).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0);
      }
      if (width < 1024) await page.getByRole("button", { name: "Menu" }).click();
      await page.getByRole("link", { name: "Incidents" }).click();
      await expect(page.getByRole("heading", { name: "Incident history" })).toBeVisible();
    });
  }
});
