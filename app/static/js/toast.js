/* Short-lived messages in the top-right corner: MPToast.
 *
 *   MPToast.show(text)                                  a success toast
 *   MPToast.show(text, { kind: "error" })               "success", "error" or "warning"
 *   MPToast.show(text, { lines: ["…"], duration: ms })  extra lines under the heading
 *   MPToast.showAfterReload(text, options)              shown once the page has reloaded
 *
 * Use it instead of alert(), which blocks the page and can't be styled. Text is
 * set with textContent, so a message may carry calendar titles or server text.
 * Errors stay twice as long as successes and are announced (role="alert").
 * The look lives in tailwind.css (.toast-stack); the toast is an .alert-box.
 *
 * base.html loads this with post_json.js, after the page scripts, so call it
 * from handlers, not while a page script is loading.
 */
(function (root) {
    "use strict";

    const STORAGE_KEY = "mp-toast-after-reload";

    function stack() {
        let el = document.querySelector(".toast-stack");
        if (!el) {
            el = document.createElement("div");
            el.className = "toast-stack";
            document.body.appendChild(el);
        }
        return el;
    }

    function show(text, options) {
        const opts = options || {};
        const kind = opts.kind || "success";
        const lines = opts.lines || [];
        const toast = document.createElement("div");
        toast.className = `alert-box ${kind}`;
        toast.setAttribute("role", kind === "error" ? "alert" : "status");
        const heading = document.createElement("strong");
        heading.textContent = text;
        toast.appendChild(heading);
        lines.forEach((line) => {
            const small = document.createElement("small");
            small.textContent = line;
            toast.append(document.createElement("br"), small);
        });
        stack().appendChild(toast);
        const duration = opts.duration || (kind === "success" ? 4000 : 8000);
        setTimeout(() => toast.remove(), duration);
        return toast;
    }

    function showAfterReload(text, options) {
        try {
            sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ text, options: options || {} }));
        } catch (e) {
            // Storage off (private mode, quota): show it now rather than lose it
            show(text, options);
        }
    }

    function showPending() {
        let pending = null;
        try {
            pending = sessionStorage.getItem(STORAGE_KEY);
            sessionStorage.removeItem(STORAGE_KEY);
        } catch (e) {
            return;
        }
        if (!pending) return;
        try {
            const saved = JSON.parse(pending);
            show(saved.text, saved.options);
        } catch (e) {
            // A stored value this version can't read: drop it
        }
    }

    root.MPToast = { show, showAfterReload, showPending };
    showPending();
})(typeof window !== "undefined" ? window : globalThis);
