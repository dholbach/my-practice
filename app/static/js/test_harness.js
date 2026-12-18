/**
 * The runner and assertions for the *.test.js suites (not a test itself).
 *
 *   check(name, condition)            one named condition
 *   test(name, fn)                    runs fn; a throw (or a rejection, if fn is
 *                                     async) fails it. Returns a promise: await it
 *                                     in a suite with async tests, so they run in order
 *   assert(condition, message)        the assertions throw, for use inside test()
 *   assertEqual(actual, expected, label)       ===
 *   assertDeepEqual(actual, expected, label)   same JSON
 *   assertContains(haystack, needle, label)    String(haystack) includes needle
 *   done()                            prints the summary and exits; call it last
 *
 * A suite counts as failed until done() runs: an awaited promise that never
 * settles would otherwise let node exit 0 with the remaining checks skipped.
 */

let failures = 0;
process.exitCode = 1;

function report(name, error) {
    if (error) {
        failures += 1;
        console.log(`  FAIL ${name}\n       ${error && error.message ? error.message : error}`);
    } else {
        console.log(`  ok   ${name}`);
    }
}

function check(name, condition) {
    report(name, condition ? null : new Error("condition was false"));
}

function test(name, fn) {
    let result;
    try {
        result = fn();
    } catch (error) {
        report(name, error);
        return Promise.resolve();
    }
    if (result && typeof result.then === "function") {
        return result.then(
            () => report(name, null),
            (error) => report(name, error || new Error("rejected"))
        );
    }
    report(name, null);
    return Promise.resolve();
}

/** A value for a failure message; fake DOM nodes have cycles JSON can't print. */
function show(value) {
    try {
        const text = JSON.stringify(value);
        return text === undefined ? String(value) : text;
    } catch {
        if (value && value.tagName) return `<${String(value.tagName).toLowerCase()}#${value.id || "?"}>`;
        return String(value);
    }
}

function assert(condition, message) {
    if (!condition) throw new Error(message);
}

function assertEqual(actual, expected, label) {
    if (actual !== expected) {
        throw new Error(`${label}: expected ${show(expected)}, got ${show(actual)}`);
    }
}

function assertDeepEqual(actual, expected, label) {
    const a = JSON.stringify(actual);
    const e = JSON.stringify(expected);
    if (a !== e) throw new Error(`${label}: expected ${e}, got ${a}`);
}

function assertContains(haystack, needle, label) {
    if (!String(haystack).includes(needle)) {
        throw new Error(`${label}: expected to contain ${show(needle)}, got ${show(String(haystack))}`);
    }
}

function done() {
    console.log(failures ? `\n${failures} check(s) failed` : "\nAll checks passed");
    process.exit(failures ? 1 : 0);
}

module.exports = {
    check,
    test,
    assert,
    assertEqual,
    assertDeepEqual,
    assertContains,
    done,
};
