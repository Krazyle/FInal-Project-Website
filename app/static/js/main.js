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
