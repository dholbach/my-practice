/**
 * Time-off notice form: the "select all" checkbox over the recipient list, and the
 * live preview beside each message field.
 *
 * Ticking "select all" ticks every recipient; unticking any recipient unticks it,
 * and ticking the last unticked one ticks it again.
 *
 * Each [data-notice-preview] box shows the mail as one client would get it. The
 * server renders it from the unsaved text (so {salutation} and the like are real),
 * and the salutation, a client's name, comes back flagged so it can sit in a
 * .sensitive-data span for privacy mode. Only text nodes are created, never HTML.
 *
 * Sending takes a while, so the button is switched off meanwhile. That is only a hint:
 * the server sends each client the email once, however often the form arrives.
 */

(function () {
    "use strict";

    const selectAll = document.getElementById("recipients-select-all");
    const boxes = Array.from(document.querySelectorAll(".recipient-checkbox"));

    if (selectAll) {
        selectAll.addEventListener("change", function () {
            boxes.forEach((cb) => {
                cb.checked = selectAll.checked;
            });
            refreshAll();
        });
    }

    boxes.forEach((cb) => {
        cb.addEventListener("change", function () {
            if (selectAll) selectAll.checked = boxes.every((b) => b.checked);
            refreshAll();
        });
    });

    const form = document.getElementById("time-off-notice-form");
    const sendButton = document.getElementById("send-notice");
    if (form && sendButton) {
        form.addEventListener("submit", () => {
            sendButton.disabled = true;
        });
        // Coming back with the browser's back button restores the page as it was left.
        window.addEventListener("pageshow", () => {
            sendButton.disabled = false;
        });
    }

    const DEBOUNCE_MS = 400;
    const previews = Array.from(document.querySelectorAll("[data-notice-preview]"));

    function show(box, data) {
        box.querySelector("[data-preview-heading]").textContent = data.heading;
        const warning = box.querySelector("[data-preview-warning]");
        warning.textContent = data.warning;
        warning.hidden = !data.warning;
        box.querySelector("[data-preview-subject]").textContent = data.subject;
        const body = box.querySelector("[data-preview-body]");
        body.replaceChildren();
        data.parts.forEach((part) => {
            if (part.sensitive) {
                const span = document.createElement("span");
                span.className = "sensitive-data";
                span.textContent = part.text;
                body.appendChild(span);
            } else {
                body.appendChild(document.createTextNode(part.text));
            }
        });
    }

    function render(box) {
        const fields = new URLSearchParams();
        fields.set("language", box.dataset.language);
        fields.set("subject", document.getElementById(box.dataset.subjectField).value);
        fields.set("body", document.getElementById(box.dataset.bodyField).value);
        boxes.forEach((cb) => {
            if (cb.checked) fields.append("recipients", cb.value);
        });
        const requestId = (box.requestId = (box.requestId || 0) + 1);
        MPHttp.postForm(box.dataset.url, fields)
            .then(MPHttp.readJson)
            .then((data) => {
                // A slower, older answer must not overwrite a newer one.
                if (requestId === box.requestId) show(box, data);
            })
            .catch(() => {
                if (requestId !== box.requestId) return;
                box.querySelector("[data-preview-body]").textContent = box.dataset.error;
            });
    }

    function schedule(box) {
        clearTimeout(box.timer);
        box.timer = setTimeout(() => render(box), DEBOUNCE_MS);
    }

    function refreshAll() {
        previews.forEach(schedule);
    }

    previews.forEach((box) => {
        [box.dataset.subjectField, box.dataset.bodyField].forEach((id) => {
            document.getElementById(id).addEventListener("input", () => schedule(box));
        });
    });

    // post_json.js (MPHttp) loads after the page scripts, so the first render has to
    // wait for the document; handlers above only run later and can use it freely.
    document.addEventListener("DOMContentLoaded", () => previews.forEach(render));
})();
