/**
 * check() and done() for the *.test.js suites (not a test itself).
 *
 * A suite counts as failed until done() runs: an awaited promise that never
 * settles would otherwise let node exit 0 with the remaining checks skipped.
 */

let failures = 0;
process.exitCode = 1;

function check(name, condition) {
    if (condition) {
        console.log(`  ok   ${name}`);
    } else {
        failures += 1;
        console.log(`  FAIL ${name}`);
    }
}

function done() {
    console.log(failures ? `\n${failures} check(s) failed` : "\nAll checks passed");
    process.exit(failures ? 1 : 0);
}

module.exports = { check, done };
