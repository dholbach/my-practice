/**
 * Tests for time_off_notice_form.js — the select-all checkbox over the recipients
 * and the live preview beside each message field.
 * Run with: node time_off_notice_form.test.js
 *
 * The script is a browser IIFE that wires itself on load, so each test builds a
 * throwaway DOM stub and loads the real source via `vm` (plain `node <file>`,
 * see dev.py cmd_test_js).
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { check, done } = require("./test_harness.js");

const SOURCE = fs.readFileSync(path.join(__dirname, "time_off_notice_form.js"), "utf8");
const POST_JSON = fs.readFileSync(path.join(__dirname, "post_json.js"), "utf8");


function checkbox(checked) {
    const node = { checked, _listeners: {} };
    node.addEventListener = (type, fn) => (node._listeners[type] = fn);
    node.change = () => node._listeners.change.call(node);
    return node;
}

function element(extra = {}) {
    return Object.assign({ value: "", textContent: "", children: [], _listeners: {} }, extra, {
        addEventListener(type, fn) { this._listeners[type] = fn; },
        appendChild(child) { this.children.push(child); },
        replaceChildren() { this.children = []; },
    });
}

function load({ withSelectAll = true, states = [true, true, true], answer, failing = false } = {}) {
    const selectAll = withSelectAll ? checkbox(true) : null;
    const boxes = states.map((checked, i) => Object.assign(checkbox(checked), { value: String(i + 1) }));
    const parts = { "[data-preview-warning]": element({ hidden: true }), "[data-preview-heading]": element(), "[data-preview-subject]": element(), "[data-preview-body]": element() };
    const preview = {
        dataset: { language: "de", url: "/preview/", subjectField: "id_subject_de", bodyField: "id_body_de", error: "no preview" },
        querySelector: (selector) => parts[selector],
    };
    const form = element();
    const sendButton = element({ disabled: false });
    const fields = { "time-off-notice-form": form, "send-notice": sendButton, id_subject_de: element({ value: "Closed" }), id_body_de: element({ value: "{salutation}, hi" }) };
    const requests = [];
    const timers = [];
    let onReady = null;
    const document = {
        addEventListener: (type, fn) => { if (type === "DOMContentLoaded") onReady = fn; },
        body: { dataset: { csrfToken: "tok" } },
        getElementById: (id) => (id === "recipients-select-all" ? selectAll : fields[id] || null),
        createElement: () => element(),
        createTextNode: (text) => ({ text }),
        querySelectorAll: (selector) => {
            if (selector === "[data-notice-preview]") return [preview];
            if (selector !== ".recipient-checkbox") throw new Error(`unhandled: ${selector}`);
            return boxes;
        },
    };
    const reply = answer || { success: true, heading: "Preview for DE", subject: "Closed", parts: [{ text: "Anna", sensitive: true }, { text: ", hi", sensitive: false }] };
    const sandbox = {
        document, Array, URLSearchParams, Promise,
        fetch: (url, init) => {
            requests.push({ url, body: String(init.body) });
            if (failing) return Promise.reject(new Error("offline"));
            return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(reply) });
        },
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        clearTimeout: () => {},
    };
    // In a browser the window is the global object, and post_json.js hangs MPHttp on it.
    const onWindow = {};
    sandbox.window = sandbox;
    sandbox.addEventListener = (type, fn) => (onWindow[type] = fn);
    vm.createContext(sandbox);
    // The page's real order: this script first, post_json.js (MPHttp) after it, then the document is ready.
    vm.runInContext(SOURCE, sandbox);
    vm.runInContext(POST_JSON, sandbox);
    if (onReady) onReady();
    const settle = () => new Promise((r) => setImmediate(r));
    return { selectAll, boxes, parts, fields, requests, timers, settle, form, sendButton, onWindow };
}
{
    const { form, sendButton, onWindow } = load();
    form._listeners.submit();
    check("sending switches the button off", sendButton.disabled === true);
    onWindow.pageshow();
    check("coming back to the page switches it on again", sendButton.disabled === false);
}
{
    const { selectAll, boxes } = load();
    selectAll.checked = false;
    selectAll.change();
    check("select-all off unticks every recipient", boxes.every((b) => !b.checked));
    selectAll.checked = true;
    selectAll.change();
    check("select-all on ticks every recipient", boxes.every((b) => b.checked));
}
{
    const { selectAll, boxes } = load();
    boxes[1].checked = false;
    boxes[1].change();
    check("unticking a recipient unticks select-all", selectAll.checked === false);
    boxes[1].checked = true;
    boxes[1].change();
    check("ticking the last one ticks select-all again", selectAll.checked === true);
}
{
    const { boxes } = load({ withSelectAll: false });
    boxes[0].checked = false;
    boxes[0].change();
    check("works without a select-all checkbox", boxes[0].checked === false && boxes[1].checked === true);
}

(async function () {
    let page = load();
    await page.settle();
    check("the preview is requested once on load, with text, language and ticked recipients",
        page.requests.length === 1 && page.requests[0].url === "/preview/" &&
        page.requests[0].body.includes("language=de") && page.requests[0].body.includes("recipients=1&recipients=2&recipients=3"));
    check("the answer fills heading and subject", page.parts["[data-preview-heading]"].textContent === "Preview for DE" && page.parts["[data-preview-subject]"].textContent === "Closed");
    const body = page.parts["[data-preview-body]"].children;
    check("the salutation sits in a sensitive-data span, the rest is plain text", body[0].className === "sensitive-data" && body[0].textContent === "Anna" && body[1].text === ", hi");

    check("no warning means the warning line stays hidden", page.parts["[data-preview-warning]"].hidden === true);
    page.fields.id_body_de._listeners.input();
    check("typing waits for the debounce before asking again", page.requests.length === 1 && page.timers.length === 1);
    page.timers[0]();
    await page.settle();
    check("then asks again with the new text", page.requests.length === 2);

    page.boxes[1].checked = false;
    page.boxes[1]._listeners.change.call(page.boxes[1]);
    page.timers[page.timers.length - 1]();
    await page.settle();
    check("unticking a recipient refreshes the preview without them", page.requests[2].body.includes("recipients=1&recipients=3") && !page.requests[2].body.includes("recipients=2"));

    page = load({ answer: { success: true, heading: "h", warning: "generic!", subject: "s", parts: [] } });
    await page.settle();
    check("a warning is shown in its own line", page.parts["[data-preview-warning]"].hidden === false && page.parts["[data-preview-warning]"].textContent === "generic!");

    page = load({ failing: true });
    await page.settle();
    check("a failed request shows the error text instead", page.parts["[data-preview-body]"].textContent === "no preview");
    done();
})();
