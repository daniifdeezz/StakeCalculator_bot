// Real mouse clicks for sites that ignore clicks made by scripts: the page
// script sends viewport coordinates, this clicks there through the browser's
// debugger (Brave shows a "being debugged" bar while it's attached).
const attached = new Set();

chrome.debugger.onDetach.addListener((src) => attached.delete(src.tabId));

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const tabId = sender.tab && sender.tab.id;
  if (!msg || !tabId) return;
  if (msg.trustedDone) {
    if (attached.has(tabId)) chrome.debugger.detach({ tabId }).catch(() => {});
    attached.delete(tabId);
    return;
  }
  if (!msg.trustedClick && !msg.trustedWheel) return;
  (async () => {
    try {
      if (!attached.has(tabId)) {
        await chrome.debugger.attach({ tabId }, "1.3");
        attached.add(tabId);
      }
      const { x, y } = msg.trustedClick || msg.trustedWheel;
      const send = (type, extra) => chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent",
        Object.assign({ type, x, y }, extra));
      await send("mouseMoved", {});
      if (msg.trustedWheel) {                     // a real mouse-wheel turn (lists that load more on scrolling)
        await send("mouseWheel", { deltaX: 0, deltaY: msg.trustedWheel.dy || 600 });
      } else {
        await send("mousePressed", { button: "left", clickCount: 1 });
        await send("mouseReleased", { button: "left", clickCount: 1 });
      }
      reply({ ok: true });
    } catch (e) {
      reply({ ok: false, error: String(e && e.message || e) });
    }
  })();
  return true;            // reply asynchronously
});
