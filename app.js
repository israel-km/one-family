// Small extras only; every flow also works without JavaScript.
const chips = document.querySelector(".chips");
if (chips) {
  chips.hidden = false;
  chips.addEventListener("click", (e) => {
    if (e.target.dataset.amount) document.getElementById("amount").value = e.target.dataset.amount;
  });
}
const printButton = document.querySelector("[data-print]");
if (printButton) {
  printButton.hidden = false;
  printButton.addEventListener("click", () => window.print());
}
