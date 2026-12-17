(function () {
  "use strict";

  var KEY = "backup-proof-theme";
  var ORDER = ["system", "light", "dark"];

  function resolveTheme(pref) {
    if (pref === "dark") return "dark";
    if (pref === "light") return "light";
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function applyTheme(pref) {
    var resolved = resolveTheme(pref);
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.setAttribute("data-theme-pref", pref);
    document.documentElement.style.colorScheme = resolved;
    var meta = document.getElementById("meta-theme-color");
    if (meta) meta.setAttribute("content", resolved === "dark" ? "#141122" : "#f4ede0");
    var btn = document.getElementById("theme-toggle");
    if (btn) {
      var label = btn.getAttribute("data-label-" + pref) || pref;
      btn.textContent = label;
      btn.setAttribute("aria-pressed", resolved === "dark" ? "true" : "false");
    }
  }

  function initThemeToggle() {
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;
    var current = document.documentElement.getAttribute("data-theme-pref") || "system";
    applyTheme(current);
    btn.addEventListener("click", function () {
      var cur = document.documentElement.getAttribute("data-theme-pref") || "system";
      var next = ORDER[(ORDER.indexOf(cur) + 1) % ORDER.length];
      try {
        localStorage.setItem(KEY, next);
      } catch (e) {
        // Ignore storage errors in private browsing modes.
      }
      applyTheme(next);
    });
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      var onMediaChange = function () {
        var cur = document.documentElement.getAttribute("data-theme-pref") || "system";
        if (cur === "system") applyTheme("system");
      };
      if (mq.addEventListener) mq.addEventListener("change", onMediaChange);
    }
  }

  function initCopyButtons() {
    var buttons = document.querySelectorAll("[data-copy-target]");
    for (var i = 0; i < buttons.length; i++) {
      (function (btn) {
        btn.addEventListener("click", function () {
          var targetId = btn.getAttribute("data-copy-target");
          var el = targetId ? document.getElementById(targetId) : null;
          if (!el || !navigator.clipboard) return;
          var orig = btn.getAttribute("data-copy-label") || btn.textContent;
          var done = btn.getAttribute("data-copied-label") || "Copied";
          navigator.clipboard.writeText(el.textContent || "").then(function () {
            btn.textContent = done;
            window.setTimeout(function () {
              btn.textContent = orig;
            }, 1600);
          });
        });
      })(buttons[i]);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      initThemeToggle();
      initCopyButtons();
    });
  } else {
    initThemeToggle();
    initCopyButtons();
  }
})();
