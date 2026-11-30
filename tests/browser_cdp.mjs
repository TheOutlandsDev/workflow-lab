// Local synthetic UI smoke check through an isolated headless Chrome profile.
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { accessSync, constants, mkdtempSync, mkdirSync, readFileSync, realpathSync,
  rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, dirname, isAbsolute, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const sleep = ms => new Promise(done => setTimeout(done, ms));
const assert = (value, message) => { if (!value) throw new Error(message); };
const project = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const resultRoot = resolve(process.env.OUTLANDS_TEST_RESULTS_DIR || join(project, "test-results"));
mkdirSync(resultRoot, {recursive: true, mode: 0o700});

function contained(root, path) {
  const value = relative(root, path);
  return value === "" || (!isAbsolute(value) && value !== ".." && !value.startsWith("../"));
}

function screenshotPath(path) {
  assert(path, "a screenshot output path is required");
  const target = resolve(path);
  assert(contained(realpathSync(resultRoot), realpathSync(dirname(target))),
    "screenshots must stay in OUTLANDS_TEST_RESULTS_DIR");
  assert(target.toLowerCase().endsWith(".png"), "screenshot output must end in .png");
  assert(!existsSync(target), "refusing to overwrite an existing screenshot");
  return target;
}

function browserExecutable() {
  const selected = process.env.OUTLANDS_CHROME_BIN;
  const candidates = selected ? [resolve(selected)] : (process.env.PATH || "")
    .split(delimiter).filter(Boolean).flatMap(directory =>
      ["google-chrome", "chromium", "chromium-browser"].map(name => join(directory, name)));
  for (const candidate of candidates) {
    try { accessSync(candidate, constants.X_OK); return realpathSync(candidate); }
    catch { /* try the next explicitly available executable */ }
  }
  throw new Error("set OUTLANDS_CHROME_BIN or put Chromium/Chrome on PATH");
}

function guardedUrl(value) {
  const url = new URL(value);
  assert(url.protocol === "http:" && url.hostname === "127.0.0.1" &&
    url.port === "5173" && !url.username && !url.password,
  "browser checks accept only the candidate loopback Vite origin");
  return url.href;
}

class DevTools {
  constructor(socket) {
    this.socket = socket;
    this.counter = 0;
    this.pending = new Map();
    this.events = new Map();
    socket.addEventListener("message", event => {
      const message = JSON.parse(event.data);
      if (message.id) {
        const promise = this.pending.get(message.id);
        if (!promise) return;
        this.pending.delete(message.id);
        clearTimeout(promise.timer);
        if (message.error) promise.reject(new Error(JSON.stringify(message.error)));
        else promise.resolve(message.result);
      } else if (message.method && this.events.has(message.method)) {
        for (const done of this.events.get(message.method)) done(message.params);
        this.events.delete(message.method);
      }
    });
  }

  send(method, params = {}) {
    const id = ++this.counter;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`DevTools command timed out: ${method}`));
      }, 10000);
      this.pending.set(id, { resolve, reject, timer });
      this.socket.send(JSON.stringify({ id, method, params }));
    });
  }

  waitEvent(method) {
    return new Promise((resolve, reject) => {
      const done = value => { clearTimeout(timer); resolve(value); };
      const timer = setTimeout(() => {
        this.events.set(method, (this.events.get(method) || []).filter(item => item !== done));
        reject(new Error(`DevTools event timed out: ${method}`));
      }, 15000);
      this.events.set(method, [...(this.events.get(method) || []), done]);
    });
  }

  async evaluate(expression) {
    const response = await this.send("Runtime.evaluate", {
      expression, awaitPromise: true, returnByValue: true,
    });
    if (response.exceptionDetails) throw new Error(JSON.stringify(response.exceptionDetails));
    return response.result.value;
  }

  async waitFor(expression, message, timeoutMs = 10000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const value = await this.evaluate(expression);
      if (value) return value;
      await sleep(80);
    }
    throw new Error(`Timed out: ${message}`);
  }

  async clickButton(label) {
    const locator = `[...document.querySelectorAll('button')].find(item =>
      (item.textContent.trim() === ${JSON.stringify(label)} || item.getAttribute('aria-label') === ${JSON.stringify(label)}) && !item.disabled && item.getClientRects().length)`;
    await this.pointerClick(locator, `button ${label}`);
  }

  async pointerTarget(locator, description) {
    await this.waitFor(`!!(${locator})`, description, 6000);
    // Respect the page's smooth-scroll semantics, then wait for the real target.
    await this.evaluate(`(() => { (${locator}).scrollIntoView({block: 'center', inline: 'center'}); return true; })()`);
    const deadline = Date.now() + 6000;
    let previous;
    let stable = 0;
    while (Date.now() < deadline) {
      const current = await this.evaluate(`(() => {
        const element = ${locator};
        if (!element || element.disabled || !element.getClientRects().length) return null;
        const bounds = element.getBoundingClientRect();
        const x = bounds.left + bounds.width / 2, y = bounds.top + bounds.height / 2;
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return null;
        const hit = document.elementFromPoint(x, y);
        if (!hit || !element.contains(hit) || getComputedStyle(element).visibility !== 'visible') return null;
        return {x, y, width: bounds.width, height: bounds.height, scrollX, scrollY};
      })()`);
      const settled = current && previous && Object.keys(current).every(key =>
        Math.abs(current[key] - previous[key]) < 0.25);
      stable = settled ? stable + 1 : 0;
      if (stable >= 3) return current;
      previous = current;
      await sleep(80);
    }
    throw new Error(`Pointer target did not settle or was obscured: ${description}`);
  }

  async pointerClick(locator, description) {
    const target = await this.pointerTarget(locator, description);
    await this.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: target.x, y: target.y });
    const stillHit = await this.evaluate(`(() => {
      const element = ${locator};
      const hit = document.elementFromPoint(${target.x}, ${target.y});
      return !!element && !!hit && element.contains(hit);
    })()`);
    assert(stillHit, `pointer target changed before press: ${description}`);
    await this.send("Input.dispatchMouseEvent", { type: "mousePressed", x: target.x, y: target.y, button: "left", clickCount: 1 });
    await this.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: target.x, y: target.y, button: "left", clickCount: 1 });
  }

  async fillLabel(label, value) {
    const locator = `[...document.querySelectorAll('label')].find(item =>
      item.textContent.trim() === ${JSON.stringify(label)})?.querySelector('input')`;
    await this.pointerClick(locator, `input ${label}`);
    assert(await this.evaluate(`document.activeElement === (${locator})`), `input ${label} did not receive focus`);
    await this.send("Input.dispatchKeyEvent", {type: "keyDown", key: "a", code: "KeyA", windowsVirtualKeyCode: 65, modifiers: 2});
    await this.send("Input.dispatchKeyEvent", {type: "keyUp", key: "a", code: "KeyA", windowsVirtualKeyCode: 65, modifiers: 2});
    await this.send("Input.insertText", {text: value});
    const seen = await this.evaluate(`[...document.querySelectorAll('label')].find(item => item.textContent.trim() === ${JSON.stringify(label)})?.querySelector('input')?.value`);
    assert(seen === value, `input ${label} did not retain typed value: ${seen}`);
  }

  async viewport(width, height) {
    await this.send("Emulation.setDeviceMetricsOverride", {
      width, height, deviceScaleFactor: 1, mobile: width < 620,
    });
  }

  async navigate(url) {
    const loaded = this.waitEvent("Page.loadEventFired");
    await this.send("Page.navigate", { url });
    await loaded;
  }

  async capture(path) {
    const layout = await this.evaluate(`(() => ({
      width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
      height: Math.ceil(Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)),
      footerBottom: document.querySelector('.page-footer')?.getBoundingClientRect().bottom + window.scrollY,
      estimateTop: document.querySelector('.estimate-panel')?.getBoundingClientRect().top + window.scrollY,
      contextTop: document.querySelector('.context-column')?.getBoundingClientRect().top + window.scrollY,
      contextCards: document.querySelectorAll('.context-panel').length,
      visibleContextBodies: [...document.querySelectorAll('.context-panel .panel-body')]
        .filter(item => item.getClientRects().length && getComputedStyle(item).visibility !== 'hidden').length,
      selectCount: document.querySelectorAll('select').length,
      tableScroll: [...document.querySelectorAll('.table-scroll')].map(item => ({
        client: item.clientWidth, content: item.scrollWidth, focusable: item.tabIndex === 0,
      })),
    }))()`);
    assert(layout.scrollWidth <= layout.width + 1, `page overflows viewport: ${JSON.stringify(layout)}`);
    assert(layout.height - layout.footerBottom < 120, `excess trailing whitespace: ${JSON.stringify(layout)}`);
    const screenshot = await this.send("Page.captureScreenshot", {
      format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: layout.width, height: layout.height, scale: 1 },
    });
    writeFileSync(screenshotPath(path), Buffer.from(screenshot.data, "base64"), {flag: "wx", mode: 0o600});
    return layout;
  }
}

async function failureDiagnostics(browser, error) {
  const stem = `workflow-browser-failure-${Date.now()}-${randomUUID().slice(0, 8)}`;
  const details = await browser.evaluate(`(() => ({
    url: location.href, title: document.title,
    viewport: {width: innerWidth, height: innerHeight, scrollX, scrollY},
    active: {tag: document.activeElement?.tagName, label: document.activeElement?.getAttribute('aria-label')},
    text: document.body?.innerText.slice(0, 12000),
    html: document.documentElement.outerHTML.slice(0, 24000),
    buttons: [...document.querySelectorAll('button')].slice(0, 60).map(button => {
      const rect = button.getBoundingClientRect();
      return {text: button.textContent.trim().slice(0, 160), label: button.getAttribute('aria-label'),
        disabled: button.disabled, x: rect.x, y: rect.y, width: rect.width, height: rect.height};
    }),
  }))()`);
  const metadata = join(resultRoot, `${stem}.json`);
  writeFileSync(metadata, JSON.stringify({error: String(error).slice(0, 1000), ...details}, null, 2),
    {flag: "wx", mode: 0o600});
  const screenshot = await browser.send("Page.captureScreenshot", {format: "png", captureBeyondViewport: false});
  const png = screenshotPath(join(resultRoot, `${stem}.png`));
  writeFileSync(png, Buffer.from(screenshot.data, "base64"), {flag: "wx", mode: 0o600});
  console.error(`BROWSER_FAILURE_DIAGNOSTICS=${JSON.stringify({metadata, png})}`);
}

async function withBrowser(callback) {
  const executable = browserExecutable();
  const profile = mkdtempSync(join(tmpdir(), "tmo-chrome-"));
  const chrome = spawn(executable, [
    "--headless=new", ...(process.env.OUTLANDS_CHROME_NO_SANDBOX === "1" ? ["--no-sandbox"] : []),
    "--disable-gpu", "--disable-dev-shm-usage", "--disable-background-networking", "--no-first-run",
    "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost;[::1]",
    "--remote-debugging-address=127.0.0.1",
    "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank",
  ], { cwd: project, stdio: "ignore", env: Object.fromEntries(Object.entries(process.env)
    .filter(([key]) => ["PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP",
      "SYSTEMROOT", "LD_LIBRARY_PATH"].includes(key))) });
  let spawnError;
  chrome.on("error", error => { spawnError = error; });
  let socket;
  let browser;
  try {
    const portFile = join(profile, "DevToolsActivePort");
    for (let attempt = 0; attempt < 100 && !existsSync(portFile); attempt++) {
      if (spawnError) throw spawnError;
      assert(chrome.exitCode === null, "headless browser exited during startup");
      await sleep(70);
    }
    assert(existsSync(portFile), "headless Chrome did not open DevTools");
    const port = Number(readFileSync(portFile, "utf8").split("\n")[0]);
    assert(Number.isInteger(port) && port >= 1024 && port <= 65535, "invalid DevTools port");
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`,
      {signal: AbortSignal.timeout(5000)})).json();
    const page = targets.find(target => target.type === "page");
    assert(page, "Chrome page target missing");
    const endpoint = new URL(page.webSocketDebuggerUrl);
    assert(endpoint.protocol === "ws:" && endpoint.hostname === "127.0.0.1" &&
      endpoint.port === String(port), "DevTools endpoint must remain on private loopback");
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolveOpen, rejectOpen) => {
      socket.addEventListener("open", resolveOpen, { once: true });
      socket.addEventListener("error", rejectOpen, { once: true });
    });
    browser = new DevTools(socket);
    await browser.send("Page.enable");
    await browser.send("Runtime.enable");
    let timer;
    try {
      return await Promise.race([callback(browser), new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("synthetic browser check exceeded 70 seconds")), 70000);
      })]);
    } finally { clearTimeout(timer); }
  } catch (error) {
    if (browser) {
      let timer;
      try {
        await Promise.race([failureDiagnostics(browser, error), new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error("failure diagnostics exceeded five seconds")), 5000);
        })]);
      } catch (diagnosticError) {
        console.error(`BROWSER_FAILURE_DIAGNOSTICS_UNAVAILABLE=${String(diagnosticError).slice(0, 300)}`);
      } finally { clearTimeout(timer); }
    }
    throw error;
  } finally {
    socket?.close();
    chrome.kill("SIGTERM");
    await sleep(200);
    if (chrome.exitCode === null) chrome.kill("SIGKILL");
    for (let attempt = 0; attempt < 30 && chrome.exitCode === null && !spawnError; attempt++) await sleep(100);
    rmSync(profile, { recursive: true, force: true });
  }
}

const [mode, urlOrPath, ...extra] = process.argv.slice(2);
assert(["static", "flow", "verify", "navigation", "failures", "unavailable"].includes(mode), "unknown browser mode");
assert(typeof WebSocket === "function", "Node.js with built-in WebSocket support is required");
let targetUrl;
if (mode === "static") {
  const file = realpathSync(resolve(urlOrPath));
  const root = realpathSync(resolve(process.env.OUTLANDS_BROWSER_FILE_ROOT || project));
  assert(contained(root, file), "static browser input must stay in the configured candidate file root");
  targetUrl = pathToFileURL(file).href;
} else {
  targetUrl = guardedUrl(urlOrPath);
}
if (mode === "verify" || mode === "failures") {
  const count = mode === "verify" ? 3 : 1;
  assert(extra.slice(0, count).length === count && extra.slice(0, count).every(value =>
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)),
  "record identifiers must be synthetic UUIDs");
}
const result = await withBrowser(async browser => {
  if (mode === "static") {
    await browser.viewport(390, 844);
    await browser.navigate(targetUrl);
    const layout = await browser.capture(extra[0]);
    assert(layout.contextCards === 4 && layout.visibleContextBodies === 4,
      "static context controls must remain visible without accordions");
    assert(layout.selectCount === 0, "static design contains a dropdown instead of visible choices");
    assert(layout.tableScroll.every(item => item.focusable && item.content > item.client),
      "present narrow tables lack usable horizontal scrolling");
    return { mode, layout, scope: "static layout only; no workflow acceptance" };
  }

  await browser.viewport(1440, 900);
  await browser.navigate(targetUrl);
  if (mode === "flow") {
    await browser.waitFor("document.body.innerText.includes('No customers yet')", "initial API list");
    await browser.clickButton("Check and create customer");
    await browser.waitFor("document.body.innerText.includes('Customer selected')", "customer creation");
    await browser.clickButton("Add property");
    await browser.waitFor("document.body.innerText.includes('Add another property')", "property creation");
    await browser.clickButton("Open sample job");
    await browser.waitFor("document.body.innerText.includes('Job opened')", "job creation");
    await browser.clickButton("Create draft estimate");
    await browser.waitFor("document.body.innerText.includes('Revision 1')", "estimate creation");
    await browser.clickButton("Markup");
    assert(await browser.evaluate("document.querySelector('[role=group][aria-label=Method] button[aria-pressed=true]')?.textContent === 'Markup'"),
      "visible Markup choice did not select its method");
    await browser.clickButton("Target margin");
    await browser.clickButton("Save draft and calculate");
    await browser.waitFor("document.querySelector('.summary .total')?.innerText.includes('$146.67')", "Decimal draft calculation");
    const desktop = await browser.capture(extra[0]);
    await browser.viewport(390, 844);
    await sleep(200);
    const mobile = await browser.capture(extra[1]);
    assert(mobile.estimateTop < mobile.contextTop, "live mobile worksheet is not first");
    assert(mobile.contextCards === 4 && mobile.visibleContextBodies === 4 && mobile.selectCount === 0,
      "mobile context and visible choices require an unexpected accordion or dropdown");
    assert(mobile.tableScroll.length === 2 && mobile.tableScroll.every(item => item.focusable && item.content > item.client), "live narrow tables cannot scroll");
    await browser.viewport(1440, 900);
    await browser.clickButton("Copy last saved draft to a new revision");
    await browser.waitFor("document.body.innerText.includes('Revision 2')", "new estimate revision");
    const revisionCopied = await browser.evaluate("!document.querySelector('.summary') && document.body.innerText.includes('No calculation yet')");
    assert(revisionCopied, "copy did not clear prior calculation");
    return { mode, desktop, mobile, price: "146.67", revisionCopied };
  }

  if (mode === "verify") {
    const [estimateId, customerId, jobId, reopenedMobilePath] = extra;
    await browser.waitFor("!![...document.querySelectorAll('table[aria-label=\"Recent customers\"] td')].find(cell => cell.textContent.includes('Fictional Client'))", "persisted customer list");
    await browser.waitFor("!![...document.querySelectorAll('table[aria-label=\"Recent jobs\"] td')].find(cell => cell.textContent.includes('Inspect fictional equipment'))", "persisted job list");
    const records = await browser.evaluate(`(async () => {
      const paths = ['/api/v1/customers/${customerId}', '/api/v1/jobs/${jobId}', '/api/v1/estimates/${estimateId}'];
      return await Promise.all(paths.map(async path => {const response = await fetch(path); return {status: response.status, body: await response.json()};}));
    })()`);
    assert(records.every(item => item.status === 200), "persisted API records are not readable");
    assert(records[2].body.current_revision.revision_no === 2, "revision copy was not persisted");
    assert(records[2].body.current_revision.lines[0].unit_cost === "100.0000", "Decimal cost did not persist");
    await browser.clickButton("Open job");
    await browser.waitFor("document.querySelector('.summary .total')?.innerText.includes('$146.67')", "reopened calculation");
    const reopened = await browser.evaluate(`(() => ({
      scope: document.querySelector('.scope-block input')?.value,
      amounts: [...document.querySelectorAll('.line input[inputmode="decimal"]')].map(item => item.value),
      revision: document.querySelector('#estimate-panel-body .record strong')?.textContent,
      context: document.querySelector('.record-table')?.innerText,
    }))()`);
    assert(reopened.scope === "Prepare a fictional equipment service draft", "saved scope was not hydrated");
    assert(JSON.stringify(reopened.amounts) === JSON.stringify(["1.0000", "100.0000"]), "saved line amounts were not hydrated");
    assert(reopened.revision.includes("Revision 2"), "current revision was not hydrated");
    assert(reopened.context.includes("SYN-E-000001"), "saved estimate not selected in UI");
    await browser.viewport(390, 844);
    await sleep(150);
    const mobile = await browser.capture(reopenedMobilePath);
    assert(mobile.estimateTop < mobile.contextTop && mobile.visibleContextBodies === 4 && mobile.selectCount === 0,
      "reopened mobile estimate lost task priority or visible controls");
    return { mode, customerId, jobId, estimateId, revision: records[2].body.current_revision.revision_no,
      cost: records[2].body.current_revision.lines[0].unit_cost, reopened, mobile };
  }
  if (mode === "navigation") {
    await browser.waitFor("!!document.querySelector('table[aria-label=\"Recent customers\"]')", "recent customer register");
    await browser.clickButton("Open customer");
    await browser.waitFor("document.body.innerText.includes('Customer selected')", "existing customer reopened");
    await browser.clickButton("Use service property 10 Fictional Way");
    await browser.fillLabel("Scope summary", "Navigation synthetic service job");
    await browser.clickButton("Open sample job");
    await browser.waitFor("document.body.innerText.includes('Job opened')", "new job for existing customer");
    const jobId = await browser.evaluate(`(async () => {
      const jobs = await (await fetch('/api/v1/jobs')).json();
      return jobs.find(item => item.scope_summary === 'Navigation synthetic service job')?.id;
    })()`);
    assert(jobId, "navigation job was not persisted");
    await browser.fillLabel("Estimate scope", "Navigation prefill synthetic scope");
    await browser.clickButton("Create draft estimate");
    await browser.waitFor("document.querySelector('.scope-block input')?.value === 'Navigation prefill synthetic scope'", "first estimate retained prefilled inputs");
    await browser.clickButton("Save draft and calculate");
    await browser.waitFor("document.querySelector('.summary .total')?.innerText.includes('$146.67')", "first navigation estimate saved");
    const firstEstimate = await browser.evaluate(`(async () => (await (await fetch('/api/v1/jobs/${jobId}/estimates')).json())[0])()`);
    assert(firstEstimate, "first navigation estimate was not persisted");

    await browser.evaluate("window.__syntheticConfirmAnswers = [false, true, true]; window.confirm = () => window.__syntheticConfirmAnswers.shift() ?? false");
    await browser.fillLabel("Estimate scope", "Unsaved navigation scope");
    await browser.clickButton("Create another draft estimate");
    const canceled = await browser.evaluate(`(async () => ({
      scope: document.querySelector('.scope-block input')?.value,
      count: (await (await fetch('/api/v1/jobs/${jobId}/estimates')).json()).length,
      promptsRemaining: window.__syntheticConfirmAnswers.length,
    }))()`);
    assert(canceled.scope === "Unsaved navigation scope" && canceled.count === 1 && canceled.promptsRemaining === 2,
      `unsaved cancellation changed the active draft: ${JSON.stringify(canceled)}`);
    await browser.clickButton("Create another draft estimate");
    await browser.waitFor("document.querySelectorAll('[role=group][aria-label=\"Saved estimates for job\"] button').length === 2", "second distinct estimate created");
    const reset = await browser.evaluate(`(async () => ({
      scope: document.querySelector('.scope-block input')?.value,
      description: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Description')?.querySelector('input')?.value,
      estimates: await (await fetch('/api/v1/jobs/${jobId}/estimates')).json(),
    }))()`);
    assert(reset.scope === "Prepare a fictional equipment service draft" && reset.description === "Synthetic material" && reset.estimates.length === 2,
      `distinct estimate carried old worksheet inputs: ${JSON.stringify(reset)}`);
    const secondEstimate = reset.estimates.find(item => item.id !== firstEstimate.id);
    const secondSnapshot = await browser.evaluate(`(async () => (await (await fetch('/api/v1/estimates/${secondEstimate.id}')).json()).current_revision)()`);
    assert(secondSnapshot.scope === "" && secondSnapshot.lines.length === 0, "new distinct estimate should be empty in persistence");
    await browser.clickButton(`Open estimate ${firstEstimate.number}`);
    await browser.waitFor("document.querySelector('.scope-block input')?.value === 'Navigation prefill synthetic scope'", "saved first estimate reopened");
    const restored = await browser.evaluate(`(async () => ({
      selected: document.querySelector('[role=group][aria-label="Saved estimates for job"] button[aria-pressed=true]')?.textContent,
      scope: document.querySelector('.scope-block input')?.value,
      cost: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Unit cost')?.querySelector('input')?.value,
      persisted: (await (await fetch('/api/v1/estimates/${firstEstimate.id}')).json()).current_revision.scope,
    }))()`);
    assert(restored.selected === firstEstimate.number && restored.scope === restored.persisted && restored.cost === "100.0000",
      `saved estimate switch did not hydrate prior record: ${JSON.stringify(restored)}`);
    return {mode, jobId, firstEstimateId: firstEstimate.id, secondEstimateId: secondEstimate.id,
      prefillRetained: true, canceled, reset: {scope: reset.scope, estimateCount: reset.estimates.length}, restored};
  }
  if (mode === "failures") {
    const [estimateId, failurePath] = extra;
    await browser.waitFor("!!document.querySelector('table[aria-label=\"Recent jobs\"]')", "saved job list");
    await browser.clickButton("Open job");
    await browser.waitFor("document.querySelector('.summary .total')?.innerText.includes('$146.67')", "saved draft reopens");
    const saved = await browser.evaluate(`(async () => (await (await fetch('/api/v1/estimates/${estimateId}')).json()).current_revision)()`);
    assert(saved.version === 1 && saved.revision_no === 2, "failure test requires the saved second revision");

    await browser.fillLabel("Rate (decimal)", "bad");
    await browser.clickButton("Save draft and calculate");
    await browser.waitFor("document.querySelector('[role=alert]')?.textContent.includes('invalid decimal input')", "invalid decimal error");
    const invalid = await browser.evaluate(`(() => ({
      rate: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Rate (decimal)')?.querySelector('input')?.value,
      success: !!document.querySelector('.activity')?.textContent.includes('Draft saved'),
      summary: !!document.querySelector('.summary'),
    }))()`);
    assert(invalid.rate === "bad" && !invalid.success && !invalid.summary, "invalid input lost data or showed false success");
    await browser.fillLabel("Rate (decimal)", "0.250000");

    await browser.fillLabel("Unit cost", "250.0000");
    await browser.send("Fetch.enable", {patterns: [{urlPattern: "*estimate-revisions/*", requestStage: "Request"}]});
    const paused = browser.waitEvent("Fetch.requestPaused");
    await browser.clickButton("Save draft and calculate");
    const request = await paused;
    assert(request.request.method === "PATCH", `unexpected intercepted request ${request.request.method}`);
    await browser.send("Fetch.fulfillRequest", {requestId: request.requestId, responseCode: 503,
      responseHeaders: [{name: "Content-Type", value: "application/json"}],
      body: Buffer.from(JSON.stringify({detail: "Synthetic injected save failure"})).toString("base64")});
    await browser.send("Fetch.disable");
    await browser.waitFor("document.querySelector('[role=alert]')?.textContent.includes('Synthetic injected save failure')", "injected save failure");
    const afterFailure = await browser.evaluate(`(async () => ({
      cost: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Unit cost')?.querySelector('input')?.value,
      success: !!document.querySelector('.activity')?.textContent.includes('Draft saved'),
      summary: !!document.querySelector('.summary'),
      persisted: (await (await fetch('/api/v1/estimates/${estimateId}')).json()).current_revision,
    }))()`);
    assert(afterFailure.cost === "250.0000" && !afterFailure.success && !afterFailure.summary,
      "failed save lost input or showed false success");
    assert(afterFailure.persisted.version === 1 && afterFailure.persisted.lines[0].unit_cost === "100.0000",
      "failed save changed persisted revision");

    const external = await browser.evaluate(`(async () => {
      const response = await fetch('/api/v1/estimate-revisions/${saved.id}', {method: 'PATCH',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({version: 1,
          scope: 'Externally updated synthetic scope', lines: ${JSON.stringify(saved.lines)},
          policy: ${JSON.stringify({version:saved.policy.version,method:saved.policy.method,rate:saved.policy.rate,contingency_rate:saved.policy.contingency_rate,overhead_rate:saved.policy.overhead_rate})}})});
      return {status: response.status, body: await response.json()};
    })()`);
    assert(external.status === 200 && external.body.version === 2, `external version advance failed: ${JSON.stringify(external)}`);
    await browser.clickButton("Save draft and calculate");
    await browser.waitFor("document.querySelector('[role=alert]')?.textContent.includes('changed elsewhere')", "stale revision conflict");
    const stale = await browser.evaluate(`(() => ({
      cost: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Unit cost')?.querySelector('input')?.value,
      success: !!document.querySelector('.activity')?.textContent.includes('Draft saved'),
      reload: !![...document.querySelectorAll('button')].find(item => item.textContent.includes('Discard local edits')),
    }))()`);
    assert(stale.cost === "250.0000" && !stale.success && stale.reload, "stale conflict lost local input or hid reload");
    await browser.capture(failurePath);
    await browser.clickButton("Discard local edits and reload saved draft");
    await browser.waitFor("document.querySelector('.scope-block input')?.value === 'Externally updated synthetic scope'", "explicit reload");
    const reloaded = await browser.evaluate(`(() => ({
      cost: [...document.querySelectorAll('label')].find(item => item.textContent.trim() === 'Unit cost')?.querySelector('input')?.value,
      revision: document.querySelector('.compact-summary')?.textContent,
      summary: document.querySelector('.summary .total')?.textContent,
    }))()`);
    assert(reloaded.cost === "100.0000" && reloaded.summary.includes("$146.67"), "explicit reload did not hydrate saved inputs");
    return {mode, invalid, afterFailure: {cost: afterFailure.cost, persistedVersion: afterFailure.persisted.version},
      stale, reloaded};
  }
  if (mode === "unavailable") {
    await browser.waitFor("document.body.innerText.includes('Could not load customers')", "API unavailable list error");
    await browser.clickButton("Check and create customer");
    await browser.waitFor("!!document.querySelector('[role=alert]')", "API unavailable action error");
    const state = await browser.evaluate(`(() => ({
      alert: document.querySelector('[role=alert]')?.textContent,
      selected: document.body.innerText.includes('Customer selected'),
      saved: document.body.innerText.includes('Draft saved as version'),
    }))()`);
    assert(!state.selected && !state.saved, "unavailable API showed false success");
    return {mode, state};
  }
  throw new Error(`Unknown browser mode: ${mode}`);
});
console.log(`BROWSER_RESULT=${JSON.stringify(result)}`);
