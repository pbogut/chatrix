// The SDK starts negotiation when the reviewed iframe has loaded.
(() => {
  const {origin, key, picker} = document.currentScript.dataset;
  const sticker = "org.matrix.msc2762.send.event:m.sticker";
  const legacy = new Map();
  let wantsLegacy = false, wantsModern = false;
  const queue = [];
  let loaded = false;
  window.addEventListener("load", () => {
    loaded = true;
    for (const message of queue.splice(0)) window.chatrixWidgetMessage(message);
  }, {once:true});
  window.chatrixWidgetMessage = message => {
    if (!loaded) { queue.push(message); return; }
    let selected = false;
    if (picker === "true") {
      if (message.action === "notify_capabilities" && wantsLegacy) {
        for (const list of [message.data.requested, message.data.approved]) {
          if (!list.includes(sticker)) continue;
          if (!wantsModern) list.splice(list.indexOf(sticker), 1);
          list.push("m.sticker");
        }
      }
      selected = message.api === "fromWidget" && message.action === "send_event" &&
        message.data.type === "m.sticker" && !!message.response?.event_id;
      if (legacy.has(message.requestId) && message.response) {
        message = {...legacy.get(message.requestId), response:selected ? {} : message.response};
        legacy.delete(message.requestId);
      }
    }
    document.querySelector("iframe")?.contentWindow?.postMessage(message, origin);
    if (selected) setTimeout(() => window.ipc.postMessage(JSON.stringify({key, close:true})), 0);
  };
  window.addEventListener("message", event => {
    if (event.origin !== origin || event.source !== document.querySelector("iframe")?.contentWindow) return;
    let request = event.data;
    if (!request || !["fromWidget", "toWidget"].includes(request.api) || typeof request.requestId !== "string") return;
    if (picker === "true" && request.api === "toWidget" && request.action === "capabilities" &&
        Array.isArray(request.response?.capabilities)) {
      const list = request.response.capabilities;
      wantsLegacy = list.includes("m.sticker"); wantsModern = list.includes(sticker);
      if (wantsLegacy && !wantsModern) list.push(sticker);
    } else if (picker === "true" && request.action === "m.sticker" && request.api === "fromWidget") {
      if (!wantsLegacy || legacy.size >= 16) {
        event.source.postMessage({...request, response:{error:{message:"Sticker request not allowed"}}}, origin);
        return;
      }
      legacy.set(request.requestId, request);
      const {description, name, content} = request.data || {};
      request = {...request, action:"send_event", data:{type:"m.sticker", content:{...content, body:description || name}}};
    }
    const message = JSON.stringify({key, request});
    if (message.length <= 65536) window.ipc.postMessage(message);
  });
})();
