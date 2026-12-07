/**
 * Client tags: add a tag from the dropdown, remove one with its ×.
 *
 * Wired per .tag-container[data-client-id]; the error texts come from
 * data-add-error / data-remove-error on the container so they stay in the
 * template. Both requests go out through MPHttp.postForm (post_json.js), which
 * adds the CSRF token; a failure shows an error toast (MPToast, toast.js).
 */

(function () {
    "use strict";

    function toggleDropdown(clientId) {
        const dropdown = document.getElementById("tagDropdown" + clientId);
        const content = document.getElementById("tagDropdownContent" + clientId);
        const button = dropdown.querySelector(".tag-add-btn");

        dropdown.classList.toggle("active");
        if (!dropdown.classList.contains("active")) return;

        const rect = button.getBoundingClientRect();
        content.style.top = rect.bottom + 5 + "px";
        content.style.left = rect.left + "px";

        setTimeout(function () {
            document.addEventListener("click", function closeDropdown(e) {
                if (!dropdown.contains(e.target)) {
                    dropdown.classList.remove("active");
                    document.removeEventListener("click", closeDropdown);
                }
            });
        }, 100);
    }

    // A refusal from the server ({"success": false, "error": ...}) shows its own
    // message; anything else (offline, an error page) the container's text.
    function showError(error, fallback) {
        MPToast.show(error.serverMessage || fallback, { kind: "error" });
    }

    function post(url, fields) {
        return MPHttp.postForm(url, fields)
            .then(MPHttp.readJson)
            .then(function (data) {
                if (data.success) return data;
                const refused = new Error("refused");
                refused.serverMessage = data.error || null;
                throw refused;
            });
    }

    function addTag(clientId, tagId, container) {
        post("/api/clients/" + clientId + "/tags/add/", { tag_id: tagId })
            .then(() => location.reload())
            .catch((error) => showError(error, container.dataset.addError));
    }

    function removeTag(clientId, tagId, element, container) {
        post("/api/clients/" + clientId + "/tags/" + tagId + "/remove/")
            .then(() => element.closest(".tag").remove())
            .catch((error) => showError(error, container.dataset.removeError));
    }

    document.querySelectorAll(".tag-container[data-client-id]").forEach(function (container) {
        const clientId = container.dataset.clientId;
        const dropdown = document.getElementById("tagDropdown" + clientId);
        if (!dropdown) return;

        container.querySelectorAll(".tag-remove[data-tag-id]").forEach(function (el) {
            el.addEventListener("click", function () {
                removeTag(clientId, parseInt(el.dataset.tagId), el, container);
            });
        });

        const addButton = dropdown.querySelector(".tag-add-btn");
        if (addButton) {
            addButton.addEventListener("click", function () {
                toggleDropdown(clientId);
            });
        }

        dropdown.querySelectorAll(".tag-dropdown-item[data-tag-id]").forEach(function (item) {
            item.addEventListener("click", function () {
                addTag(clientId, parseInt(item.dataset.tagId), container);
            });
        });
    });
})();
