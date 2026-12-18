/**
 * Bank review page: live tally of selected invoice amounts.
 *
 * For each multi-invoice <select> in the manual-assignment forms,
 * shows the sum of selected invoices and highlights whether it matches
 * the transaction amount.
 *
 * Each <option> carries its invoice total as data-amount, a plain dot decimal
 * ("1090.00"), set by InvoiceAmountSelectMultiple in import_forms.py. The
 * visible label is for people only; parsing it broke the tally once already.
 */

(function () {
    "use strict";

    /* Translated strings come from data-* attributes on this file's own <script>
       tag (see bank_review.html), so they stay inside the template surface the
       i18n coverage guardrail actually scans. Looked up lazily: the script runs
       before DOMContentLoaded, and document.currentScript is null by the time
       the tally callbacks fire. */
    function i18n() {
        const tag = document.getElementById("bank-review-js");
        return tag ? tag.dataset : {};
    }

    function optionAmount(option) {
        const raw = option.dataset.amount;
        return raw === undefined ? NaN : parseFloat(raw);
    }

    function formatAmount(value) {
        // Simple German-style: 1234.56 → "1.234,56"
        return value
            .toFixed(2)
            .replace(".", ",")
            .replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    }

    function updateTally(select, tally, transactionAmount) {
        const selected = Array.from(select.selectedOptions);

        if (selected.length === 0) {
            tally.hidden = true;
            return;
        }

        let total = 0;
        let parseError = false;
        selected.forEach(function (opt) {
            const amount = optionAmount(opt);
            if (isNaN(amount)) {
                parseError = true;
            } else {
                total += amount;
            }
        });

        if (parseError) {
            tally.hidden = true;
            return;
        }

        const formattedTotal = formatAmount(total);
        const diff = Math.abs(total - transactionAmount);
        const matches = diff < 0.005; // float tolerance

        let icon, extraInfo;
        if (!isNaN(transactionAmount)) {
            if (matches) {
                icon = "✅";
                extraInfo = ` — ${i18n().tallyMatches}`;
            } else {
                const diffFormatted = formatAmount(Math.abs(total - transactionAmount));
                const sign = total > transactionAmount ? "+" : "−";
                icon = "⚠️";
                extraInfo = ` — ${i18n().tallyDifference} ${sign}${diffFormatted} €`;
            }
        } else {
            icon = "📊";
            extraInfo = "";
        }

        const noun =
            selected.length === 1 ? i18n().tallyInvoice : i18n().tallyInvoices;
        const countLabel = `${selected.length} ${noun}`;

        // Nodes, not innerHTML: the labels come from translations and stay text.
        const count = document.createElement("strong");
        count.textContent = `${countLabel}:`;
        const extra = document.createElement("span");
        extra.className = "bank-tally__extra";
        extra.textContent = extraInfo;
        tally.replaceChildren(`${icon} `, count, ` ${formattedTotal} €`, extra);
        tally.classList.toggle("bank-tally--match", matches);
        tally.classList.toggle("bank-tally--mismatch", !matches);
        tally.hidden = false;
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll('select[name="invoice"]').forEach(function (select) {
            // Walk up to find the form element with data-amount
            const form = select.closest("form[data-amount]");
            const transactionAmount = form
                ? parseFloat(form.dataset.amount)
                : NaN;

            // Insert tally element directly after the <select>
            const tally = document.createElement("div");
            tally.className = "bank-tally";
            tally.hidden = true;
            select.insertAdjacentElement("afterend", tally);

            select.addEventListener("change", function () {
                updateTally(select, tally, transactionAmount);
            });
        });
    });
})();
