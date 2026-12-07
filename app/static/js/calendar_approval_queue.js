/**
 * Calendar approval queue: skip duplicates, skip one event, import a group.
 *
 * Translated strings, URLs and the per-event skip URL come from data-* attributes
 * on this file's own <script> tag and on the skip buttons (see
 * calendar_approval_queue.html), so the strings stay inside the template surface
 * the i18n coverage guardrail scans. Requests go through MPHttp.postJson (post_json.js);
 * messages are toasts (MPToast, toast.js).
 */

(function () {
    "use strict";

    const tag = document.getElementById("calendar-approval-queue-js");
    if (!tag) return;
    const text = tag.dataset;

    function wireSkipDuplicates() {
        const button = document.getElementById("skip-duplicates-btn");
        if (!button) return;
        button.addEventListener("click", async function () {
            const label = this.textContent;
            const restore = () => {
                this.disabled = false;
                this.textContent = label;
            };
            this.disabled = true;
            this.textContent = text.skipping;
            try {
                const data = await MPHttp.readJson(await MPHttp.postJson(text.skipDuplicatesUrl));
                if (data.success) {
                    location.reload();
                } else {
                    MPToast.show(data.error || text.skipError, { kind: "error" });
                    restore();
                }
            } catch (e) {
                MPToast.show(e.serverMessage || (e.status ? text.skipError : text.networkError), {
                    kind: "error",
                });
                restore();
            }
        });
    }

    // Each group's "select all" checkbox carries class select-all-<n> and toggles
    // the event checkboxes of that group.
    function wireSelectAll() {
        document.querySelectorAll('[class^="select-all-"]').forEach((selectAll) => {
            const suffix = selectAll.className.split("-").pop();
            selectAll.addEventListener("change", function () {
                document.querySelectorAll(`.event-checkbox-group-${suffix}`).forEach((cb) => {
                    cb.checked = this.checked;
                });
            });
        });
    }

    function wireSkipEvent() {
        document.querySelectorAll(".skip-event-btn").forEach((button) => {
            button.addEventListener("click", async function () {
                const row = document.querySelector(`tr[data-event-id="${this.dataset.eventId}"]`);
                try {
                    const res = await MPHttp.postJson(this.dataset.skipUrl);
                    if (!res.ok) {
                        // Refused (gone already, another practice's): say so, keep the row
                        MPToast.show(text.skipEventError, { kind: "error" });
                        return;
                    }
                    row.style.opacity = "0.35";
                    row.style.transition = "opacity 0.3s";
                    setTimeout(() => row.remove(), 350);
                } catch (e) {
                    MPToast.show(text.skipEventError, { kind: "error" });
                }
            });
        });
    }

    // The summary in the error texts comes from the calendar: use textContent only.
    function showImportToast(data) {
        const importedLabel = data.created === 1 ? text.eventImported : text.eventsImported;
        const lines = data.skipped ? [`${data.skipped} ${text.skipped}`] : [];
        MPToast.show(`✅ ${data.created} ${importedLabel}`, {
            kind: data.errors.length ? "warning" : "success",
            lines: lines.concat(data.errors),
            duration: data.errors.length ? 10000 : 4000,
        });
    }

    function wireImportGroup() {
        document.querySelectorAll(".import-group-btn").forEach((button) => {
            button.addEventListener("click", async function () {
                const groupNum = this.dataset.group;
                const invoiceSelect = document.querySelector(
                    `.invoice-select-${this.dataset.client}-${this.dataset.month}`
                );
                const invoiceId = invoiceSelect?.value || null;

                const checked = document.querySelectorAll(
                    `.event-checkbox-group-${groupNum}:checked`
                );
                if (checked.length === 0) {
                    MPToast.show(text.selectOne, { kind: "warning" });
                    return;
                }

                const body = { event_ids: Array.from(checked).map((cb) => parseInt(cb.value)) };
                if (invoiceId === "new") {
                    body.invoice_id = "new";
                } else if (invoiceId) {
                    body.invoice_id = parseInt(invoiceId);
                }

                const label = this.textContent;
                const restore = () => {
                    this.disabled = false;
                    this.textContent = label;
                };
                this.disabled = true;
                this.textContent = text.importing;

                try {
                    const data = await MPHttp.readJson(await MPHttp.postJson(text.importUrl, body));
                    if (!data.success) {
                        MPToast.show(`${text.error}: ${data.error || text.unknownError}`, {
                            kind: "error",
                        });
                        restore();
                        return;
                    }
                    // Remove only the rows that were imported; failed ones stay for a retry or skip
                    data.imported_ids.forEach((id) => {
                        const row = document.querySelector(`tr[data-event-id="${id}"]`);
                        if (row) row.remove();
                    });
                    const groupEl = document.getElementById(`group-${groupNum}`);
                    if (groupEl.querySelectorAll("tbody tr").length === 0) groupEl.remove();
                    showImportToast(data);
                    if (data.errors.length) restore();
                } catch (e) {
                    const message = e.serverMessage
                        ? `${text.error}: ${e.serverMessage}`
                        : text.importNetworkError;
                    MPToast.show(message, { kind: "error" });
                    restore();
                }
            });
        });
    }

    wireSkipDuplicates();
    wireSelectAll();
    wireSkipEvent();
    wireImportGroup();
})();
