/* PathwayJobs theme toggle — deliberately small and dependency-free.
   Cycles Light -> Dark -> System (no stored preference at all, follows
   the OS) -> Light ... The early inline script in base.html's <head>
   already applies whatever was last stored, before first paint; this
   file only needs to handle clicks and keep the button's own label in
   sync, both on load and after each click. */
(function () {
    "use strict";

    var STORAGE_KEY = "pathwayjobs-theme";
    var LABELS = { light: "Light", dark: "Dark", system: "System" };
    var CYCLE = ["light", "dark", "system"];

    function getStored() {
        try {
            var value = localStorage.getItem(STORAGE_KEY);
            return value === "light" || value === "dark" ? value : "system";
        } catch (e) {
            return "system";
        }
    }

    function apply(mode) {
        var root = document.documentElement;
        if (mode === "system") {
            root.removeAttribute("data-theme");
            try {
                localStorage.removeItem(STORAGE_KEY);
            } catch (e) {}
        } else {
            root.setAttribute("data-theme", mode);
            try {
                localStorage.setItem(STORAGE_KEY, mode);
            } catch (e) {}
        }
        var label = document.getElementById("theme-toggle-label");
        if (label) {
            label.textContent = LABELS[mode];
        }
        var button = document.getElementById("theme-toggle");
        if (button) {
            button.setAttribute("aria-label", "Change color theme, currently " + LABELS[mode]);
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        // Sync the button's label to whatever the inline <head> script
        // (or an unset attribute, meaning "system") already applied —
        // never re-decides the theme itself, only reflects it.
        apply(getStored());

        var button = document.getElementById("theme-toggle");
        if (!button) return;
        button.addEventListener("click", function () {
            var current = getStored();
            var next = CYCLE[(CYCLE.indexOf(current) + 1) % CYCLE.length];
            apply(next);
        });
    });
})();
