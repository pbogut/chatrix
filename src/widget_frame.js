// The SDK starts negotiation when the reviewed iframe has loaded.
(() => {
  const {origin, key} = document.currentScript.dataset;
  const queue = [];
  let loaded = false;
  window.addEventListener("load", () => {
    loaded = true;
    for (const message of queue.splice(0)) window.chatrixWidgetMessage(message);
  }, {once:true});
  window.chatrixWidgetMessage = message => {
    if (loaded) document.querySelector("iframe")?.contentWindow?.postMessage(message, origin);
    else queue.push(message);
  };
  window.addEventListener("message", event => {
    if (event.origin !== origin || event.source !== document.querySelector("iframe")?.contentWindow) return;
    const request = event.data;
    if (!request || !["fromWidget", "toWidget"].includes(request.api) || typeof request.requestId !== "string") return;
    const message = JSON.stringify({key, request});
    if (message.length <= 65536) window.ipc.postMessage(message);
  });
})();
