(() => {
  const key = "time-series-toolbox-theme";
  const darkMode = window.matchMedia("(prefers-color-scheme: dark)");
  let preference;
  try {
    preference = localStorage.getItem(key);
  } catch {
    // The page still supports a theme switch if storage is unavailable.
  }
  if (preference !== "light" && preference !== "dark") preference = null;
  const root = document.documentElement;
  const current = () => preference ?? (darkMode.matches ? "dark" : "light");

  function apply() {
    const theme = current();
    const changed = root.dataset.theme !== theme;
    root.dataset.theme = theme;
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.setAttribute("aria-pressed", String(theme === "dark"));
    }
    if (changed) document.dispatchEvent(new Event("toolbox-theme-change"));
  }

  document.addEventListener("DOMContentLoaded", apply, {once: true});
  document.addEventListener("click", event => {
    if (!(event.target instanceof Element) || !event.target.closest("[data-theme-toggle]")) return;
    preference = current() === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(key, preference);
    } catch {
      // Keep the selection for this visit.
    }
    apply();
  });
  darkMode.addEventListener("change", apply);
  window.addEventListener("storage", event => {
    if (event.key !== key) return;
    preference = event.newValue === "light" || event.newValue === "dark" ? event.newValue : null;
    apply();
  });
  apply();
})();
