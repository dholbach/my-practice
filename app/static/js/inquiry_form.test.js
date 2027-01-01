/**
 * Tests for inquiry_form.js — status date stamping and client-code suggestions
 * on the inquiry form. Run with: node inquiry_form.test.js
 *
 * The script is a browser IIFE that wires itself on load: a throwaway DOM stub,
 * a stand-in MPCodeSuggestions that records its calls, and fake timers, with the
 * real source loaded via `vm` (plain `node <file>`, see dev.py cmd_test_js).
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { check, done } = require("./test_harness.js");

const SOURCE = fs.readFileSync(path.join(__dirname, "inquiry_form.js"), "utf8");


class FakeNode {
    constructor(value = "") {
        this.value = value;
        this.dataset = {};
        this._listeners = {};
        this.children = [1];
    }
    addEventListener(type, fn) {
        this._listeners[type] = fn;
    }
    replaceChildren() {
        this.children = [];
    }
}

function load({ withStrip = true, answer = () => Promise.resolve(["AB-1"]) } = {}) {
    const ids = {
        "inquiry-form-js": Object.assign(new FakeNode(), { dataset: { suggestUrl: "/suggest/", label: "Available codes:" } }),
        id_status: new FakeNode(),
        id_contacted_date: new FakeNode(),
        id_intro_date: new FakeNode(),
        id_decision_date: new FakeNode("2026-01-02"),
        id_full_name: new FakeNode(),
    };
    if (withStrip) ids["inquiry-code-suggestions"] = new FakeNode();
    const timers = [];
    const loads = [];
    const renders = [];
    const sandbox = {
        document: { getElementById: (id) => ids[id] || null },
        setTimeout: (fn, ms) => timers.push({ fn, ms }) && timers.length,
        clearTimeout: (n) => {
            if (n) timers[n - 1].cancelled = true;
        },
        Date,
        MPCodeSuggestions: {
            load: (url, name) => {
                loads.push({ url, name });
                return answer(name);
            },
            render: (strip, options) => renders.push(options),
            // Same shape as code_suggestions.js, on this sandbox's fake timers.
            debounce: (fn, ms) => {
                let timer = null;
                return (...args) => {
                    sandbox.clearTimeout(timer);
                    timer = sandbox.setTimeout(() => fn(...args), ms);
                };
            },
        },
    };
    vm.createContext(sandbox);
    vm.runInContext(SOURCE, sandbox);
    return { ids, timers, loads, renders };
}

(async () => {
    console.log("inquiry_form.js");
    const today = new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" });

    {
        const { ids } = load();
        ids.id_status.value = "contacted";
        ids.id_status._listeners.change.call(ids.id_status);
        check("a status stamps its date field with today", ids.id_contacted_date.value === today);
        ids.id_status.value = "declined";
        ids.id_status._listeners.change.call(ids.id_status);
        check("an already-filled date is kept", ids.id_decision_date.value === "2026-01-02");
        ids.id_status.value = "new";
        ids.id_status._listeners.change.call(ids.id_status);
        check("a status without a date field does nothing", ids.id_intro_date.value === "");
    }
    {
        const { ids, timers, loads, renders } = load();
        ids.id_full_name.value = "  Max Mustermann ";
        ids.id_full_name._listeners.input.call(ids.id_full_name);
        check("typing waits 400 ms before asking", timers.length === 1 && timers[0].ms === 400 && loads.length === 0);
        ids.id_full_name.value = "Max Mustermann";
        ids.id_full_name._listeners.input.call(ids.id_full_name);
        check("typing again cancels the earlier wait", timers[0].cancelled === true);
        timers[1].fn();
        await Promise.resolve();
        await Promise.resolve();
        check("it asks for the trimmed name at the configured URL", loads[0].url === "/suggest/" && loads[0].name === "Max Mustermann");
        check("it renders the codes with the label", renders[0].label === "Available codes:" && renders[0].codes[0] === "AB-1");
    }
    {
        const { ids, timers } = load();
        ids["inquiry-code-suggestions"].children = [1, 2];
        ids.id_full_name.value = "   ";
        ids.id_full_name._listeners.input.call(ids.id_full_name);
        check("an empty name clears the strip without asking", ids["inquiry-code-suggestions"].children.length === 0 && timers.length === 0);
    }
    {
        // Two names asked for, the older answer arrives last
        const answers = {};
        const { ids, timers, renders } = load({ answer: (name) => new Promise((resolve) => (answers[name] = resolve)) });
        for (const name of ["Max", "Max Mustermann"]) {
            ids.id_full_name.value = name;
            ids.id_full_name._listeners.input.call(ids.id_full_name);
            timers[timers.length - 1].fn();
        }
        answers["Max Mustermann"](["MM-1"]);
        await new Promise(setImmediate);
        answers.Max(["MX-1"]);
        await new Promise(setImmediate);
        check("a late answer for an older name is dropped", renders.length === 1 && renders[0].codes[0] === "MM-1");
    }
    {
        const { ids } = load({ withStrip: false });
        check("without a suggestion strip only the status dates are wired", !ids.id_full_name._listeners.input && !!ids.id_status._listeners.change);
    }

    done();
})();
