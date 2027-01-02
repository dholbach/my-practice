/**
 * Invoice detail page: change the invoice status from the dropdown without a
 * reload, then update the badge and the "Paid on" date and show a toast
 * (MPToast, toast.js); a refused change shows the server's reason instead. The history
 * below is not updated, so it says that a reload shows the change.
 *
 * The update URL and the texts come from data-* attributes on this file's own
 * <script> tag (see invoice_detail.html), so the strings stay inside the template
 * surface the i18n coverage guardrail scans. The status goes out through
 * MPHttp.postForm (post_json.js), which adds the CSRF token; the view reads a
 * form-encoded POST.
 */

(function () {
    "use strict";

    const tag = document.getElementById("invoice-detail-js");
    const select = document.getElementById("status-select");
    if (!tag || !select) return;
    const text = tag.dataset;

    function showPaidDate(paidDate) {
        const value = document.getElementById("paid-date-value");
        if (!value) return;
        if (paidDate) {
            value.textContent = paidDate;
        } else {
            const dash = document.createElement("span");
            dash.className = "text-muted";
            dash.textContent = "-";
            value.replaceChildren(dash);
        }
    }

    select.addEventListener("change", async function () {
        const newStatus = this.value;
        if (!newStatus) return;

        let data;
        try {
            const response = await MPHttp.postForm(text.updateUrl, { status: newStatus });
            data = await MPHttp.readJson(response);
        } catch (error) {
            // A refused change ("An invoice cannot go from … to …", a payment
            // dated before the invoice) comes with the server's own message.
            MPToast.show(error.serverMessage || text.error, { kind: "error" });
            this.value = "";
            return;
        }

        const badge = document.getElementById("status-badge");
        badge.className = `status-badge ${data.status}`;
        badge.textContent = data.display;
        this.value = "";
        showPaidDate(data.paid_date);
        const stale = document.getElementById("history-stale");
        if (stale) stale.hidden = false;
        // Hidden on a draft, which is deleted instead; nothing goes back to draft.
        const cancelled = select.querySelector('option[value="cancelled"]');
        if (cancelled) cancelled.hidden = cancelled.disabled = false;
        MPToast.show(`${text.statusChanged} ${data.display}`);
    });
})();
