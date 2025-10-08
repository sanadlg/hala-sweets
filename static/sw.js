// Service Worker for PWA with Push Notifications
const CACHE_NAME = 'hala-sweets-v1';
const urlsToCache = [
  '/',
  '/static/css/style.css',
  '/static/manifest.json'
];

// Install event
self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(urlsToCache))
  );
  self.skipWaiting();
});

// Fetch event
self.addEventListener('fetch', event => {
  event.respondWith(
    caches.match(event.request)
      .then(response => response || fetch(event.request))
  );
});

// Activate event
self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(cacheNames => {
      return Promise.all(
        cacheNames.map(cacheName => {
          if (cacheName !== CACHE_NAME) {
            return caches.delete(cacheName);
          }
        })
      );
    })
  );
  return self.clients.claim();
});

// Push notification event
self.addEventListener('push', event => {
  console.log('📬 Push notification received:', event);
  
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    console.error('Error parsing push data:', e);
  }
  
  const title = data.title || '🔔 حلا للحلويات';
  const options = {
    body: data.body || 'لديك إشعار جديد',
    icon: '/static/icon-192.svg',
    badge: '/static/icon-192.svg',
    data: data,
    vibrate: [200, 100, 200, 100, 200, 100, 200],  // اهتزاز أطول
    tag: data.tag || 'notification',
    requireInteraction: true,  // يبقى الإشعار حتى يتفاعل المستخدم
    silent: false,  // تفعيل الصوت
    renotify: true,  // إعادة الإشعار إذا كان هناك إشعار بنفس الـ tag
    actions: data.actions || [],
    timestamp: Date.now(),
    dir: 'rtl',  // اتجاه النص من اليمين لليسار
    lang: 'ar'   // اللغة العربية
  };
  
  console.log('🔔 Showing notification:', title, options);
  
  event.waitUntil(
    self.registration.showNotification(title, options)
      .then(() => console.log('✅ Notification shown successfully'))
      .catch(err => console.error('❌ Error showing notification:', err))
  );
});

// Periodic background sync for checking notifications
self.addEventListener('periodicsync', event => {
  if (event.tag === 'check-notifications') {
    event.waitUntil(checkForNewNotifications());
  }
});

async function checkForNewNotifications() {
  try {
    // This would need the user_id from somewhere
    // For now, we'll rely on push notifications from server
    console.log('Background sync: checking notifications');
  } catch (error) {
    console.error('Background sync error:', error);
  }
}

// Notification click event
self.addEventListener('notificationclick', event => {
  console.log('🖱️ Notification clicked:', event.notification.tag);
  event.notification.close();
  
  const urlToOpen = event.notification.data?.url || '/user/orders';
  
  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true })
      .then(windowClients => {
        // Check if there's already a window open
        for (let client of windowClients) {
          if (client.url.includes(urlToOpen) && 'focus' in client) {
            return client.focus();
          }
        }
        // If no window is open, open a new one
        if (clients.openWindow) {
          return clients.openWindow(urlToOpen);
        }
      })
      .catch(err => console.error('Error opening window:', err))
  );
});
