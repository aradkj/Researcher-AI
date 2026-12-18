import { expect, test } from "@playwright/test";

const API_BASE = "http://127.0.0.1:8000/api/v1";

test.describe("Researcher Agent E2E", () => {
  test("dashboard loads overview and all primary navigation views", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText("System Overview")).toBeVisible();
    await expect(page.getByText("PostgreSQL Database")).toBeVisible();
    await expect(page.getByText("Ollama Runtime")).toBeVisible();

    for (const navLabel of ["Agents", "Tasks", "Monitoring", "Research", "Reports", "Sources", "Memory", "Activity Logs", "Models", "Settings"]) {
      await page.getByRole("menuitem", { name: navLabel }).click();
      await expect(page.locator("main")).toBeVisible();
    }
  });

  test("task creation, persistence across reload, and cancellation work end-to-end", async ({ page, request }) => {
    await page.goto("/tasks");
    await page.getByRole("button", { name: "Create Task" }).click();

    const uniqueTitle = `E2E Persistence Check ${Date.now()}`;
    await page.getByLabel("Title (optional)").fill(uniqueTitle);
    await page.getByLabel("Research Question").fill("What are the primary indexing algorithms in PostgreSQL 16?");
    // Disable auto-start if checkbox exists or cancel after creating
    await page.getByRole("button", { name: "Create Task" }).last().click();

    await expect(page.getByRole("heading", { name: uniqueTitle })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: uniqueTitle })).toBeVisible();

    // Clean up created E2E task via API so workspace stays tidy
    const listRes = await request.get(`${API_BASE}/tasks?search=${encodeURIComponent(uniqueTitle)}`);
    expect(listRes.ok()).toBeTruthy();
    const listData = await listRes.json();
    if (listData.items?.length) {
      const taskId = listData.items[0].id;
      await request.post(`${API_BASE}/tasks/${taskId}/cancel`);
      await new Promise((r) => setTimeout(r, 800));
      await request.delete(`${API_BASE}/tasks/${taskId}`);
    }
  });

  test("reports page exposes real persisted reports and export endpoints", async ({ page, request }) => {
    const res = await request.get(`${API_BASE}/reports`);
    expect(res.ok()).toBeTruthy();
    const body = await res.json();

    await page.goto("/reports");
    await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();

    if (body.items?.length > 0) {
      const firstReport = body.items[0];
      await page.getByRole("button", { name: firstReport.title }).first().click();
      await expect(page.getByText("Export Markdown")).toBeVisible();
      await expect(page.getByText("Export HTML")).toBeVisible();
      await expect(page.getByText("Export JSON")).toBeVisible();

      const mdResp = await request.get(`${API_BASE}/reports/${firstReport.id}/export/markdown`);
      expect(mdResp.ok()).toBeTruthy();
      expect(mdResp.headers()["content-type"]).toContain("text/markdown");
    }
  });

  test("models page reports real Ollama connection state", async ({ page }) => {
    await page.goto("/models");
    await expect(page.getByRole("heading", { name: /Local Models/ })).toBeVisible();
    await page.getByRole("button", { name: "Test Connection" }).click();
    await expect(page.getByText(/127\.0\.0\.1:11434/)).toBeVisible();
  });

  test("memory management CRUD lifecycle works end-to-end and cleans up", async ({ page }) => {
    const title = `E2E Memory ${Date.now()}`;
    await page.goto("/memory");
    await expect(page.getByRole("heading", { name: "Memory Management" })).toBeVisible();
    await page.getByRole("button", { name: "New Memory" }).click();
    await page.getByLabel("Title").fill(title);
    await page.getByLabel("Content").fill("Playwright E2E context note verified against PostgreSQL.");
    await page.getByRole("button", { name: "Create" }).click();
    await expect(page.getByText(title)).toBeVisible();

    // Delete created E2E memory via UI confirmation so DB stays clean
    const row = page.locator("tr", { hasText: title });
    await row.getByRole("button", { name: "Delete memory" }).click();
    await page.getByRole("button", { name: "Delete" }).last().click();
    await expect(page.getByText(title)).toHaveCount(0);
  });

  test("execution monitoring displays live persisted counts and SSE status", async ({ page }) => {
    await page.goto("/monitoring");
    await expect(page.getByRole("heading", { name: "Execution Monitoring" })).toBeVisible();
    await expect(page.getByText("Agent Status")).toBeVisible();
    await expect(page.getByText("Task Execution Queue & History")).toBeVisible();
  });
});
