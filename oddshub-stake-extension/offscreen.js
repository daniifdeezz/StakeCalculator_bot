// Hidden extension page used only to write to the clipboard.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.target !== 'offscreen' || msg.type !== 'copy') return;
  const ta = document.querySelector('textarea');
  ta.value = msg.text;
  ta.focus();
  ta.select();
  sendResponse(document.execCommand('copy'));
});
