// This script runs in the app-owned document, outside the manager iframe.
(() => {
  const script = document.currentScript;
  const origin = script.dataset.origin;
  const key = script.dataset.key;
  const pending = new Map();
  let next = 0;
  window.addEventListener("message", event => {
    const frame = document.querySelector("iframe");
    const request = event.data;
    if (event.origin !== origin || event.source !== frame?.contentWindow ||
        !request || typeof request.action !== "string" || request.api || "response" in request) return;
    const id = ++next;
    try {
      const message = JSON.stringify({key, id, request});
      if (message.length > 65536 || pending.size >= 16) throw new Error("Too many or too large manager requests");
      pending.set(id, request);
      window.ipc.postMessage(message);
    } catch (e) {
      pending.delete(id);
      event.source.postMessage({...request, response:{error:{message:String(e)}}}, origin);
    }
  });
  window.chatrixManagerReply = function(id, response) {
    const request = pending.get(id);
    if (!request) return;
    pending.delete(id);
    document.querySelector("iframe")?.contentWindow?.postMessage({...request, response}, origin);
  };
})();
