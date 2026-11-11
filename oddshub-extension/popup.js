const DEFAULTS = { maxUnits: 2, unitEuros: 0, enabled: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (c) => {
  $("maxUnits").value = c.maxUnits;
  $("unitEuros").value = c.unitEuros;
  $("enabled").checked = c.enabled;
});

let timer;
function save() {
  const maxUnits = parseFloat($("maxUnits").value);
  const unitEuros = parseFloat($("unitEuros").value);
  chrome.storage.sync.set({
    maxUnits: maxUnits > 0 ? maxUnits : DEFAULTS.maxUnits,
    unitEuros: unitEuros >= 0 ? unitEuros : 0,
    enabled: $("enabled").checked,
  }, () => {
    $("saved").textContent = "Guardado";
    clearTimeout(timer);
    timer = setTimeout(() => ($("saved").textContent = ""), 1200);
  });
}
for (const id of ["maxUnits", "unitEuros", "enabled"]) {
  $(id).addEventListener("input", save);
  $(id).addEventListener("change", save);
}
