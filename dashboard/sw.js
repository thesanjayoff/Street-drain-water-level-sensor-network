/* Neermattam Service Worker for Web Push advisory notifications (zero tracking). */
self.addEventListener("push", (event) => {
  let payload = { title: "Neermattam Advisory", body: "Community sensor advisory update." };
  if (event.data) {
    try {
      payload = event.data.json();
    } catch {
      payload.body = event.data.text();
    }
  }
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      tag: payload.site_id || "neermattam-advisory",
      requireInteraction: false,
    })
  );
});
