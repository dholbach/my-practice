/**
 * Invoice create and edit forms: line items.
 *
 * Both pages share the item behaviour (the rate and duration follow the service
 * type by the server's pricing rule, editing the duration prorates the rate, "add item" clones a row); #add-item says which page this is with
 * data-mode="new" | "edit". The client hourly rates come from #client-rates-data
 * ({clientId: {code, rate_60, rate_90}}), the "Item" label from data-item-label
 * and the invoice-number suggestion URL from data-next-number-url.
 *
 * new:  the invoice date follows the latest session date of a draft, the invoice
 *       number is suggested when a client is picked and follows a changed client,
 *       and a client change refreshes the rates.
 * edit: rows ticked for deletion are marked, and a cloned row has no delete box.
 */

(function () {
    "use strict";

    const addButton = document.getElementById("add-item");
    if (!addButton) return;
    const isEdit = addButton.dataset.mode === "edit";
    const clientRates = JSON.parse(document.getElementById("client-rates-data").textContent);

    const clientSelect = document.getElementById("id_client");
    const invoiceNumberField = document.getElementById("id_invoice_number");
    const invoiceDateField = document.querySelector('input[name="invoice_date"]');
    const statusField = document.querySelector('select[name="status"]');

    function today() {
        return new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" });
    }

    function ratesForClient() {
        const clientId = clientSelect.value;
        return clientId && clientRates[clientId] ? clientRates[clientId] : null;
    }

    // Auto-update the invoice date to the latest session date (drafts only)
    function updateInvoiceDateToLatest() {
        if (statusField && statusField.value !== "draft") return;

        let latestDate = null;
        document.querySelectorAll('input[name*="session_date"]').forEach(function (field) {
            if (field.value) {
                const date = new Date(field.value);
                if (!latestDate || date > latestDate) latestDate = date;
            }
        });

        if (latestDate && invoiceDateField) {
            const current = invoiceDateField.value ? new Date(invoiceDateField.value) : null;
            if (!current || latestDate > current) {
                invoiceDateField.value = latestDate.toISOString().split("T")[0];
            }
        }
    }

    // Each service type option carries its length, price basis and group flag
    // (ServiceTypeSelect in invoice_forms.py), so a row is priced by the server's
    // rule (billing_helpers.price_basis): "free" costs nothing, "rate_90" is the
    // flat 90-min fee, "rate_60" the 60-min fee scaled by the type's length, so an
    // individual 2-hour session is two 60-minute sessions. An option without the
    // data (the empty choice) counts as a 60-minute type.
    function typeOf(option) {
        const data = (option && option.dataset) || {};
        if (data.duration === undefined) return { duration: 60, basis: "rate_60", group: false };
        return { duration: parseInt(data.duration, 10), basis: data.priceBasis, group: data.group === "true" };
    }

    function selectedType(select) {
        return select ? typeOf(select.options[select.selectedIndex]) : null;
    }

    // The price of one session of exactly this type's length. A zero-length type
    // (the cancellation) keeps the 60-min fee, as the form always suggested.
    function typeFee(type, rates) {
        if (type.basis === "free") return 0;
        if (type.basis === "rate_90") return parseFloat(rates.rate_90 || rates.rate_60);
        const rate60 = parseFloat(rates.rate_60);
        return type.duration > 0 ? (rate60 * type.duration) / 60 : rate60;
    }

    function setRate(rateField, fee) {
        if (rateField && Number.isFinite(fee)) rateField.value = fee.toFixed(2);
    }

    function updateRateForItem(rateField, serviceSelect) {
        const rates = ratesForClient();
        const type = selectedType(serviceSelect);
        if (rates && type) setRate(rateField, typeFee(type, rates));
    }

    function updateAllRates() {
        if (!ratesForClient()) return;
        document.querySelectorAll("[data-item-rate]").forEach(function (rateField) {
            const row = rateField.closest(".formset-item");
            if (row) updateRateForItem(rateField, row.querySelector("[data-item-service]"));
        });
    }

    // The number starts with the client's code, so a suggested one goes when the
    // client changes. One typed by hand stays.
    let suggestedNumber = null;
    let latestNumberRequest = 0;

    async function suggestInvoiceNumber(clientId) {
        const request = ++latestNumberRequest;
        if (invoiceNumberField.value === suggestedNumber) invoiceNumberField.value = "";
        if (!clientId || invoiceNumberField.value) return;
        try {
            const response = await fetch(addButton.dataset.nextNumberUrl + "?client=" + clientId);
            const data = await MPHttp.readJson(response);
            // Another client was picked meanwhile: this number is the previous one's
            if (request !== latestNumberRequest) return;
            if (data.suggested_number && !invoiceNumberField.value) {
                suggestedNumber = invoiceNumberField.value = data.suggested_number;
            }
        } catch (error) {
            console.log("Could not fetch next invoice number:", error);
        }
    }

    // Duration and rate follow the service type of a row
    function applyServiceType(select) {
        const row = select.closest(".formset-item");
        const type = selectedType(select);
        if (!type) return;
        const durationField = row.querySelector('input[name*="duration"]');
        if (durationField) durationField.value = String(type.duration);
        const rates = ratesForClient();
        if (rates) setRate(row.querySelector("[data-item-rate]"), typeFee(type, rates));
    }

    // Editing the duration re-suggests a fee by the billing rule (ADR-0009): an
    // individual type of exactly that length wins, free or not, else the
    // nearest charged individual type among the options (ties to the shorter),
    // its price scaled by minutes. A length the selected type itself has keeps
    // its fee, and cancellations and group types keep theirs. The rate stays
    // editable.
    function prorateForDuration(durationField) {
        const row = durationField.closest(".formset-item");
        const rates = ratesForClient();
        if (!row || !rates) return;
        const select = row.querySelector("[data-item-service]");
        const selected = selectedType(select);
        const minutes = parseInt(durationField.value, 10);
        if (!selected || !(minutes > 0)) return;
        if (selected.duration === 0 || selected.group || selected.duration === minutes) return;
        const individual = Array.from(select.options)
            .filter((option) => option.dataset && option.dataset.duration !== undefined)
            .map(typeOf)
            .filter((type) => type.duration > 0 && !type.group);
        const exact = individual.filter((type) => type.duration === minutes);
        if (exact.length && exact.every((type) => type.basis === "free")) {
            setRate(row.querySelector("[data-item-rate]"), 0);
            return;
        }
        let base = null;
        individual.forEach(function (type) {
            if (type.basis === "free") return;
            const distance = Math.abs(type.duration - minutes);
            const best = base && Math.abs(base.duration - minutes);
            if (!base || distance < best || (distance === best && type.duration < base.duration)) base = type;
        });
        if (base) setRate(row.querySelector("[data-item-rate]"), (typeFee(base, rates) * minutes) / base.duration);
    }

    function addItem() {
        const container = document.getElementById("items-container");
        const totalForms = document.querySelector("#id_items-TOTAL_FORMS");
        const formNum = parseInt(totalForms.value);

        // The edit form clones the first row, the create form the last one
        const template = isEdit
            ? container.querySelector(".formset-item")
            : container.querySelector(".formset-item:last-child");
        if (!template) return;

        const newItem = template.cloneNode(true);
        newItem.classList.remove("deleted");
        newItem.innerHTML = newItem.innerHTML.replace(new RegExp("items-(\\d+)-", "g"), "items-" + formNum + "-");

        newItem.querySelectorAll("input, select, textarea").forEach(function (field) {
            if (field.type === "checkbox") {
                field.checked = false;
            } else if (!/TOTAL_FORMS|INITIAL_FORMS|MIN_NUM|MAX_NUM/.test(field.name)) {
                field.value = "";
            }
            if (field.name.includes("session_date") && field.type === "date") field.value = today();
            if (field.name.includes("duration")) field.value = "60";
        });

        newItem.querySelector("strong").textContent = addButton.dataset.itemLabel + " " + (formNum + 1);

        // A new row has nothing to delete yet
        if (isEdit) {
            const deleteLabel = newItem.querySelector(".delete-label");
            if (deleteLabel) deleteLabel.remove();
        }

        container.appendChild(newItem);
        totalForms.value = formNum + 1;

        // Default to the 60-minute individual type, which sets duration and rate;
        // a practice without one keeps the client's 60-min fee
        const serviceSelect = newItem.querySelector("[data-item-service]");
        if (serviceSelect) {
            const index = Array.from(serviceSelect.options).findIndex(function (option) {
                if (!option.dataset || option.dataset.duration === undefined) return false;
                const type = typeOf(option);
                return type.duration === 60 && type.basis === "rate_60" && !type.group;
            });
            if (index >= 0) {
                serviceSelect.selectedIndex = index;
                applyServiceType(serviceSelect);
            } else {
                const rates = ratesForClient();
                if (rates) setRate(newItem.querySelector("[data-item-rate]"), parseFloat(rates.rate_60));
            }
        }

        if (!isEdit) updateInvoiceDateToLatest();
    }

    document.addEventListener("change", function (e) {
        if (e.target.matches("[data-item-service]")) applyServiceType(e.target);
        if (e.target.matches('input[name*="duration"]')) prorateForDuration(e.target);
        if (!isEdit && e.target.matches('input[name*="session_date"]')) updateInvoiceDateToLatest();
        if (isEdit && e.target.type === "checkbox" && e.target.name.includes("DELETE")) {
            const item = e.target.closest(".formset-item");
            if (item) item.classList.toggle("deleted", e.target.checked);
        }
    });

    addButton.addEventListener("click", addItem);

    if (isEdit) {
        document.querySelectorAll('input[type="checkbox"][name*="DELETE"]:checked').forEach(function (checkbox) {
            const item = checkbox.closest(".formset-item");
            if (item) item.classList.add("deleted");
        });
    } else {
        clientSelect.addEventListener("change", function () {
            suggestInvoiceNumber(clientSelect.value);
            updateAllRates();
        });
        if (clientSelect.value) clientSelect.dispatchEvent(new Event("change"));
        // Opened from a client's page, the form comes with that client's next number
        const rates = ratesForClient();
        if (rates && invoiceNumberField.value.startsWith(rates.code + "-")) suggestedNumber = invoiceNumberField.value;
        if (invoiceDateField && !invoiceDateField.value) invoiceDateField.value = today();
    }
})();
