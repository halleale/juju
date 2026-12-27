/* Push-only service worker. Never cache private research or session data. */
self.addEventListener('push', (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { /* malformed message */ }
  const path = typeof data.url === 'string' && /^\/games\/(nfl|nba|ncaab)\/[A-Za-z0-9_-]+$/.test(data.url) ? data.url : '/feed';
  event.waitUntil(self.registration.showNotification('Juju research update', {
    body: typeof data.body === 'string' ? data.body.slice(0, 240) : 'New saved research is available.',
    icon: '/assets/juju-icon.png',
    tag: typeof data.tag === 'string' ? data.tag.slice(0, 180) : 'juju-update',
    data: { path }
  }));
});
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const path = event.notification.data?.path;
  const target = new URL(typeof path === 'string' && /^\/games\/(nfl|nba|ncaab)\/[A-Za-z0-9_-]+$/.test(path) ? path : '/feed', self.location.origin);
  event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(async (windows) => {
    const existing = windows.find(w => new URL(w.url).origin === target.origin);
    if (existing) { await existing.navigate(target.href); return existing.focus(); }
    return self.clients.openWindow(target.href);
  }));
});
