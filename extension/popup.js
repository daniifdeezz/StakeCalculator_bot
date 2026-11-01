const status = document.getElementById("status");
const buttons = [...document.querySelectorAll("button")];

function show(text, cls = "") {
  status.className = cls;
  status.textContent = text;
}

chrome.runtime.onMessage.addListener((msg) => { if (msg && msg.progress) show(msg.progress); });

async function collect() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) throw new Error("Abre primero la página de Mis apuestas.");
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["collector.js"] });
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (opts) => window.__betTrackerCollect(opts),
    args: [{ loadMore: document.getElementById("more").checked }],
  });
  if (!result || !result.text) throw new Error("No he encontrado texto en la página.");
  return result;
}

async function run(deliver) {
  buttons.forEach((b) => (b.disabled = true));
  show("Trabajando… no cierres esta ventana.");
  try {
    const r = await collect();
    await deliver(r);
  } catch (e) {
    show("❌ " + (e.message || e), "err");
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}

function summary(r) {
  return r.expanded + " apuestas desplegadas · " + Math.round(r.text.length / 1000) + " mil caracteres";
}

document.getElementById("copy").addEventListener("click", () => run(async (r) => {
  await navigator.clipboard.writeText(r.text);
  show("✅ Copiado. " + summary(r) + ". Pégalo en el bot o en /web.", "ok");
}));

document.getElementById("download").addEventListener("click", () => run(async (r) => {
  const host = new URL(r.url).hostname.replace(/^www\./, "").split(".")[0];
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain;charset=utf-8" }));
  a.download = "historial_" + host + "_" + stamp + ".txt";
  a.click();
  show("✅ Descargado. " + summary(r) + ". Mándalo al bot como archivo.", "ok");
}));
