import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const origin = process.env.DESK_TEST_URL ?? "http://127.0.0.1:8080";
const captures = process.env.DESK_CAPTURES;
if (captures) await mkdir(captures, { recursive: true });

const browser = await chromium.launch({
  ...(process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {}),
});
try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 970 },
    deviceScaleFactor: 1,
    permissions: ["clipboard-read", "clipboard-write"],
  });
  const response = await context.request.post(`${origin}/api/reset`, { data: { confirm: true } });
  assert.ok(response.ok());
  const page = await context.newPage();
  const browserErrors = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  const expectText = async (text) => page.getByText(text, { exact: true }).first().waitFor();
  const select = (id) => page.locator(`[data-ticket="${id}"]`).click();
  const run = () => page.getByRole("button", { name: "Run triage", exact: true }).click();
  const capture = async (name) => {
    if (!captures) return;
    await page.waitForFunction(() => document.querySelector("#toast").textContent === "");
    await page.screenshot({ path: join(captures, name), animations: "disabled" });
  };

  await page.goto(origin);
  await select("SD-1048");
  await run();
  await expectText("Draft reply");
  await page.getByRole("button", { name: /Download a paid invoice/ }).click();
  await page.locator("#KB-201.highlight").waitFor();
  await page.getByRole("button", { name: "Back to ticket" }).click();
  await capture("01-draft.png");
  await page.getByRole("button", { name: "Review draft" }).click();
  const reviewedReply = "Hi Nora, your workspace owner can download the paid invoice in Settings → Billing.";
  await page.getByLabel("Reply for review").fill(reviewedReply);
  await page.getByRole("button", { name: "Save review" }).click();
  await expectText("Reviewed reply");
  await page.reload();
  await expectText(reviewedReply);
  const queue = await (await context.request.get(`${origin}/api/desk`)).json();
  const invoice = queue.tickets.find((ticket) => ticket.id === "SD-1048");
  assert.equal(invoice.result.reviewed_reply, reviewedReply);
  assert.match(invoice.result.draft, /Invoice history/);
  assert.equal(invoice.result.citations[0].id, "KB-201");
  const rerun = await context.request.post(`${origin}/api/tickets/SD-1048/run`, {
    data: { revision: invoice.revision },
  });
  assert.equal(rerun.status(), 409);
  await capture("01b-reviewed.png");

  await select("SD-1047");
  await run();
  await expectText("Clarifying question");
  await capture("02-clarify.png");
  await page.getByLabel("Simulate a customer reply").fill("I need a CSV for Excel.");
  await page.getByRole("button", { name: "Add reply" }).click();
  await expectText("Demo reply");
  await run();
  await page.getByRole("button", { name: /Export table data as CSV/ }).waitFor();

  await select("SD-1046");
  await run();
  await expectText("Operator handoff");
  await page.locator("#copy-result").click();
  await expectText("Copied for operator review.");
  const handoff = await page.evaluate(() => navigator.clipboard.readText());
  assert.match(handoff, /Reason: A billing specialist/);
  assert.match(handoff, /History:\nAisha Green:/);
  await capture("03-handoff.png");
  await select("SD-1048");
  await page.getByText("Decision details", { exact: true }).waitFor();
  await capture("inbox.png");

  await page.getByRole("button", { name: "Evaluation" }).click();
  await expectText("All quality gates passed");
  await capture("04-evaluation.png");
  await page.locator("#eval-engine").selectOption("llm");
  await page.getByText(/26 conversations · Local LLM/).waitFor();
  await page.getByRole("button", { name: "Inbox", exact: true }).click();
  await page.getByLabel("Search tickets").fill("nora");
  assert.equal(await page.locator(".ticket").count(), 1);
  await page.getByLabel("Search tickets").clear();

  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByLabel("Customer name").fill("Demo Reviewer");
  await page.getByLabel("Subject").fill("Can we get a receipt?");
  await page.getByLabel("Message").fill("Where do I download an invoice for the workspace?");
  await page.getByRole("button", { name: "Create ticket" }).click();
  await page.getByRole("heading", { name: "Can we get a receipt?" }).waitFor();
  await page.reload();
  await page.getByRole("heading", { name: "Can we get a receipt?" }).waitFor();
  await run();
  await expectText("Draft reply");
  await page.getByRole("button", { name: "Reset demo" }).click();
  await page.getByRole("button", { name: "Reset queue" }).click();
  await expectText("Demo queue restored.");
  assert.equal(await page.locator(".ticket").count(), 6);
  await run();
  await expectText("Draft reply");

  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  await page.locator(".assistant").scrollIntoViewIfNeeded();
  await capture("mobile.png");
  assert.deepEqual(browserErrors, []);
  console.log("Browser smoke passed: draft, citations, editing and saving reviewed reply, clarification, follow-up, handoff, report, create, persistence, reset, mobile.");
} finally {
  await browser.close();
}
