/**
 * Tests for toast.js — MPToast.show, showAfterReload and the pending toast.
 * Run with: node toast.test.js
 *
 * Loads the real source into a vm context with a stub document, timers and
 * sessionStorage (plain `node <file>`, see dev.py cmd_test_js).
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "toast.js"), "utf8");

let failures = 0;
function check(name, condition) {
    if (condition) {
        console.log(`  ok   ${name}`);
    } else {
        failures += 1;
        console.log(`  FAIL ${name}`);
    }
}

class FakeNode {
    constructor(tagName) {
        this.tagName = tagName;
        this.children = [];
        this.attributes = {};
        this.className = "";
        this.textContent = "";
        this.removed = false;
    }
    appendChild(child) {
        this.children.push(child);
        return child;
    }
    append(...nodes) {
        this.children.push(...nodes);
    }
    setAttribute(name, value) {
        this.attributes[name] = value;
    }
    remove() {
        this.removed = true;
    }
}

function load({ stored = null, storage = true } = {}) {
    const body = new FakeNode("body");
    const timers = [];
    const store = new Map(stored === null ? [] : [["mp-toast-after-reload", stored]]);
    const sessionStorage = storage
        ? {
              getItem: (k) => (store.has(k) ? store.get(k) : null),
              setItem: (k, v) => store.set(k, v),
              removeItem: (k) => store.delete(k),
          }
        : {
              getItem: () => {
                  throw new Error("denied");
              },
              setItem: () => {
                  throw new Error("denied");
              },
              removeItem: () => {},
          };
    const sandbox = {
        document: {
            body,
            querySelector: (selector) =>
                selector === ".toast-stack" ? body.children.find((c) => c.className === "toast-stack") || null : null,
            createElement: (tag) => new FakeNode(tag),
        },
        setTimeout: (fn, ms) => timers.push({ fn, ms }),
        sessionStorage,
        JSON,
    };
    vm.createContext(sandbox);
    vm.runInContext(SOURCE, sandbox);
    const stack = () => body.children.find((c) => c.className === "toast-stack");
    return { sandbox, body, timers, store, stack };
}

console.log("toast.js");

{
    const page = load();
    const toast = page.sandbox.MPToast.show("Saved <b>");
    check("one stack in the body holds the toast", page.body.children.length === 1 && page.stack().children[0] === toast);
    check("a success toast by default, announced politely", toast.className === "alert-box success" && toast.attributes.role === "status");
    check("the text goes in as textContent", toast.children[0].tagName === "strong" && toast.children[0].textContent === "Saved <b>");
    check("it goes after 4 s", page.timers[0].ms === 4000 && (page.timers[0].fn(), toast.removed));

    page.sandbox.MPToast.show("Second");
    check("a second toast joins the same stack", page.body.children.length === 1 && page.stack().children.length === 2);
}
{
    const page = load();
    const toast = page.sandbox.MPToast.show("Failed", { kind: "error", lines: ["one", "two"] });
    check("an error is announced as an alert", toast.className === "alert-box error" && toast.attributes.role === "alert");
    check("errors stay 8 s", page.timers[0].ms === 8000);
    const smalls = toast.children.filter((c) => c.tagName === "small").map((c) => c.textContent);
    check("extra lines follow the heading, each on its own line", smalls.join("|") === "one|two" && toast.children.filter((c) => c.tagName === "br").length === 2);
    page.sandbox.MPToast.show("Custom", { duration: 1234 });
    check("a duration can be given", page.timers[1].ms === 1234);
}
{
    const page = load();
    page.sandbox.MPToast.showAfterReload("Imported", { kind: "warning", lines: ["1 skipped"] });
    check("showAfterReload shows nothing yet", page.body.children.length === 0);
    const next = load({ stored: page.store.get("mp-toast-after-reload") });
    const toast = next.stack() && next.stack().children[0];
    check("the next page load shows it", toast && toast.className === "alert-box warning" && toast.children[0].textContent === "Imported");
    check("and only once", !next.store.has("mp-toast-after-reload"));
}
{
    const page = load({ storage: false });
    page.sandbox.MPToast.showAfterReload("Imported");
    check("without storage the toast shows at once", page.stack().children[0].children[0].textContent === "Imported");
}
{
    const page = load({ stored: "{not json" });
    check("an unreadable stored toast is dropped", page.body.children.length === 0 && !page.store.has("mp-toast-after-reload"));
}

if (failures > 0) {
    console.log(`\n${failures} check(s) failed`);
    process.exit(1);
}
console.log("\nAll checks passed");
