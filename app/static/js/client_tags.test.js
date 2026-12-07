/**
 * Tests for client_tags.js — adding and removing client tags.
 * Run with: node client_tags.test.js
 *
 * DOM stub plus the real source via `vm`; fetch is stubbed. Pinned: the request
 * URLs, bodies and CSRF header, the reload on success, the removed tag, and the
 * error texts coming from the container's data attributes.
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "client_tags.js"), "utf8");
const POST_JSON = fs.readFileSync(path.join(__dirname, "post_json.js"), "utf8");

let failures = 0;
function check(name, condition) {
    if (condition) {
        console.log(`  ok   ${name}`);
    } else {
        failures += 1;
        console.log(`  FAIL ${name}`);
    }
}

function element(dataset = {}) {
    return { dataset, listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }, classList: { toggle() {}, contains: () => false, remove() {} } };
}

async function load({ response = { success: true }, status = 200 } = {}) {
    const container = element({ clientId: "7", addError: "add failed", removeError: "remove failed" });
    const removeButton = element({ tagId: "3" });
    removed = false;
    removeButton.closest = () => ({ remove: () => (removed = true) });
    const item = element({ tagId: "5" });
    const addButton = element();
    const dropdown = element();
    dropdown.querySelector = () => addButton;
    dropdown.querySelectorAll = () => [item];
    container.querySelectorAll = () => [removeButton];
    const requests = [];
    const toasts = [];
    let reloaded = false;
    const context = {
        document: {
            body: { dataset: { csrfToken: "body-token" } },
            getElementById: (id) => (id === "tagDropdown7" ? dropdown : null),
            querySelector: () => null,
            querySelectorAll: () => [container],
        },
        fetch: (url, init) => { requests.push({ url, init }); return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(response) }); },
        MPToast: { show: (m, o) => toasts.push(`${(o || {}).kind}: ${m}`) },
        location: { reload: () => (reloaded = true) },
        console, parseInt, setTimeout, URLSearchParams,
    };
    vm.createContext(context);
    vm.runInContext(POST_JSON, context);
    vm.runInContext(SOURCE, context);
    const settle = () => new Promise((r) => setImmediate(r));
    return { item, removeButton, requests, toasts, settle, reloaded: () => reloaded, removed: () => removed };
}
let removed = false;

console.log("client_tags.js");

(async function () {
    let page = await load();
    page.item.listeners.click();
    await page.settle();
    check("adding posts the tag id with the CSRF header", page.requests[0].url === "/api/clients/7/tags/add/" && String(page.requests[0].init.body) === "tag_id=5" && page.requests[0].init.headers["X-CSRFToken"] === "body-token");
    check("a successful add reloads the page", page.reloaded());

    page = await load({ response: { success: false } });
    page.item.listeners.click();
    await page.settle();
    check("a failed add shows the add error", page.toasts[0] === "error: add failed" && !page.reloaded());

    page = await load();
    page.removeButton.listeners.click();
    await page.settle();
    check("removing posts to the remove URL", page.requests[0].url === "/api/clients/7/tags/3/remove/" && page.requests[0].init.headers["X-CSRFToken"] === "body-token");
    check("a successful remove drops the tag", page.removed());

    page = await load({ response: { success: false } });
    page.removeButton.listeners.click();
    await page.settle();
    check("a failed remove shows the remove error", page.toasts[0] === "error: remove failed");

    page = await load({ response: { success: false, error: "Tag already assigned" }, status: 400 });
    page.item.listeners.click();
    await page.settle();
    check("a refusal with a message shows the server's message", page.toasts[0] === "error: Tag already assigned" && !page.reloaded());
    process.exit(failures ? 1 : 0);
})();
