const { chromium } = require("playwright");
const path = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os"),
  { spawn } = require("node:child_process");
const repo = path.resolve(__dirname, "..");
const db = path.join(
  fs.mkdtempSync(path.join(os.tmpdir(), "smarthealth-demo-")),
  "test.sqlite3",
);
const server = spawn(
  process.env.SMARTHEALTH_PYTHON || "python",
  ["-u", "app.py", "--port", "0", "--db", db],
  { cwd: repo, windowsHide: true },
);
async function test() {
  const base = await new Promise((resolve, reject) => {
    server.stdout.on("data", (d) => {
      const m = d.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (m) resolve(m[0]);
    });
    server.once("error", reject);
    server.once("exit", (c) => reject(new Error("server " + c)));
  });
  const browser = await chromium.launch({
    executablePath: process.env.SMARTHEALTH_BROWSER || undefined,
    headless: true,
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 950 },
    });
    page.setDefaultTimeout(7000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const click = (selector) => page.locator(selector).first().click();
    const waitText = (text) =>
      page.getByText(text, { exact: false }).first().waitFor();
    const login = async (role) => {
      await click('[data-role="' + role + '"]');
      await click("[data-action=login]");
      await page.locator(".rail").waitFor();
    };
    const logout = async () => {
      await click("[data-action=logout]");
      await page.locator(".login").waitFor();
    };
    const file = async () => {
      await click("[data-patient=p01]");
      await page.locator("[data-tab=documents]").waitFor();
    };
    await page.goto(base);
    await page.locator(".roles").waitFor();
    await login("ops");
    await click("[data-channel=off]");
    await waitText("En panne");
    await logout();
    await login("dr-lina");
    await file();
    await click("[data-tab=documents]");
    await waitText("second destinataire");
    await click("[data-tab=measures]");
    await click("[data-action=measure]");
    await page.locator("#measure [name=value]").fill("78");
    await click("#measure button");
    await waitText("78 bpm");
    await click("[data-tab=assistant]");
    await click("#ask button");
    await waitText("Extraits locaux");
    await waitText("[D2]");
    await click("[data-tab=images]");
    await click("[data-action=sampleimage]");
    await waitText("Analyse terminée");
    await click("[data-tab=history]");
    await click("[data-action=newvisit]");
    await page.locator("[name=title]").fill("Recette navigateur");
    await click("#new-visit button");
    await waitText("Recette navigateur");
    await page
      .locator(".item")
      .filter({ hasText: "Recette navigateur" })
      .click();
    await page
      .locator("#validate textarea")
      .fill("Compte rendu de la visite de démonstration.");
    await click("#validate button");
    await page
      .locator("details.source summary")
      .filter({ hasText: "Recette navigateur" })
      .waitFor();
    await logout();
    await login("p01");
    await click("[data-page=patients]");
    await waitText("Recette navigateur");
    await click("[data-tab=documents]");
    await page
      .locator("#document textarea")
      .fill("Document chiffré de recette");
    await click("#document button");
    await waitText("Document chiffré de recette");
    await logout();
    await login("dr-lina");
    await file();
    await click("[data-tab=documents]");
    await waitText("Document chiffré de recette");
    await logout();
    await login("ops");
    await click("[data-channel=on]");
    await waitText("Disponible");
    await page.waitForTimeout(1100);
    await click("[data-action=refresh]");
    await waitText("Notification · Livrée · 1");
    await logout();
    await page.setViewportSize({ width: 390, height: 844 });
    await login("dr-lina");
    if (
      !(await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ))
    )
      throw Error("Mobile overflow");
    if (errors.length) throw Error(errors.join("\n"));
    console.log(
      "Real browser: doctor / patient / operations, outage and replay, note, MCP, IoT, separate image worker, encrypted round trip and mobile passed.",
    );
  } finally {
    await browser.close();
  }
}
test()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => server.kill());
