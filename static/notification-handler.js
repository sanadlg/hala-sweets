/**
 * Notification Handler - Alternative to Push Notifications
 * Works on PythonAnywhere free tier without external connections
 */

class NotificationHandler {
  constructor() {
    this.lastNotificationId = 0;
    this.checkInterval = 10000; // 10 seconds
    this.isChecking = false;
    this.notificationSound = null;
    this.permissionGranted = false;
  }

  async init() {
    console.log('🔔 Initializing Notification Handler...');
    
    // Request notification permission
    if ('Notification' in window) {
      const permission = await Notification.requestPermission();
      this.permissionGranted = permission === 'granted';
      
      if (this.permissionGranted) {
        console.log('✅ Notification permission granted');
      } else {
        console.log('❌ Notification permission denied');
      }
    }

    // Create notification sound
    this.createNotificationSound();

    // Start checking for notifications
    this.startChecking();

    // Check when page becomes visible
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        this.checkNow();
      }
    });

    // Initial check
    this.checkNow();
  }

  createNotificationSound() {
    // Create a simple beep sound using Web Audio API
    try {
      const audioContext = new (window.AudioContext || window.webkitAudioContext)();
      
      this.playSound = () => {
        const oscillator = audioContext.createOscillator();
        const gainNode = audioContext.createGain();
        
        oscillator.connect(gainNode);
        gainNode.connect(audioContext.destination);
        
        oscillator.frequency.value = 800; // Hz
        oscillator.type = 'sine';
        
        gainNode.gain.setValueAtTime(0.3, audioContext.currentTime);
        gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 0.5);
        
        oscillator.start(audioContext.currentTime);
        oscillator.stop(audioContext.currentTime + 0.5);
      };
    } catch (e) {
      console.warn('Could not create audio context:', e);
      this.playSound = () => {}; // Fallback to silent
    }
  }

  startChecking() {
    if (this.checkIntervalId) {
      clearInterval(this.checkIntervalId);
    }

    this.checkIntervalId = setInterval(() => {
      this.checkNow();
    }, this.checkInterval);

    console.log(`✅ Started checking notifications every ${this.checkInterval/1000} seconds`);
  }

  stopChecking() {
    if (this.checkIntervalId) {
      clearInterval(this.checkIntervalId);
      this.checkIntervalId = null;
      console.log('⏸️ Stopped checking notifications');
    }
  }

  async checkNow() {
    if (this.isChecking) return;
    
    this.isChecking = true;
    
    try {
      const response = await fetch('/user/notifications/list');
      const data = await response.json();
      
      if (data.success && data.notifications && data.notifications.length > 0) {
        const latestNotification = data.notifications[0];
        
        // Check if this is a new notification
        if (latestNotification.id > this.lastNotificationId) {
          this.lastNotificationId = latestNotification.id;
          this.showNotification(latestNotification);
        }
      }
    } catch (error) {
      console.error('Error checking notifications:', error);
    } finally {
      this.isChecking = false;
    }
  }

  showNotification(notification) {
    console.log('📬 New notification:', notification);

    // Get notification details
    const { type, message, order_id } = notification;
    
    let title = '🔔 حلا للحلويات';
    let icon = '📦';
    
    if (type === 'order_accepted') {
      title = '✅ تم قبول طلبك';
      icon = '✅';
    } else if (type === 'order_rejected') {
      title = '❌ تم رفض طلبك';
      icon = '❌';
    } else if (type === 'invoice_created') {
      title = '🧾 فاتورة جديدة';
      icon = '🧾';
    } else if (type === 'payment_received') {
      title = '💰 تم استلام دفعة';
      icon = '💰';
    }

    // Play sound
    this.playSound();

    // Vibrate if supported
    if ('vibrate' in navigator) {
      navigator.vibrate([200, 100, 200, 100, 200]);
    }

    // Show browser notification
    if (this.permissionGranted) {
      const browserNotification = new Notification(title, {
        body: message || 'لديك إشعار جديد',
        icon: '/static/icon-192.svg',
        badge: '/static/icon-192.svg',
        tag: `notification-${notification.id}`,
        requireInteraction: true,
        vibrate: [200, 100, 200, 100, 200],
        dir: 'rtl',
        lang: 'ar'
      });

      browserNotification.onclick = () => {
        window.focus();
        if (order_id) {
          window.location.href = '/user/orders';
        }
        browserNotification.close();
      };

      // Auto close after 10 seconds
      setTimeout(() => browserNotification.close(), 10000);
    }

    // Show in-app notification
    this.showInAppNotification(icon, title, message);

    // Update badge if exists
    this.updateBadge();
  }

  showInAppNotification(icon, title, message) {
    // Create floating notification
    const notifEl = document.createElement('div');
    notifEl.className = 'floating-notification';
    notifEl.innerHTML = `
      <div style="display: flex; align-items: center; gap: 12px;">
        <div style="font-size: 2em;">${icon}</div>
        <div style="flex: 1;">
          <div style="font-weight: bold; margin-bottom: 4px;">${title}</div>
          <div style="font-size: 0.9em; opacity: 0.9;">${message}</div>
        </div>
        <button onclick="this.parentElement.parentElement.remove()" style="background: none; border: none; font-size: 1.5em; cursor: pointer; opacity: 0.6;">×</button>
      </div>
    `;

    document.body.appendChild(notifEl);

    // Auto remove after 8 seconds
    setTimeout(() => {
      notifEl.style.opacity = '0';
      setTimeout(() => notifEl.remove(), 300);
    }, 8000);
  }

  updateBadge() {
    const badge = document.getElementById('notifBadge');
    if (badge) {
      fetch('/user/notifications/count')
        .then(r => r.json())
        .then(data => {
          const count = data.count || 0;
          if (count > 0) {
            badge.textContent = count;
            badge.style.display = 'flex';
          } else {
            badge.style.display = 'none';
          }
        });
    }
  }
}

// Auto-initialize when DOM is ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    if (typeof window.notificationHandler === 'undefined') {
      window.notificationHandler = new NotificationHandler();
      window.notificationHandler.init();
    }
  });
} else {
  if (typeof window.notificationHandler === 'undefined') {
    window.notificationHandler = new NotificationHandler();
    window.notificationHandler.init();
  }
}
