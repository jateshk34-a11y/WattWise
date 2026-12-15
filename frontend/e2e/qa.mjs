import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { access, mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'node:net';
import { chromium } from 'playwright-core';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const root = resolve(frontend, '..');
const screenshots = join(root, 'backend', 'archive', 'qa_reports', '20261210');
await mkdir(screenshots, { recursive: true });
const pythonCandidates = [process.env.WATTWISE_PYTHON, join(root, 'backend', '.venv', 'Scripts', 'python.exe'), join(root, '.venv', 'Scripts', 'python.exe')].filter(Boolean);
let python;
for (const candidate of pythonCandidates) {
  try { await access(candidate); python = candidate; break; } catch { /* Check the next configured environment. */ }
}
assert.ok(python, 'Create backend/.venv or set WATTWISE_PYTHON before running browser QA.');
const apiPort = await freePort();
// FastAPI's local CORS allowlist permits the standard Vite dev origin.
const webPort = 5173;
const temp = await mkdtemp(join(tmpdir(), 'wattwise-e2e-'));
const database = join(temp, 'isolated-history.sqlite3');
const children = [];
let browser;

function start(command, args, options) {
  const child = spawn(command, args, { stdio: ['ignore', 'pipe', 'pipe'], ...options });
  let output = '';
  child.stdout.on('data', (chunk) => { output += chunk.toString(); });
  child.stderr.on('data', (chunk) => { output += chunk.toString(); });
  child.qaOutput = () => output;
  children.push(child);
  return child;
}

async function freePort() {
  const server = createServer();
  await new Promise((resolve, reject) => server.listen(0, '127.0.0.1', resolve).once('error', reject));
  const { port } = server.address();
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function waitFor(url, child, label) {
  for (let i = 0; i < 100; i++) {
    if (child.exitCode !== null) throw new Error(`${label} exited early:\n${child.qaOutput()}`);
    try {
      if ((await fetch(url)).ok) return;
    } catch { /* The process is still starting. */ }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`${label} did not start:\n${child.qaOutput()}`);
}

function embeddedTextPdf(lines) {
  const commands = ['BT /F1 14 Tf 50 750 Td'];
  for (const [index, line] of lines.entries()) {
    const escaped = line.replaceAll('\\', '\\\\').replaceAll('(', '\\(').replaceAll(')', '\\)');
    if (index) commands.push('0 -22 Td');
    commands.push(`(${escaped}) Tj`);
  }
  commands.push('ET');
  const stream = commands.join('\n');
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`,
  ];
  let pdf = '%PDF-1.4\n';
  const offsets = [0];
  for (const [index, body] of objects.entries()) {
    offsets.push(Buffer.byteLength(pdf));
    pdf += `${index + 1} 0 obj\n${body}\nendobj\n`;
  }
  const xrefOffset = Buffer.byteLength(pdf);
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets.slice(1)) pdf += `${String(offset).padStart(10, '0')} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  return Buffer.from(pdf, 'ascii');
}

try {
  const api = start(python, ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', String(apiPort), '--log-level', 'warning'], {
    cwd: root,
    env: {
      ...process.env,
      WATTWISE_DATABASE_PATH: database,
      WATTWISE_ASSISTANT_MEMORY_PATH: join(temp, 'assistant-memory.sqlite3'),
      PYTHON_DOTENV_DISABLED: '1',
    },
  });
  const vite = start(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', String(webPort), '--strictPort'], {
    cwd: frontend,
    env: { ...process.env, VITE_API_BASE_URL: `http://127.0.0.1:${apiPort}/api` },
  });
  await Promise.all([waitFor(`http://127.0.0.1:${apiPort}/api/health`, api, 'FastAPI'), waitFor(`http://127.0.0.1:${webPort}`, vite, 'Vite')]);

  const browserCandidates = [
    process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,
    join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1248', 'chrome-win64', 'chrome.exe'),
    join(process.env.PROGRAMFILES || 'C:\\Program Files', 'Google', 'Chrome', 'Application', 'chrome.exe'),
  ].filter(Boolean);
  let executablePath;
  for (const candidate of browserCandidates) {
    try { await access(candidate); executablePath = candidate; break; } catch { /* Try the next installed browser. */ }
  }
  assert.ok(executablePath, 'Install Chrome or Playwright Chromium, or set PLAYWRIGHT_CHROMIUM_EXECUTABLE.');
  browser = await chromium.launch({ headless: true, executablePath, args: ['--no-sandbox'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  const failedRequests = [];
  const apiResponses = [];
  const assistantPayloads = [];
  let assistantCalls = 0;
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('requestfailed', (request) => {
    // Chromium reports a completed attachment navigation as aborted after handing it to the download manager.
    if (!request.url().includes('/api/reports/')) failedRequests.push(`${request.url()} ${request.failure()?.errorText}`);
  });
  page.on('response', (response) => { if (response.url().includes('/api/')) apiResponses.push(`${response.status()} ${response.url()}`); });
  let releaseDashboard;
  const dashboardGate = new Promise((resolve) => { releaseDashboard = resolve; });
  await page.route(`http://127.0.0.1:${apiPort}/api/dashboard`, async (route) => {
    await dashboardGate;
    await route.continue();
  });
  await page.route(`http://127.0.0.1:${apiPort}/api/bills/read`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    await route.continue();
  });
  await page.route(`http://127.0.0.1:${apiPort}/api/assistant/chat`, async (route) => {
    assistantCalls++;
    const payload = route.request().postDataJSON();
    assistantPayloads.push(payload);
    const selected_agent = /save|predict|trend|future|estimate/i.test(payload.question) ? 'energy_insights' : 'bill_analysis';
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      answer: 'Mocked QA response', selected_agent,
      executed_tools: ['qa_mocked_tool'], workflow_status: 'completed',
      thread_id: payload.thread_id,
    }) });
  });

  await page.goto(`http://127.0.0.1:${webPort}`);
  try {
    await page.getByRole('heading', { name: 'Dashboard' }).waitFor({ timeout: 10000 });
  } catch (error) {
    console.error('Browser startup diagnostics:', { title: await page.title(), body: await page.locator('body').innerText(), errors, failedRequests });
    throw error;
  }
  await page.getByRole('link', { name: /Connections/i }).click();
  await page.getByLabel('Connection name').fill('QA Home');
  await page.getByLabel('Consumer Number').fill('QA-1000');
  await page.getByRole('button', { name: 'Add connection', exact: true }).click();
  await page.getByText('Connection created.').waitFor();
  await page.screenshot({ path: join(screenshots, 'connections-created-desktop.png'), fullPage: true });
  const qaHomeCard = page.locator('.connection-card').filter({ hasText: 'QA Home' });
  await qaHomeCard.getByRole('button', { name: 'View details' }).click();
  await page.getByRole('heading', { name: 'QA Home details' }).waitFor();
  await page.getByRole('button', { name: 'Close' }).click();
  await qaHomeCard.getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Connection name').fill('QA Home Updated');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await page.getByText('Connection updated.').waitFor();
  await page.locator('.connection-card').filter({ hasText: 'QA Home Updated' }).waitFor();
  await page.getByLabel('Connection name').fill('QA Delete Only');
  await page.getByLabel('Consumer Number (optional)').fill('QA-DELETE-2000');
  await page.getByRole('button', { name: 'Add connection', exact: true }).click();
  const deleteOnlyCard = page.locator('.connection-card').filter({ hasText: 'QA Delete Only' });
  page.once('dialog', (dialog) => dialog.accept());
  await deleteOnlyCard.getByRole('button', { name: 'Delete' }).click();
  await page.getByText('Connection deleted. Its bills remain available as unassigned bills.').waitFor();
  await deleteOnlyCard.waitFor({ state: 'detached' });
  await page.getByRole('link', { name: /Dashboard/i }).click();
  try {
    await page.getByRole('status').waitFor({ timeout: 5000 });
  } finally {
    releaseDashboard();
  }
  await page.locator('.empty').first().waitFor();
  assert.match(await page.locator('.empty').first().innerText(), /No saved bill data yet/i);
  await page.screenshot({ path: join(screenshots, 'dashboard-empty-desktop.png'), fullPage: true });
  assert.equal(await page.locator('body').evaluate((el) => el.scrollWidth <= innerWidth), true, 'desktop dashboard has no horizontal overflow');
  await page.getByRole('link', { name: /Bill management/i }).click();
  await page.getByRole('heading', { name: 'Bill Management' }).waitFor();
  const billSections = ['Read a bill', 'Bill calculator', 'Saved bill history', 'Compare bills'];
  for (const title of billSections) await page.getByRole('heading', { name: title, exact: true }).waitFor();
  assert.equal(await page.locator('.tabs').count(), 0, 'bill features are shown together without subtabs');
  assert.match(page.url(), /\/bills$/);

  await page.locator('input[type="file"]').setInputFiles({ name: 'not-a-bill.txt', mimeType: 'text/plain', buffer: Buffer.from('no bill') });
  await page.getByRole('button', { name: 'Extract values' }).click();
  await page.locator('.notice').waitFor();
  if (!/unsupported|file type/i.test(await page.locator('.notice').innerText())) console.log('Invalid upload failure:', await page.locator('.notice').innerText(), failedRequests);
  assert.match(await page.locator('.notice').innerText(), /unsupported|file type/i);
  await page.screenshot({ path: join(screenshots, 'bill-upload-validation.png'), fullPage: true });
  await page.locator('input[type="file"]').setInputFiles({
    name: 'confirmed-synthetic.pdf', mimeType: 'application/pdf',
    buffer: embeddedTextPdf(['Billing Month: 2026-04', 'Consumer Number: QA-1000', 'Units Consumed: 250 kWh', 'Total Payable: 500.00']),
  });
  await page.getByRole('button', { name: 'Extract values' }).click();
  await page.getByRole('button', { name: 'Reading bill...' }).waitFor();
  assert.equal(await page.getByLabel('Billing month').inputValue(), '2026-04');
  assert.equal(await page.getByRole('textbox', { name: 'Usage (kWh)' }).inputValue(), '250');
  await page.getByRole('checkbox', { name: /confirm the Consumer Number/i }).check();
  await page.getByRole('button', { name: 'Use suggested connection' }).click();
  const ocrSaveResponsePromise = page.waitForResponse((response) => response.url().endsWith('/api/bills') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Confirm values and save to connection' }).click();
  const ocrSaveResponse = await ocrSaveResponsePromise;
  assert.equal(ocrSaveResponse.status(), 200, await ocrSaveResponse.text());
  await page.waitForFunction(() => /saved|could not save|confirm period/i.test(document.querySelector('.notice')?.textContent || ''), null, { timeout: 10000 }).catch(async (error) => {
    console.log('OCR save diagnostics:', { body: await page.locator('body').innerText(), apiResponses, failedRequests });
    throw error;
  });
  const ocrSaveMessage = await page.locator('.notice').innerText();
  if (!/Confirmed bill saved to the selected connection\./.test(ocrSaveMessage)) console.log('OCR save response:', ocrSaveMessage);
  assert.match(ocrSaveMessage, /Confirmed bill saved to the selected connection\./);
  await page.screenshot({ path: join(screenshots, 'bill-management-confirmed-desktop.png'), fullPage: true });

  let numberInputs = page.locator('.field-grid input[type="number"]');
  await page.getByRole('button', { name: 'Calculate estimate' }).click();
  assert.equal(await numberInputs.nth(0).evaluate((input) => input.validity.valueMissing), true, 'empty calculator values are blocked by form validation');
  for (let i = 0; i < 5; i++) await numberInputs.nth(i).fill(i === 0 ? '-1' : '0');
  const invalidCalculation = page.waitForResponse((response) => response.url().endsWith('/api/bills/calculate'));
  await page.getByRole('button', { name: 'Calculate estimate' }).click();
  assert.equal((await invalidCalculation).status(), 422);
  await page.getByText(/greater than or equal to 0/i).waitFor();
  await page.screenshot({ path: join(screenshots, 'calculator-validation.png'), fullPage: true });
  for (let i = 0; i < 5; i++) await numberInputs.nth(i).fill('0');
  numberInputs = page.locator('.field-grid input[type="number"]');
  for (let i = 0; i < 5; i++) assert.equal(await numberInputs.nth(i).inputValue(), '0', 'calculator values persist across subtabs');
  await page.getByRole('button', { name: 'Calculate estimate' }).click();
  await page.getByText('Rs 0.00').first().waitFor();

  async function calculateAndSave(period, units) {
      const inputs = page.locator('.field-grid input[type="number"]');
    for (const [index, value] of [String(units), '2', '3', '1', '0'].entries()) await inputs.nth(index).fill(value);
    await page.getByRole('button', { name: 'Calculate estimate' }).click();
    await page.getByText(`Rs ${(units * 2 + 4).toFixed(2)}`).first().waitFor();
    page.once('dialog', (dialog) => dialog.accept(period));
    const saveResponsePromise = page.waitForResponse((response) => response.url().endsWith('/api/bills') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Save confirmed bill' }).click();
    assert.equal((await saveResponsePromise).status(), 200);
    await page.getByText('Calculated bill saved.').waitFor();
  }

  await calculateAndSave('2026-01', 100.5);
  await calculateAndSave('2026-02', 150);
  await calculateAndSave('2026-03', 200);
  await page.getByText('2026-03').first().waitFor();
  await page.locator('.compare-select label').nth(0).locator('input').check();
  await page.locator('.compare-select label').nth(2).locator('input').check();
  await page.getByRole('button', { name: 'Compare selected' }).click();
  await page.getByText('99.50 kWh').waitFor();

  await page.getByRole('link', { name: /Insights/i }).click();
  await page.getByRole('button', { name: 'Consumption prediction' }).click();
  await page.getByText('200.00').waitFor();
  await page.screenshot({ path: join(screenshots, 'insights-prediction-desktop.png'), fullPage: true });
  await page.getByRole('button', { name: 'Recommendations' }).click();
  await page.getByRole('heading', { name: 'Recommendations' }).waitFor();
  await page.getByRole('button', { name: 'Analytics' }).click();
  await page.getByRole('heading', { name: 'Monthly usage' }).waitFor();
  await page.getByRole('button', { name: 'Future bill estimate' }).click();
  await page.getByLabel('Rate per kWh').fill('2');
  await page.getByLabel(/fixed charges \(optional\)/i).fill('4');
  await page.getByRole('button', { name: 'Estimate future bill' }).click();
  await page.getByText('Rs 404.00').waitFor();

  await page.getByRole('link', { name: /PDF reports/i }).click();
  await page.screenshot({ path: join(screenshots, 'pdf-reports-desktop.png'), fullPage: true });
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: /Download PDF/i }).first().click();
  const download = await downloadPromise;
  const pdfPath = join(temp, download.suggestedFilename());
  await download.saveAs(pdfPath);
  assert.equal((await readFile(pdfPath)).subarray(0, 4).toString(), '%PDF');

  await page.getByRole('link', { name: /Bill management/i }).click();
  const billSearch = page.getByPlaceholder('Search period or provider');
  await billSearch.fill('2026-02');
  await page.locator('tr').filter({ hasText: '2026-02' }).waitFor();
  assert.equal(await page.locator('tr').filter({ hasText: '2026-01' }).count(), 0, 'bill history search filters saved periods');
  await billSearch.fill('');
  const januaryRow = page.locator('tr').filter({ hasText: '2026-01' });
  page.once('dialog', (dialog) => dialog.dismiss());
  await januaryRow.getByRole('button', { name: 'Delete' }).click();
  await januaryRow.waitFor({ state: 'visible' });
  page.once('dialog', (dialog) => dialog.accept());
  const deleteResponse = page.waitForResponse((response) => /\/api\/bills\/\d+\?confirm=true&connection_id=\d+$/.test(response.url()) && response.request().method() === 'DELETE');
  await januaryRow.getByRole('button', { name: 'Delete' }).click();
  assert.equal((await deleteResponse).status(), 200);
  await januaryRow.waitFor({ state: 'detached' });

  const callsBeforeOpen = assistantCalls;
  await page.getByRole('button', { name: /Open WattWise assistant/i }).click();
  assert.equal(assistantCalls, callsBeforeOpen, 'opening the assistant does not issue a chat request');
  await page.getByRole('checkbox', { name: 'Include latest saved bill details' }).check();
  await page.getByPlaceholder('Write a message...').fill('What does my latest bill show?');
  await page.getByRole('button', { name: 'Send' }).click();
  await page.getByText('Mocked QA response').waitFor();
  await page.getByLabel('Assistant routing').last().waitFor();
  assert.match(await page.getByLabel('Assistant routing').last().innerText(), /Bill Analysis Agent/);
  assert.match(await page.getByLabel('Assistant routing').last().innerText(), /qa_mocked_tool/);
  assert.match(assistantPayloads.at(-1).thread_id, /^[0-9a-f-]{36}$/i);
  assert.equal(assistantPayloads.at(-1).confirmed_bill_consent, true);
  assert.equal(assistantPayloads.at(-1).historical_context_consent, false);
  assert.equal(assistantPayloads.at(-1).confirmed_bill.units_consumed_kwh.value, 250);
  assert.equal(JSON.stringify(assistantPayloads.at(-1)).includes('extracted_text'), false);
  await page.getByRole('checkbox', { name: 'Include latest saved bill details' }).uncheck();
  await page.getByRole('checkbox', { name: 'Include a sanitized summary of saved history' }).check();
  await page.getByPlaceholder('Write a message...').fill('Summarize my use');
  await page.getByRole('button', { name: 'Send' }).click();
  await page.getByText('Mocked QA response').last().waitFor();
  assert.equal(assistantPayloads.at(-1).confirmed_bill_consent, false);
  assert.equal(assistantPayloads.at(-1).historical_context_consent, true);
  assert.deepEqual(assistantPayloads.at(-1).conversation_history.slice(-2).map((message) => message.role), ['user', 'assistant']);
  const clearThreadResponse = page.waitForResponse((response) => response.url().includes('/api/assistant/threads/') && response.request().method() === 'DELETE');
  await page.getByRole('button', { name: 'Clear conversation' }).click();
  assert.equal((await clearThreadResponse).status(), 200);
  await page.getByText('Mocked QA response').waitFor({ state: 'detached' });
  assert.equal(await page.getByText('Mocked QA response').count(), 0, 'clearing the conversation removes prior turns');

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`http://127.0.0.1:${webPort}/`);
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor();
  await page.locator('.kpi-grid').waitFor();
  const dashboardKpis = page.locator('.kpi strong');
  await page.waitForFunction(() => document.querySelector('.kpi strong')?.textContent === '3', null, { timeout: 10000 }).catch(async (error) => {
    console.log('Mobile dashboard diagnostics:', { body: await page.locator('body').innerText(), errors, failedRequests, apiResponses: apiResponses.slice(-12) });
    throw error;
  });
  assert.equal(await dashboardKpis.nth(0).innerText(), '3');
  assert.equal(await dashboardKpis.nth(1).innerText(), 'Rs 500.00');
  assert.equal(await dashboardKpis.nth(2).innerText(), '250.00 kWh');
  assert.equal(await page.locator('body').evaluate((el) => el.scrollWidth <= innerWidth), true, 'mobile dashboard has no horizontal overflow');
  await page.screenshot({ path: join(screenshots, 'dashboard-mobile.png'), fullPage: true });
  await page.getByRole('link', { name: /Bill Management/i }).click();
  for (const title of billSections) await page.getByRole('heading', { name: title, exact: true }).waitFor();
  assert.equal(await page.locator('body').evaluate((el) => el.scrollWidth <= innerWidth), true, 'mobile Bill Management page has no horizontal overflow');
  await page.screenshot({ path: join(screenshots, 'bill-management-mobile.png'), fullPage: true });
  const fab = await page.getByRole('button', { name: /Open WattWise assistant/i }).boundingBox();
  assert.ok(fab && fab.x >= 0 && fab.x + fab.width <= 390, 'mobile assistant launcher remains visible');
  await page.getByRole('button', { name: /Open WattWise assistant/i }).click();
  const chat = await page.locator('.chat-panel').boundingBox();
  assert.ok(chat && chat.x >= 0 && chat.x + chat.width <= 390, 'mobile assistant panel remains visible');

  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto(`http://127.0.0.1:${webPort}/`);
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor();
  assert.equal(await page.locator('body').evaluate((el) => el.scrollWidth <= innerWidth), true, 'tablet dashboard has no horizontal overflow');
  await page.screenshot({ path: join(screenshots, 'dashboard-tablet.png'), fullPage: true });
  for (const [label, href, heading] of [
    ['Connections', '/connections', 'Electricity Connections'],
    ['Insights', '/insights', 'Insights'],
    ['PDF reports', '/reports', 'PDF reports'],
    ['Bill Management', '/bills', 'Bill Management'],
  ]) {
    await page.getByRole('link', { name: new RegExp(label, 'i') }).click();
    await page.getByRole('heading', { name: heading }).waitFor();
    assert.equal(await page.locator('body').evaluate((el) => el.scrollWidth <= innerWidth), true, `tablet ${label} page has no horizontal overflow`);
  }

  assert.deepEqual(failedRequests, [], `failed browser requests: ${failedRequests.join('; ')}`);
  // The invalid file and calculator cases intentionally exercise visible 400/422 validation errors.
  const unexpectedErrors = errors.filter((message) => !/Failed to load resource: the server responded with a status (?:of )?(?:400|422) \(/i.test(message));
  assert.deepEqual(unexpectedErrors, [], `browser console/page errors: ${unexpectedErrors.join('; ')}`);
  console.log('E2E PASS: Dashboard, connection CRUD/details, OCR confirmation/validation, calculator, history/search, comparison, analytics/recommendations/prediction/estimate, PDF download, assistant routing/privacy/clear, and desktop/tablet/mobile responsive checks.');
} finally {
  await browser?.close();
  for (const child of children.reverse()) {
    if (child.exitCode === null && child.signalCode === null) child.kill();
  }
  await Promise.all(children.map((child) => {
    if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve();
    return new Promise((resolve) => {
      const timeout = setTimeout(resolve, 5000);
      child.once('exit', () => { clearTimeout(timeout); resolve(); });
    });
  }));
  await rm(temp, { recursive: true, force: true });
}

