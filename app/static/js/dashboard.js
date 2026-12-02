// Dashboard loading popup and CSV downloads (Day 6 step 3).
//
// PythonAnywhere's free tier runs one worker at a time, so year-long
// whole-business views (~4s) and exports (~3s) need clear feedback so staff
// don't refresh and queue duplicate requests.
//
// 1. Filter / group-by submits: show the loading popup when the request is
//    for the whole business or spans more than data-slow-days (90 days).
// 2. CSV links: fetch with JavaScript so the page knows when the download
//    finishes and can close the popup automatically. Without JS, the links
//    still work as normal downloads.

(() => {
  const MS_PER_DAY = 86400000;

  const parseIsoUtc = (iso) => {
    if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
    const [y, m, d] = iso.split("-").map(Number);
    return Date.UTC(y, m - 1, d);
  };

  const rangeDays = (form) => {
    const todayMs = parseIsoUtc(form.dataset.today);
    if (todayMs === null) return 0;
    const today = new Date(todayMs);
    const key = form.elements.range ? form.elements.range.value : "30d";
    if (key === "today") return 1;
    if (key === "7d") return 7;
    if (key === "30d") return 30;
    if (key === "mtd") return today.getUTCDate();
    if (key === "qtd") {
      const qStart = Date.UTC(today.getUTCFullYear(), Math.floor(today.getUTCMonth() / 3) * 3, 1);
      return Math.round((todayMs - qStart) / MS_PER_DAY) + 1;
    }
    if (key === "ytd") {
      const yStart = Date.UTC(today.getUTCFullYear(), 0, 1);
      return Math.round((todayMs - yStart) / MS_PER_DAY) + 1;
    }
    if (key === "custom") {
      const startMs = parseIsoUtc(form.elements.start?.value);
      const endMs = parseIsoUtc(form.elements.end?.value);
      if (startMs === null || endMs === null || startMs > endMs) return 0;
      return Math.round((endMs - startMs) / MS_PER_DAY) + 1;
    }
    return 0;
  };

  const isWholeBusiness = (form) => {
    if (form.dataset.wholeBusiness !== undefined) return form.dataset.wholeBusiness === "1";
    return Boolean(form.elements.location && form.elements.location.value === "");
  };

  const parseFilename = (header, fallback) => {
    const match = header && header.match(/filename="?([^";]+)"?/i);
    return match ? match[1] : fallback;
  };

  document.addEventListener("DOMContentLoaded", () => {
    const overlay = document.getElementById("loading-overlay");
    if (!overlay) return;
    const main = document.getElementById("main");
    const titleEl = overlay.querySelector("[data-loading-title]");
    const noteEl = overlay.querySelector("[data-loading-note]");
    const errorBox = document.getElementById("export-error");

    const showLoading = (title, note) => {
      if (titleEl) titleEl.textContent = title;
      if (noteEl) noteEl.textContent = note;
      overlay.hidden = false;
      if (main) main.setAttribute("aria-busy", "true");
    };

    const hideLoading = () => {
      overlay.hidden = true;
      if (main) main.removeAttribute("aria-busy");
    };

    const showError = (message) => {
      if (!errorBox) return;
      errorBox.textContent = message;
      errorBox.hidden = false;
    };

    // Browser Back/Forward cache can restore the page with the popup still visible.
    let submitting = false;
    window.addEventListener("pageshow", () => {
      submitting = false;
      hideLoading();
    });

    // 1. Slow dashboard reloads (both manual submit and main.js auto-submit).
    document.querySelectorAll("form[data-slow-check]").forEach((form) => {
      const onLoadStart = (event) => {
        if (submitting) {
          event.preventDefault();
          return;
        }
        const slowDays = Number(form.dataset.slowDays || 90);
        if (isWholeBusiness(form) || rangeDays(form) > slowDays) {
          submitting = true;
          showLoading(
            "Loading dashboard…",
            "Large date ranges can take a few seconds. Please wait and don't refresh the page."
          );
        }
      };
      form.addEventListener("submit", onLoadStart);
      form.addEventListener("auto-submit", onLoadStart);
    });

    // 2. CSV downloads fetched via JS so the popup closes when the file is ready.
    let downloading = false;
    document.querySelectorAll("a[data-csv-download]").forEach((link) => {
      link.addEventListener("click", async (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
          return;
        }
        event.preventDefault();
        if (downloading) return;
        downloading = true;
        if (errorBox) errorBox.hidden = true;

        const label = link.dataset.exportLabel || "CSV";
        showLoading(
          `Preparing ${label}…`,
          "Your CSV will download automatically when ready. Please wait and don't refresh the page."
        );
        try {
          const response = await fetch(link.href, { credentials: "same-origin" });
          if (response.redirected && new URL(response.url).pathname.startsWith("/login")) {
            window.location.href = response.url;
            return;
          }
          const contentType = response.headers.get("content-type") || "";
          if (!response.ok) {
            const detail = contentType.includes("text/plain") ? (await response.text()).trim() : "";
            showError(detail || "Couldn't download the CSV. Please try again.");
            return;
          }
          if (!contentType.includes("text/csv")) {
            showError("Couldn't download the CSV. Please reload the page and try again.");
            return;
          }
          const filename = parseFilename(
            response.headers.get("content-disposition"),
            link.dataset.filename || "export.csv"
          );
          const blob = await response.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch {
          showError("Network error while downloading the CSV. Please try again.");
        } finally {
          downloading = false;
          hideLoading();
        }
      });
    });
  });
})();
