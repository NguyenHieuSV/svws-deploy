/* Service worker tối giản cho app "Chấm công SV" (/cham-cong).
   Mục đích: đủ điều kiện "Cài đặt ứng dụng" trên Android / máy tính + mở được khung trang khi mất sóng.
   KHÔNG lưu đệm dữ liệu API (giờ chấm công luôn lấy từ máy chủ). */
const CACHE = "cham-cong-sv-v1";
const SHELL = ["/cham-cong", "/cham-cong/icon-192.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith("cham-cong-sv-") && k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  // Chỉ xử lý mở trang /cham-cong: ưu tiên mạng (luôn bản mới), mất mạng thì dùng bản đã lưu.
  if (e.request.method === "GET" && e.request.mode === "navigate" && u.pathname === "/cham-cong") {
    e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put("/cham-cong", c)); return r; })
      .catch(() => caches.match("/cham-cong")));
  }
});
