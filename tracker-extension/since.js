// «No leer antes de», the same in the popup and in «Leer apuestas»
function bindSince(el) {
  chrome.storage.local.get({ histSince: '' }, (o) => { el.value = o.histSince; });
  el.addEventListener('change', () => chrome.storage.local.set({ histSince: el.value }));
  chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.histSince) el.value = ch.histSince.newValue || ''; });
}
