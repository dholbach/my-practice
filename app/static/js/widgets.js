/**
 * Collapsible dashboard widgets (P-003) with their open/closed state kept in
 * localStorage per widget id (data-widget-id). A widget without a saved state
 * starts collapsed if data-default-collapsed="true", otherwise open.
 * Clicking a .widget-header toggles its widget.
 */

(function () {
    "use strict";

    const WIDGET_STATE_PREFIX = "widget_state_";

    // localStorage can throw (private windows, blocked site data), and a widget
    // that can't remember its state should still open and close.
    function readWidgetState(widgetId) {
        try {
            return localStorage.getItem(WIDGET_STATE_PREFIX + widgetId);
        } catch (e) {
            return null;
        }
    }

    function writeWidgetState(widgetId, state) {
        try {
            localStorage.setItem(WIDGET_STATE_PREFIX + widgetId, state);
        } catch (e) {
            // Not persisted; the toggle itself still worked.
        }
    }

    function toggleWidget(widget) {
        const isCollapsed = widget.classList.toggle("collapsed");
        writeWidgetState(widget.dataset.widgetId, isCollapsed ? "collapsed" : "expanded");
    }

    function initializeWidgets() {
        // Saved state wins, then the widget's default, then open.
        document.querySelectorAll(".dashboard-widget").forEach(function (widget) {
            const widgetId = widget.dataset.widgetId;
            if (!widgetId) return;
            const savedState = readWidgetState(widgetId);
            if (savedState === "collapsed") {
                widget.classList.add("collapsed");
            } else if (savedState !== null) {
                widget.classList.remove("collapsed");
            } else if (widget.dataset.defaultCollapsed === "true") {
                widget.classList.add("collapsed");
            }
        });

        document.querySelectorAll(".widget-header").forEach(function (header) {
            header.addEventListener("click", function () {
                const widget = header.closest(".dashboard-widget");
                if (widget && widget.dataset.widgetId) toggleWidget(widget);
            });
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initializeWidgets);
    } else {
        initializeWidgets();
    }
})();
