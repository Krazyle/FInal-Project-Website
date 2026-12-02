// Phone menu: the "Menu" button opens and closes the navigation.
// aria-expanded tells screen readers whether the menu is open.
document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.querySelector(".nav-toggle");
  const nav = document.getElementById("site-nav");
  if (!toggle || !nav) return;

  toggle.addEventListener("click", () => {
    const isOpen = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", String(!isOpen));
    nav.classList.toggle("is-open", !isOpen);
  });
});

// Forms marked data-auto-update (checkout's length and coupon) reload the
// page with the new price as soon as a choice changes, so there's no
// "Update price" button to press. "change" fires when a dropdown is picked,
// and for a text box when you press Enter or leave it (not on every key,
// which would reload the page mid-typing). Boxes inside [data-no-update]
// don't change the price (e.g. a walk-in's name), so they don't reload it.
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("form[data-auto-update]").forEach((form) => {
    form.addEventListener("change", (event) => {
      if (event.target.closest("[data-no-update]")) return;
      // Dashboard: typing a date means a custom range.
      if (event.target.matches("[data-custom-range]") && form.elements.range) {
        form.elements.range.value = "custom";
      }
      // form.submit() doesn't fire the native "submit" event; tell listeners first.
      form.dispatchEvent(new CustomEvent("auto-submit", { bubbles: true }));
      form.submit();
    });
  });
});

// Event/holiday forms: live price preview as staff type a multiplier,
// so a typo like "125" instead of "1.25" stands out before saving.
document.addEventListener("DOMContentLoaded", () => {
  const preview = document.querySelector("[data-multiplier-preview]");
  const input = document.getElementById("multiplier");
  if (!preview || !input) return;

  const fmt = (cents) => {
    const whole = Math.floor(cents / 100).toLocaleString("en-PH");
    const rem = cents % 100;
    return rem ? `₱${whole}.${String(rem).padStart(2, "0")}` : `₱${whole}`;
  };

  const update = () => {
    const raw = input.value.trim();
    if (!raw) { preview.textContent = ""; return; }
    const mult = Number(raw);
    if (!Number.isFinite(mult) || mult < 0) {
      preview.textContent = "Enter 0 or a positive number (e.g. 1.25).";
      return;
    }
    const sample = Math.floor(50000 * mult + 0.5);
    const extra = mult === 0 ? " (free)" : "";
    preview.textContent = `Preview: a ₱500/hr court becomes ${fmt(sample)}/hr${extra}.`;
  };
  input.addEventListener("input", update);
  update();
});
