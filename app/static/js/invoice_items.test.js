/**
 * Tests for invoice_items.js — the invoice create/edit line items.
 * Run with: node invoice_items.test.js
 *
 * DOM stub plus the real source via `vm`. Pinned: duration and rate per service
 * type, the prorated rate after a duration edit, the draft invoice date following the latest session, the edit page's
 * deleted-row marking, and what "add item" does to the clone and the counter.
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { check, done } = require("./test_harness.js");

const SOURCE = fs.readFileSync(path.join(__dirname, "invoice_items.js"), "utf8");

// The real MPHttp.readJson, from post_json.js, which base.html loads on every page.
const POST_JSON = fs.readFileSync(path.join(__dirname, "post_json.js"), "utf8");
const httpContext = { document: { body: { dataset: {} } }, JSON, URLSearchParams };
vm.createContext(httpContext);
vm.runInContext(POST_JSON, httpContext);
const MPHttp = httpContext.MPHttp;


const RATES = { 1: { code: "XX-1", rate_60: 100, rate_90: 140 }, 2: { code: "YY-2", rate_60: 100, rate_90: 140 } };

// The options as ServiceTypeSelect renders them; "Other" is the empty choice, without data
function type(text, duration, priceBasis, group = "false") {
    return { text, dataset: { duration: String(duration), priceBasis, group } };
}
const OPTIONS = [
    type("60-Min session", 60, "rate_60"),
    type("90-Min session", 90, "rate_90"),
    type("Cancellation", 0, "rate_60"),
    { text: "Other" },
    type("120-Min group", 120, "rate_90", "true"),
    type("120-Min session", 120, "rate_60"),
    type("Intro call", 20, "free"),
    type("Check-in", 15, "rate_60"),
];

function classList() {
    const names = new Set();
    return { add: (n) => names.add(n), remove: (n) => names.delete(n), has: (n) => names.has(n), toggle(n, on) { on ? names.add(n) : names.delete(n); } };
}

function field(name, extra = {}) {
    return Object.assign({ name, value: "", type: "text", listeners: {}, classList: classList(), addEventListener(t, f) { this.listeners[t] = f; }, matches: () => false }, extra);
}

function select(options, index) {
    return field("items-0-service_type", { options, selectedIndex: index, value: "", matches: (sel) => sel === "[data-item-service]", closest: () => null, dispatchEvent() {} });
}

function load({ mode = "new", clientId = "1", status = "draft", invoiceDate = "", number = "", DateImpl = Date, fetch = () => Promise.resolve({ ok: false, status: 404, json: async () => ({}) }) } = {}) {
    const clientSelect = field("client", { value: clientId, dispatchEvent(e) { (this.listeners[e.type] || (() => {}))(); } });
    const invoiceNumber = field("invoice_number", { value: number });
    const invoiceDateField = field("invoice_date", { value: invoiceDate });
    const statusField = field("status", { value: status });
    const addButton = field("add", { dataset: { mode, itemLabel: "Item", nextNumberUrl: "/next/" } });
    const row = { rate: field("rate"), classList: classList() };
    row.duration = field("items-0-duration", { matches: (sel) => sel === 'input[name*="duration"]', closest: () => row });
    const service = select(OPTIONS, 0);
    row.querySelector = (sel) => (sel === "[data-item-rate]" ? row.rate : sel === 'input[name*="duration"]' ? row.duration : sel === "[data-item-service]" ? service : null);
    service.closest = () => row;
    const sessionDates = [field("items-0-session_date", { value: "2026-03-01", matches: (sel) => sel.includes("session_date") }), field("items-1-session_date", { value: "2026-03-09", matches: (sel) => sel.includes("session_date") })];
    const docListeners = {};
    const document = {
        addEventListener: (t, f) => (docListeners[t] = f),
        getElementById: (id) => ({ "add-item": addButton, id_client: clientSelect, id_invoice_number: invoiceNumber, "client-rates-data": { textContent: JSON.stringify(RATES) } })[id] || null,
        querySelector: (sel) => (sel === 'input[name="invoice_date"]' ? invoiceDateField : sel === 'select[name="status"]' ? statusField : null),
        querySelectorAll: (sel) => (sel === 'input[name*="session_date"]' ? sessionDates : []),
    };
    vm.runInNewContext(SOURCE, { document, fetch, MPHttp, console, Event: class { constructor(type) { this.type = type; } }, Date: DateImpl, Array, RegExp, parseInt, JSON });
    return { change: (target) => docListeners.change({ target }), service, row, invoiceDateField, sessionDates, statusField, clientSelect, invoiceNumber, addButton };
}

console.log("invoice_items.js");

(function () {
    for (const [index, duration, rate, name] of [
        [0, "60", "100.00", "60 minutes"],
        [1, "90", "140.00", "90 minutes, the flat 90-min fee"],
        [2, "0", "100.00", "cancellation"],
        [3, "60", "100.00", "the empty choice"],
        [4, "120", "140.00", "a 2-hour group keeps the 90-min fee"],
        [5, "120", "200.00", "an individual 2-hour session is two 60-min sessions"],
        [6, "20", "0.00", "the intro call is free"],
        [7, "15", "25.00", "a check-in is a quarter of the 60-min fee"],
    ]) {
        const page = load();
        page.service.selectedIndex = index;
        page.change(page.service);
        check(`${name}: duration ${duration}, rate ${rate}`, page.row.duration.value === duration && page.row.rate.value === rate);
    }
})();

(function () {
    for (const [index, minutes, rate, name] of [
        [0, "30", "50.00", "30 minutes is twice the check-in"],
        [0, "45", "75.00", "45 minutes is three quarters of the 60-min fee"],
        [1, "120", "200.00", "120 minutes is the individual 2-hour type, not 120/90 of the 90-min fee"],
        [0, "100", "155.56", "100 minutes prorates from the 90-min fee"],
        [0, "110", "183.33", "110 minutes prorates from the 2-hour type"],
        [0, "20", "0.00", "20 minutes is the free intro call"],
    ]) {
        const page = load();
        page.service.selectedIndex = index;
        page.row.rate.value = "1";
        page.row.duration.value = minutes;
        page.change(page.row.duration);
        check(`duration edit: ${name}`, page.row.rate.value === rate);
    }
    for (const [index, minutes, name] of [[5, "120", "a length the type has keeps its fee"], [4, "100", "a group type keeps its fee"], [2, "30", "a cancellation keeps its fee"], [0, "", "an empty duration changes nothing"]]) {
        const page = load();
        page.service.selectedIndex = index;
        page.row.rate.value = "1";
        page.row.duration.value = minutes;
        page.change(page.row.duration);
        check(`duration edit: ${name}`, page.row.rate.value === "1");
    }
})();

(function () {
    const page = load();
    page.service.selectedIndex = 1;
    page.clientSelect.value = "";
    page.change(page.service);
    check("without a client the duration is set but the rate is left alone", page.row.duration.value === "90" && page.row.rate.value === "");
})();

(function () {
    const page = load({ invoiceDate: "2026-02-01" });
    page.change(page.sessionDates[1]);
    check("a draft's invoice date follows the latest session date", page.invoiceDateField.value === "2026-03-09");
    const issued = load({ status: "sent", invoiceDate: "2026-02-01" });
    issued.change(issued.sessionDates[1]);
    check("an issued invoice keeps its date", issued.invoiceDateField.value === "2026-02-01");
    check("an empty invoice date defaults to today", load().invoiceDateField.value === new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" }));
    // 00:30 in Berlin on 1 July is still 30 June in UTC: "today" is Berlin's.
    class JustAfterBerlinMidnight extends Date {
        constructor(...args) { super(...(args.length ? args : ["2026-06-30T22:30:00Z"])); }
    }
    check("today is the Berlin date, not the UTC one", load({ DateImpl: JustAfterBerlinMidnight }).invoiceDateField.value === "2026-07-01");
})();

(function () {
    const page = load({ mode: "edit" });
    const item = { classList: classList() };
    const box = field("items-0-DELETE", { type: "checkbox", checked: true, closest: () => item, matches: () => false });
    page.change(box);
    check("edit: ticking delete marks the row", item.classList.has("deleted"));
    box.checked = false;
    page.change(box);
    check("edit: unticking clears the mark", !item.classList.has("deleted"));
})();

(function () {
    // add-item: a template row with TOTAL_FORMS 2, cloned into a fresh row
    const fields = [field("items-0-duration"), field("items-0-note", { value: "x" }), field("items-0-DELETE", { type: "checkbox", checked: true })];
    const strong = { textContent: "" };
    const clone = { html: "", classList: classList(), attrs: {}, removedLabel: false };
    Object.defineProperty(clone, "innerHTML", { get() { return this.html; }, set(v) { this.html = v; } });
    clone.html = 'name="items-1-note"';
    clone.setAttribute = (k, v) => (clone.attrs[k] = v);
    clone.querySelectorAll = () => fields;
    clone.querySelector = (sel) => (sel === "strong" ? strong : sel === ".delete-label" ? { remove: () => (clone.removedLabel = true) } : null);
    const template = { cloneNode: () => clone };
    const totalForms = { value: "2" };
    const container = { appended: null, querySelector: () => template, appendChild(n) { this.appended = n; } };
    const page = load({ mode: "edit" });
    // reload with a document that knows the container
    const sourceDocument = {
        addEventListener() {},
        getElementById: (id) => ({ "add-item": page.addButton, id_client: page.clientSelect, "client-rates-data": { textContent: "{}" }, "items-container": container })[id] || null,
        querySelector: (sel) => (sel === "#id_items-TOTAL_FORMS" ? totalForms : null),
        querySelectorAll: () => [],
    };
    vm.runInNewContext(SOURCE, { document: sourceDocument, console, Event: class {}, Date, Array, RegExp, parseInt, JSON });
    page.addButton.listeners.click();
    check("add item renumbers the clone's fields", clone.html === 'name="items-2-note"');
    check("add item clears values and resets the duration to 60", fields[1].value === "" && fields[0].value === "60" && fields[2].checked === false);
    check("add item labels it with the next number", strong.textContent === "Item 3");
    check("edit: the clone has no delete label and is appended", clone.removedLabel && container.appended === clone);
    check("add item bumps TOTAL_FORMS", totalForms.value === 3);
})();

(function () {
    // add-item on a priced form: the 60-minute individual type, found by its data
    // rather than a "60" in its label, sets the new row's duration and rate
    const options = [type("Block of 60 (group)", 60, "rate_60", "true"), type("90-Min session", 90, "rate_90"), type("Einzelstunde", 60, "rate_60")];
    const service = select(options, 0);
    const rate = field("rate");
    const duration = field("items-1-duration");
    const clone = { classList: classList(), innerHTML: "" };
    clone.querySelectorAll = () => [duration];
    clone.querySelector = (sel) => ({ strong: {}, "[data-item-service]": service, 'select[name*="service_type"]': service, "[data-item-rate]": rate, 'input[name*="duration"]': duration })[sel] || null;
    service.closest = () => clone;
    const container = { querySelector: () => ({ cloneNode: () => clone }), appendChild() {} };
    const page = load({ mode: "edit" });
    const addDocument = {
        addEventListener() {},
        getElementById: (id) => ({ "add-item": page.addButton, id_client: page.clientSelect, "client-rates-data": { textContent: JSON.stringify(RATES) }, "items-container": container })[id] || null,
        querySelector: (sel) => (sel === "#id_items-TOTAL_FORMS" ? { value: "1" } : null),
        querySelectorAll: () => [],
    };
    vm.runInNewContext(SOURCE, { document: addDocument, console, Event: class {}, Date, Array, RegExp, parseInt, JSON });
    page.addButton.listeners.click();
    check("add item picks the 60-minute individual type", service.selectedIndex === 2);
    check("add item prices the row by that type", duration.value === "60" && rate.value === "100.00");
})();

(async function () {
    // The suggested number starts with the client's code, so it has to follow the client
    const answer = (number) => ({ ok: true, status: 200, json: async () => ({ suggested_number: number }) });
    const settle = () => new Promise(setImmediate);
    const NEXT = { "/next/?client=1": "XX-1-5", "/next/?client=2": "YY-2-8" };
    const byClient = (url) => Promise.resolve(answer(NEXT[url]));
    const pick = (page, clientId) => {
        page.clientSelect.value = clientId;
        page.clientSelect.listeners.change();
    };

    let page = load({ fetch: byClient });
    await settle();
    check("a picked client fills in its next number", page.invoiceNumber.value === "XX-1-5");
    pick(page, "2");
    await settle();
    check("another client replaces the suggested number", page.invoiceNumber.value === "YY-2-8");
    pick(page, "");
    check("no client, no suggested number", page.invoiceNumber.value === "");

    page = load({ fetch: byClient });
    await settle();
    page.invoiceNumber.value = "2026-7";
    pick(page, "2");
    await settle();
    check("a number typed by hand is kept", page.invoiceNumber.value === "2026-7");

    page = load({ fetch: byClient, number: "XX-1-5" });
    await settle();
    check("a number the server filled in stays on load", page.invoiceNumber.value === "XX-1-5");
    pick(page, "2");
    await settle();
    check("and follows a changed client", page.invoiceNumber.value === "YY-2-8");

    const waiting = {};
    page = load({ fetch: (url) => new Promise((resolve) => (waiting[url] = resolve)) });
    pick(page, "2");
    waiting["/next/?client=1"](answer("XX-1-5"));
    await settle();
    check("a late answer for the previous client is dropped", page.invoiceNumber.value === "");
    waiting["/next/?client=2"](answer("YY-2-8"));
    await settle();
    check("the picked client's answer is used", page.invoiceNumber.value === "YY-2-8");

    done();
})();
