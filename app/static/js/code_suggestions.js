/* Client-code suggestions: ask the server which codes are free for a name and
 * draw them as chips in a strip.
 *
 *   MPCodeSuggestions.load(url, name).then(function (codes) {
 *       MPCodeSuggestions.render(strip, { label: "Available codes:", codes: codes });
 *   });
 *
 * render() takes options.onPick (makes the chips clickable) and options.pickTitle
 * (their tooltip). load() resolves to no codes when the server can't answer: the
 * suggestions are a hint, never worth an error. debounce(fn, ms) returns a
 * function that runs fn once typing has paused for ms. Chips are built with DOM calls and textContent: the codes are
 * derived from a user-entered name. A page that uses this loads it before its own
 * script; the page's strings and URL come from data-* attributes on its tag.
 */
(function (root) {
    "use strict";

    function load(url, name) {
        return fetch(url + "?name=" + encodeURIComponent(name))
            .then(MPHttp.readJson)
            .then(function (data) {
                return data.suggestions || [];
            })
            .catch(function () {
                return [];
            });
    }

    function render(strip, options) {
        strip.replaceChildren();
        if (!options.codes.length) return;
        const label = document.createElement("span");
        label.className = "hint-label";
        label.textContent = options.label;
        strip.appendChild(label);
        options.codes.forEach(function (code) {
            const chip = document.createElement("span");
            chip.className = "code-chip";
            chip.textContent = code;
            if (options.onPick) {
                chip.classList.add("clickable");
                chip.title = options.pickTitle || "";
                chip.addEventListener("click", function () {
                    options.onPick(code);
                });
            }
            strip.appendChild(chip);
        });
    }

    function debounce(fn, ms) {
        let timer = null;
        return function () {
            const args = arguments;
            clearTimeout(timer);
            timer = setTimeout(function () {
                fn.apply(null, args);
            }, ms);
        };
    }

    root.MPCodeSuggestions = { load, render, debounce };
})(typeof window !== "undefined" ? window : globalThis);
