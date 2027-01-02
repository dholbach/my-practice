/**
 * Tests for invoice_detail.js — changing an invoice's status from the dropdown.
 * Run with: node invoice_detail.test.js
 *
 * Browser IIFE wired on load: a throwaway DOM stub and fetch with the real source
 * loaded via `vm` (plain `node <file>`, see dev.py cmd_test_js), MPToast recorded.
 * Pinned: the form-encoded request, the badge / paid-date / toast updates, and the
 * failure paths, a refused change showing the server's reason.
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { check, done } = require("./test_harness.js");

const SOURCE = fs.readFileSync(path.join(__dirname, "invoice_detail.js"), "utf8");
const POST_JSON = fs.readFileSync(path.join(__dirname, "post_json.js"), "utf8");


class FakeNode {
    constructor() {
        this.children = [];
        this.className = "";
        this.textContent = "";
        this.style = {};
        this.value = "";
        this.removed = false;
    }
    appendChild(child) {
        this.children.push(child);
    }
    replaceChildren(...nodes) {
        this.children = nodes;
        this.textContent = "";
    }
    remove() {
        this.removed = true;
    }
}

function load({ response, throws = false }) {
    const select = new FakeNode();
    select._listeners = {};
    select.addEventListener = (type, fn) => (select._listeners[type] = fn);
    select.value = "paid";
    const cancelled = { hidden: true, disabled: true };
    select.querySelector = () => cancelled;
    const ids = {
        "invoice-detail-js": { dataset: { updateUrl: "/invoices/5/status/", statusChanged: "Status changed to:", error: "Error changing status" } },
        "status-select": select,
        "status-badge": new FakeNode(),
        "paid-date-value": new FakeNode(),
        "history-stale": Object.assign(new FakeNode(), { hidden: true }),
    };
    const body = new FakeNode();
    body.dataset = { csrfToken: "tok123" };
    const toasts = [];
    const calls = [];
    const timers = [];
    const sandbox = {
        document: { body, getElementById: (id) => ids[id] || null, createElement: () => new FakeNode() },
        fetch: async (url, options) => {
            calls.push({ url, options });
            if (throws) throw new Error("offline");
            return response;
        },
        MPToast: { show: (message, options) => toasts.push({ message, kind: (options || {}).kind || "success" }) },
        setTimeout: (fn, ms) => timers.push({ fn, ms }),
        console: { error: () => {} },
        URLSearchParams,
    };
    vm.createContext(sandbox);
    vm.runInContext(POST_JSON, sandbox);
    vm.runInContext(SOURCE, sandbox);
    return { select, cancelled, ids, body, toasts, calls, timers };
}

const ok = (data) => ({ ok: true, json: async () => data });

(async () => {
    console.log("invoice_detail.js");

    {
        const page = load({ response: ok({ status: "paid", display: "Paid <b>", paid_date: "15.11.2026" }) });
        await page.select._listeners.change.call(page.select);
        check("posts form-encoded to the configured URL with the token", page.calls[0].url === "/invoices/5/status/" && String(page.calls[0].options.body) === "status=paid" && page.calls[0].options.headers["X-CSRFToken"] === "tok123");
        check("the badge gets the new class and text", page.ids["status-badge"].className === "status-badge paid" && page.ids["status-badge"].textContent === "Paid <b>");
        check("the dropdown resets", page.select.value === "");
        check("the history says that a reload shows the change", page.ids["history-stale"].hidden === false);
        check("the paid date is shown", page.ids["paid-date-value"].textContent === "15.11.2026");
        check("a toast names the new status", page.toasts.length === 1 && page.toasts[0].kind === "success" && page.toasts[0].message === "Status changed to: Paid <b>");
    }
    {
        const page = load({ response: ok({ status: "sent", display: "Sent", paid_date: null }) });
        await page.select._listeners.change.call(page.select);
        const dash = page.ids["paid-date-value"].children[0];
        check("an issued invoice may be cancelled", !page.cancelled.hidden && !page.cancelled.disabled);
        check("no paid date shows a dash", dash.className === "text-muted" && dash.textContent === "-");
    }
    {
        const page = load({ response: ok({}) });
        page.select.value = "";
        await page.select._listeners.change.call(page.select);
        check("the empty option does nothing", page.calls.length === 0);
    }
    {
        const page = load({ response: { ok: false, status: 400, json: async () => ({ success: false, error: "An invoice cannot go from Paid to Draft." }) } });
        await page.select._listeners.change.call(page.select);
        check("a refused change shows the server's reason and leaves the badge", page.toasts[0].kind === "error" && page.toasts[0].message === "An invoice cannot go from Paid to Draft." && page.ids["status-badge"].className === "");
        check("a refused change resets the dropdown", page.select.value === "");
        check("a refused change does not offer cancelling", page.cancelled.hidden && page.cancelled.disabled);
    }
    {
        const page = load({ response: { ok: false, status: 502, json: async () => { throw new SyntaxError("not JSON"); } } });
        await page.select._listeners.change.call(page.select);
        check("an error page that isn't JSON shows the generic error", page.toasts[0].kind === "error" && page.toasts[0].message === "Error changing status");
    }
    {
        const page = load({ throws: true });
        await page.select._listeners.change.call(page.select);
        check("a network failure shows the generic error", page.toasts[0].kind === "error" && page.toasts[0].message === "Error changing status");
    }

    done();
})();
