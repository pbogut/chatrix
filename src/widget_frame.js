// The SDK starts negotiation when the reviewed iframe has loaded.
(() => {
  const {origin, key, picker} = document.currentScript.dataset;
  const sticker = "org.matrix.msc2762.send.event:m.sticker";
  const screenshot = "m.capability.screenshot";
  let negotiation, supported, pending;
  const report = snapshot => window.ipc.postMessage(JSON.stringify({key, snapshot}));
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
    if (picker !== "true" && message.api === "toWidget" && !message.response) {
      if (message.action === "capabilities") negotiation = message;
      if (message.action === "notify_capabilities" && supported !== undefined) {
        if (supported) {
          message.data.requested.push(screenshot);
          message.data.approved.push(screenshot);
        }
        report({ready:true, screenshots:supported, requiresClient:message.data.requested.includes("io.element.requires_client")});
      }
      if (message.action === "screenshot") pending = message;
    }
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
    if (request.api === "toWidget" && request.response && request.widgetId === negotiation?.widgetId &&
        request.requestId === negotiation?.requestId && request.action === "capabilities") {
      negotiation = null;
      const list = request.response.capabilities;
      if (Array.isArray(list)) {
        supported = list.includes(screenshot);
        // The outer frame handles Blob responses. The SDK only handles JSON.
        request.response.capabilities = list.filter(cap => cap !== screenshot);
      }
    }
    if (request.api === "toWidget" && request.action === "screenshot") {
      if (request.requestId !== pending?.requestId || request.widgetId !== pending.widgetId) return;
      const {requestId} = pending;
      pending = null;
      const blob = request.response?.screenshot;
      if (!(blob instanceof Blob) || !blob.size || blob.size > 8 * 1024 * 1024) {
        report({requestId});
        return;
      }
      const reader = new FileReader();
      reader.onloadend = () => report({requestId, image:reader.result?.split(",")[1]});
      reader.readAsDataURL(blob);
      return;
    }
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
