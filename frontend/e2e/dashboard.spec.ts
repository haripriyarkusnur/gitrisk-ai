import { expect, test, type Page } from "@playwright/test";

const GITHUB = "http://127.0.0.1:8012/control";

async function signIn(page: Page, password = "browser-test-password") {
  await page.goto("/");
  await page.getByLabel("Email").fill("demo@gitrisk.local");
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
    await expect(page.getByText("(trained on simulated data)")).toBeVisible();
  });

  test("search and filters", async ({ page }) => {
    await page.getByRole("link", { name: "Pull requests", exact: true }).click();
    const rows = page.locator("tbody tr");
    await page.getByLabel("Search").fill("285");
    await expect(rows).toHaveCount(1);
    await page.getByLabel("Search").fill("");
    await page.getByLabel("Risk").selectOption("LOW");
    await expect(rows).toHaveCount(2);
    await page.getByLabel("Search").fill("nothing like this");
    await expect(page.getByText("No pull request matches.")).toBeVisible();
  });

  test("a webhook creates a report and a new commit outdates it", async ({ page, request }) => {
    await page.getByRole("link", { name: "Pull requests", exact: true }).click();
    await request.get(`${GITHUB}/open`);
    await page.reload();
    await page.getByRole("link", { name: "#7 Retry charges" }).click();
    await expect(page.getByText("This pull request changes process_payment.")).toBeVisible();
    await page.getByRole("link", { name: "aaaaaaaaaa" }).click();
    await request.get(`${GITHUB}/push`);
    await page.reload();
    await expect(page.getByText("This result is outdated.")).toBeVisible();
    await page.getByRole("link", { name: "Show the latest" }).click();
    await expect(page.getByText("This pull request changes generate_invoice.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Compared with the previous analysis" })).toBeVisible();
    const check = await (await request.get(`${GITHUB}/pr`)).text();
    expect(check).toContain("commit cccccccccccc");
  });

  test("the dependency explorer follows links", async ({ page }) => {
    await page.getByRole("link", { name: "Dependencies" }).click();
    await page.getByLabel("Repository").selectOption({ label: "demo/shop" });
    await page.getByLabel("Find code").fill("process_payment");
    await page.getByRole("button", { name: "services/payment_service.py::process_payment", exact: true }).click();
    await page.getByRole("button", { name: "function services/order_service.py::complete_order", exact: true }).click();
    await expect(page.getByRole("heading", { name: "services/order_service.py::complete_order" })).toBeVisible();
    await expect(page.getByRole("button", { name: "table table:orders" })).toBeVisible();
  });

  test("incident search ranks the matching incident first", async ({ page }) => {
    await page.getByRole("link", { name: "Incidents" }).click();
    await page.getByLabel("Describe a problem").fill("database connections exhausted");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByText("Similarity").first()).toBeVisible();
    await expect(page.locator("main h2").first()).toContainText("INC-087");
  });

  test("the model page says its data is simulated", async ({ page }) => {
    await page.getByRole("link", { name: "Model" }).click();
    await expect(page.getByText("This model was trained and tested on simulated deployments.")).toBeVisible();
    await expect(page.getByRole("img", { name: /^Calibration/ })).toBeVisible();
  });

  test("an admin adds a person and creates a coverage token", async ({ page }) => {
    await page.getByRole("link", { name: "Organization" }).click();
    await page.getByLabel("Name", { exact: true }).fill("Test Person");
    await page.getByLabel("Email").fill("person@example.test");
    await page.getByLabel("Initial password").fill("a-long-password");
    await page.getByRole("button", { name: "Add person" }).click();
    await expect(page.getByRole("cell", { name: "person@example.test", exact: true })).toBeVisible();
    await page.getByText("Configure").first().click();
    await page.getByRole("button", { name: "Create upload token" }).first().click();
    await expect(page.getByText(/^grc_/)).toBeVisible();
  });

  test("pages fit a phone screen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of ["overview", "pull-requests", "incidents", "model", "organization", "settings"]) {
      await page.goto(`/${path}`);
      await expect(page.locator("main section").first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0);
    }
  });
});
