import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../src/App";

const customer = { id: "synthetic-customer-1", name: "Fictional Client", email: "" };
const property = { id: "synthetic-property-1", customer_id: customer.id, address: "10 Fictional Way" };
const job = { id: "synthetic-job-1", number: "SYN-J-000001", customer_id: customer.id, property_id: property.id, category: "BOILER", scope_summary: "Inspect fictional equipment", status: "NEW_INQUIRY" };
const estimate = { id: "synthetic-estimate-1", number: "SYN-E-000001", current_revision_id: "synthetic-revision-1" };
const firstRevision = { id: "synthetic-revision-1", estimate_id: estimate.id, revision_no: 1, version: 1, state: "DRAFT", scope: "", lines: [], policy: null };
const initialLineFixture = { category: "MATERIAL", description: "Synthetic material", quantity: "1.0000", unit_cost: "100.0000" };

function reply(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("synthetic customer-to-estimate flow displays draft price and clears it after an edit", async () => {
  let savedVersion = 1;
  let createdCustomer = false;
  let createdJob = false;
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input);
    const method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path === "/api/v1/customers" && method === "GET") return reply(createdCustomer ? [customer] : []);
    if (path === "/api/v1/jobs" && method === "GET") return reply(createdJob ? [job] : []);
    if (path.startsWith("/api/v1/customers/duplicate-candidates")) return reply([]);
    if (path === "/api/v1/customers" && method === "POST") {
      expect(JSON.parse(String(init?.body)).email).toBe("");
      createdCustomer = true;
      return reply(customer, 201);
    }
    if (path === `/api/v1/customers/${customer.id}/properties` && method === "POST") return reply(property, 201);
    if (path === `/api/v1/customers/${customer.id}/properties` && method === "GET") return reply([property]);
    if (path === "/api/v1/jobs" && method === "POST") {
      expect(JSON.parse(String(init?.body)).property_id).toBe(property.id);
      createdJob = true;
      return reply(job, 201);
    }
    if (path === `/api/v1/jobs/${job.id}/estimates` && method === "POST") return reply({ estimate, revision: firstRevision }, 201);
    if (path === `/api/v1/estimate-revisions/${firstRevision.id}` && method === "PATCH") {
      const body = JSON.parse(String(init?.body));
      expect(body.version).toBe(savedVersion);
      expect(body.scope).toBe("Prefilled synthetic estimate scope");
      savedVersion += 1;
      return reply({ ...firstRevision, scope: body.scope, lines: body.lines, policy: body.policy, version: savedVersion });
    }
    if (path === `/api/v1/estimate-revisions/${firstRevision.id}/calculate?expected_version=${savedVersion}` && method === "POST") {
      return reply({ direct_precont: "100.00", contingency: "0.00", direct_display_adjustment: "0.00",
        direct_cost: "100.00", overhead_recovery: "10.00", cost_base_display_adjustment: "0.00",
        priced_cost_base: "110.00", price_before_tax: "146.67",
        blockers: ["pricing_policy_unconfirmed"], can_submit_or_issue: false });
    }
    if (path === `/api/v1/estimates/${estimate.id}/revisions` && method === "POST") {
      const body = JSON.parse(String(init?.body));
      expect(body).toEqual({ expected_revision_id: firstRevision.id, expected_version: 3 });
      return reply({ ...firstRevision, id: "synthetic-revision-2", revision_no: 2, version: 1,
        scope: "Prepare a fictional equipment service draft", lines: [{ category: "MATERIAL", description: "Synthetic material", quantity: "1.0000", unit_cost: "100.0000" }],
        policy: { version: "synthetic-preview-v1", method: "TARGET_GROSS_MARGIN", rate: "0.250000", contingency_rate: "0.000000", overhead_rate: "0.200000" } }, 201);
    }
    throw new Error(`Unexpected synthetic fixture request: ${method} ${path}`);
  }));

  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole("button", { name: "Check and create customer" }));
  expect(await screen.findByText(`ID ${customer.id}`)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Add property" }));
  expect(await screen.findByText("Linked to customer")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Open sample job" }));
  expect(await screen.findByText("Sample service · NEW_INQUIRY")).toBeTruthy();
  expect(await screen.findByRole("table", { name: "Recent jobs" })).toBeTruthy();
  await user.clear(screen.getByLabelText("Estimate scope"));
  await user.type(screen.getByLabelText("Estimate scope"), "Prefilled synthetic estimate scope");
  await user.click(screen.getByRole("button", { name: "Create draft estimate" }));
  expect(await screen.findByText("Revision 1 · DRAFT")).toBeTruthy();
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Prefilled synthetic estimate scope");
  await user.click(screen.getByRole("button", { name: "Save draft and calculate" }));
  expect(await screen.findByText("$146.67")).toBeTruthy();
  await user.clear(screen.getByLabelText("Overhead rate"));
  await user.type(screen.getByLabelText("Overhead rate"), "0.200000");
  expect(screen.queryByText("$146.67")).toBeNull();
  expect(screen.getByRole("button", { name: "Save changes before copying" }).hasAttribute("disabled")).toBe(true);
  await user.click(screen.getByRole("button", { name: "Save draft and calculate" }));
  expect(await screen.findByText("Draft saved as version 3.")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Copy last saved draft to a new revision" }));
  expect(await screen.findByText("Revision 2 · DRAFT")).toBeTruthy();
  expect(calls).toContain(`POST /api/v1/estimate-revisions/${firstRevision.id}/calculate?expected_version=2`);
});

test("duplicate candidates show identifiers and allow selecting an existing customer and property", async () => {
  const existing = { ...customer, email: "existing@example.invalid" };
  const secondProperty = { ...property, id: "synthetic-property-2", address: "20 Fictional Way" };
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input);
    if (path === "/api/v1/customers") return reply([existing]);
    if (path === "/api/v1/jobs") return reply([]);
    if (path.startsWith("/api/v1/customers/duplicate-candidates")) return reply([existing]);
    if (path === `/api/v1/customers/${existing.id}/properties`) return reply([property, secondProperty]);
    throw new Error(`Unexpected synthetic fixture request: ${init?.method ?? "GET"} ${path}`);
  }));

  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole("button", { name: "Check and create customer" }));
  expect(await screen.findByText(`existing@example.invalid · ID ${existing.id}`)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Use this customer" }));
  expect(await screen.findByText("Linked to customer")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: `Use service property ${secondProperty.address}` }));
  await waitFor(() => expect(screen.getByText("20 Fictional Way", { selector: ".record strong" })).toBeTruthy());
});

test("recent registers show a recoverable load error and then empty states", async () => {
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const path = String(input);
    if (path === "/api/v1/customers") return fail ? new Response("Service unavailable", { status: 502 }) : reply([]);
    if (path === "/api/v1/jobs") return reply([]);
    throw new Error(`Unexpected synthetic fixture request: ${path}`);
  }));
  const user = userEvent.setup();
  render(<App />);
  expect((await screen.findAllByText(/Could not load .*Preview API unavailable \(HTTP 502\)/)).length).toBe(2);
  expect(screen.getByText("Count unavailable")).toBeTruthy();
  fail = false;
  await user.click(screen.getByRole("button", { name: "Refresh lists" }));
  expect(await screen.findByText("No customers yet. Start with the customer panel above.")).toBeTruthy();
  expect(screen.getByText("No jobs yet. Link a property to open a job.")).toBeTruthy();
});

test("opens a persisted job and hydrates its current estimate after refresh", async () => {
  const savedRevision = { ...firstRevision, id: "synthetic-revision-2", revision_no: 2, version: 1,
    scope: "Persisted synthetic scope",
    lines: [{ category: "MATERIAL", description: "Persisted sample part", quantity: "1.0000", unit_cost: "100.0000" }],
    policy: { version: "synthetic-preview-v1", method: "TARGET_GROSS_MARGIN", rate: "0.250000", contingency_rate: "0.000000", overhead_rate: "0.100000" } };
  const persistedEstimate = { ...estimate, current_revision_id: savedRevision.id };
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input), method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path === "/api/v1/customers") return reply([customer]);
    if (path === "/api/v1/jobs") return reply([job]);
    if (path === `/api/v1/jobs/${job.id}`) return reply(job);
    if (path === `/api/v1/customers/${customer.id}`) return reply(customer);
    if (path === `/api/v1/properties/${property.id}`) return reply(property);
    if (path === `/api/v1/customers/${customer.id}/properties`) return reply([property]);
    if (path === `/api/v1/jobs/${job.id}/estimates`) return reply([persistedEstimate]);
    if (path === `/api/v1/estimates/${estimate.id}`) return reply({ estimate: persistedEstimate, current_revision: savedRevision });
    if (path === `/api/v1/estimate-revisions/${savedRevision.id}/calculate?expected_version=1` && method === "POST")
      return reply({ direct_precont: "100.00", contingency: "0.00", direct_display_adjustment: "0.00",
        direct_cost: "100.00", overhead_recovery: "10.00", cost_base_display_adjustment: "0.00",
        priced_cost_base: "110.00", price_before_tax: "146.67", blockers: ["pricing_policy_unconfirmed"],
        can_submit_or_issue: false });
    throw new Error(`Unexpected persisted fixture request: ${method} ${path}`);
  }));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: `Open job ${job.scope_summary}` }));
  expect(await screen.findByText("Revision 2 · DRAFT")).toBeTruthy();
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe(savedRevision.scope);
  expect((screen.getByLabelText("Unit cost") as HTMLInputElement).value).toBe("100.0000");
  expect(await screen.findByText("$146.67")).toBeTruthy();
  expect(calls).toContain(`GET /api/v1/estimates/${estimate.id}`);
  expect(calls).not.toContain(`POST /api/v1/jobs/${job.id}/estimates`);
});

test("recent customer opens a clean context and protects unsaved worksheet edits", async () => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input), method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path === "/api/v1/customers") return reply([customer]);
    if (path === "/api/v1/jobs") return reply([job]);
    if (path === `/api/v1/customers/${customer.id}`) return reply(customer);
    if (path === `/api/v1/customers/${customer.id}/properties`) return reply([property]);
    if (path === `/api/v1/jobs/${job.id}`) return reply(job);
    if (path === `/api/v1/properties/${property.id}`) return reply(property);
    if (path === `/api/v1/jobs/${job.id}/estimates`) return reply([estimate]);
    if (path === `/api/v1/estimates/${estimate.id}`)
      return reply({ estimate, current_revision: { ...firstRevision, scope: "Saved old estimate" } });
    throw new Error(`Unexpected navigation fixture request: ${method} ${path}`);
  }));
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
  vi.stubGlobal("confirm", confirm);
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: `Open job ${job.scope_summary}` }));
  await waitFor(() => expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Saved old estimate"));
  await user.type(screen.getByLabelText("Estimate scope"), " changed");
  const openCustomer = screen.getByRole("button", { name: `Open customer ${customer.name}` });
  await user.click(openCustomer);
  expect(confirm).toHaveBeenCalledTimes(1);
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Saved old estimate changed");
  const customerReads = calls.filter(call => call === `GET /api/v1/customers/${customer.id}`).length;
  await user.click(openCustomer);
  await waitFor(() => expect(screen.getByText("Not opened")).toBeTruthy());
  expect(calls.filter(call => call === `GET /api/v1/customers/${customer.id}`).length).toBe(customerReads + 1);
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Prepare a fictional equipment service draft");
  expect(screen.getByRole("button", { name: "Open sample job" }).hasAttribute("disabled")).toBe(false);
});

test("an existing job can start a separate estimate and switch back without carrying draft inputs", async () => {
  const secondEstimate = { id: "synthetic-estimate-2", number: "SYN-E-000002", current_revision_id: "synthetic-revision-2" };
  const secondRevision = { ...firstRevision, id: "synthetic-revision-2", estimate_id: secondEstimate.id };
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input), method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path === "/api/v1/customers") return reply([customer]);
    if (path === "/api/v1/jobs") return reply([job]);
    if (path === `/api/v1/jobs/${job.id}`) return reply(job);
    if (path === `/api/v1/customers/${customer.id}`) return reply(customer);
    if (path === `/api/v1/properties/${property.id}`) return reply(property);
    if (path === `/api/v1/customers/${customer.id}/properties`) return reply([property]);
    if (path === `/api/v1/jobs/${job.id}/estimates` && method === "GET") return reply([estimate]);
    if (path === `/api/v1/jobs/${job.id}/estimates` && method === "POST") return reply({ estimate: secondEstimate, revision: secondRevision }, 201);
    if (path === `/api/v1/estimates/${estimate.id}`) return reply({ estimate, current_revision: {
      ...firstRevision, scope: "Saved estimate one", lines: [{ ...initialLineFixture, description: "Saved first line" }] } });
    throw new Error(`Unexpected estimate navigation request: ${method} ${path}`);
  }));
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true).mockReturnValueOnce(true);
  vi.stubGlobal("confirm", confirm);
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: `Open job ${job.scope_summary}` }));
  await waitFor(() => expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Saved estimate one"));
  await user.type(screen.getByLabelText("Estimate scope"), " changed");
  await user.click(screen.getByRole("button", { name: "Create another draft estimate" }));
  expect(calls).not.toContain(`POST /api/v1/jobs/${job.id}/estimates`);
  await user.click(screen.getByRole("button", { name: "Create another draft estimate" }));
  await waitFor(() => expect(screen.getByText("Revision 1 · DRAFT")).toBeTruthy());
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Prepare a fictional equipment service draft");
  expect((screen.getByLabelText("Description") as HTMLInputElement).value).toBe("Synthetic material");
  await user.click(screen.getByRole("button", { name: `Open estimate ${estimate.number}` }));
  await waitFor(() => expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe("Saved estimate one"));
  expect((screen.getByLabelText("Description") as HTMLInputElement).value).toBe("Saved first line");
  expect(calls.filter(call => call === `POST /api/v1/jobs/${job.id}/estimates`).length).toBe(1);
  await user.click(screen.getByRole("button", { name: "Start another job for this customer" }));
  expect(screen.getByRole("button", { name: "Open sample job" }).hasAttribute("disabled")).toBe(false);
  expect(screen.getByRole("button", { name: "Create draft estimate" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: `Use service property ${property.address}` }).getAttribute("aria-pressed")).toBe("true");
});


test.each([409, 503])("failed draft save (%s) preserves inputs and cannot report a successful save", async status => {
  const calls: string[] = [];
  const saved = { ...firstRevision, scope: "Saved fictional scope", lines: [initialLineFixture] };
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input), method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path === "/api/v1/customers") return reply([customer]);
    if (path === "/api/v1/jobs") return reply([job]);
    if (path === `/api/v1/jobs/${job.id}`) return reply(job);
    if (path === `/api/v1/customers/${customer.id}`) return reply(customer);
    if (path === `/api/v1/properties/${property.id}`) return reply(property);
    if (path === `/api/v1/customers/${customer.id}/properties`) return reply([property]);
    if (path === `/api/v1/jobs/${job.id}/estimates`) return reply([estimate]);
    if (path === `/api/v1/estimates/${estimate.id}`) return reply({ estimate, current_revision: saved });
    if (path === `/api/v1/estimate-revisions/${saved.id}` && method === "PATCH") return reply({ detail: status === 409 ? "revision version conflict" : "synthetic service unavailable" }, status);
    throw new Error(`Unexpected failure fixture request: ${method} ${path}`);
  }));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: `Open job ${job.scope_summary}` }));
  await waitFor(() => expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe(saved.scope));
  await user.type(screen.getByLabelText("Estimate scope"), " with local edits");
  await user.click(screen.getByRole("button", { name: "Save draft and calculate" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe(saved.scope + " with local edits");
  expect(screen.queryByText(/Draft saved as version/)).toBeNull();
  expect(screen.getByRole("button", { name: "Save changes before copying" }).hasAttribute("disabled")).toBe(true);
  expect(calls.some(call => call.includes("/calculate"))).toBe(false);
  if (status === 409) {
    expect(screen.getByText(/Your worksheet inputs are still here/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Discard local edits and reload saved draft" }));
    await waitFor(() => expect((screen.getByLabelText("Estimate scope") as HTMLInputElement).value).toBe(saved.scope));
  } else {
    expect(screen.queryByRole("button", { name: "Discard local edits and reload saved draft" })).toBeNull();
  }
});
