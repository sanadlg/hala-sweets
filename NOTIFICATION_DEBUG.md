# 🔍 دليل تشخيص الإشعارات

## ✅ التحديثات المطبقة

### تم إصلاح:
1. ✅ استخدام `/user/notifications/list` بدلاً من `/user/notifications`
2. ✅ إضافة عناوين مخصصة حسب نوع الإشعار
3. ✅ زيادة الاهتزاز: `[200, 100, 200, 100, 200]`
4. ✅ إضافة `requireInteraction: true`
5. ✅ إضافة `dir: 'rtl'` و `lang: 'ar'`
6. ✅ إزالة التعارض مع notification-handler.js

---

## 🧪 خطوات التشخيص

### الخطوة 1: افتح Console (F12)

افتح صفحة `/user/orders` واضغط F12

### الخطوة 2: تحقق من الإذن

في Console، اكتب:
```javascript
console.log('Permission:', Notification.permission);
```

**يجب أن ترى:**
```
Permission: granted
```

**إذا رأيت `denied` أو `default`:**
```javascript
// اطلب الإذن مرة أخرى:
Notification.requestPermission().then(p => console.log('New permission:', p));
```

### الخطوة 3: اختبر API يدوياً

```javascript
// اختبر count endpoint
fetch('/user/notifications/count')
  .then(r => r.json())
  .then(d => console.log('Count:', d));

// اختبر list endpoint
fetch('/user/notifications/list')
  .then(r => r.json())
  .then(d => console.log('List:', d));
```

**يجب أن ترى:**
```javascript
Count: {count: 0}  // أو أي رقم
List: {success: true, notifications: [...]}
```

### الخطوة 4: اختبر الإشعار يدوياً

```javascript
// اختبر إشعار بسيط
if (Notification.permission === 'granted') {
  new Notification('اختبار', {
    body: 'هذا اختبار للإشعارات',
    icon: '/static/icon-192.svg',
    vibrate: [200, 100, 200, 100, 200],
    requireInteraction: true,
    dir: 'rtl',
    lang: 'ar'
  });
  console.log('✅ تم إرسال إشعار اختبار');
} else {
  console.log('❌ الإذن غير ممنوح');
}
```

**ماذا يجب أن يحدث:**
- ✅ يظهر إشعار في شريط الإشعارات
- ✅ يهتز الهاتف (إذا كان هاتف)
- ✅ يبقى الإشعار حتى تضغط عليه

### الخطوة 5: راقب الـ Polling

```javascript
// راقب عمل checkNotifications
let originalCheck = checkNotifications;
checkNotifications = async function() {
  console.log('🔍 Checking notifications...');
  await originalCheck();
  console.log('✅ Check complete');
};
```

**يجب أن ترى كل 15 ثانية:**
```
🔍 Checking notifications...
✅ Check complete
```

---

## 🐛 المشاكل الشائعة والحلول

### المشكلة 1: الإشعارات لا تظهر أبداً

#### السبب المحتمل: الإذن غير ممنوح

**الحل:**
```javascript
// في Console:
Notification.requestPermission().then(permission => {
  console.log('Permission:', permission);
  if (permission === 'granted') {
    console.log('✅ تم منح الإذن');
  } else {
    console.log('❌ تم رفض الإذن - يجب تغيير الإعدادات يدوياً');
  }
});
```

**إذا تم الرفض:**
1. اذهب إلى إعدادات المتصفح
2. ابحث عن "الإشعارات" أو "Notifications"
3. ابحث عن موقعك وغيّر الإذن إلى "السماح"

---

### المشكلة 2: الإشعارات كانت تعمل ثم توقفت

#### السبب المحتمل: Cache قديم

**الحل:**
```javascript
// امسح الـ cache وأعد التحميل
location.reload(true);  // Hard reload
```

أو:
- اضغط Ctrl+Shift+R (Windows)
- اضغط Cmd+Shift+R (Mac)

---

### المشكلة 3: الإشعارات تظهر لكن بدون صوت

#### السبب: إعدادات النظام

**الحل:**
1. **على Android:**
   - Settings → Apps → Chrome/Browser
   - Notifications → تأكد أن الصوت مفعّل

2. **على iOS:**
   - Settings → Notifications → Safari
   - تأكد أن Sounds مفعّل

3. **على الكمبيوتر:**
   - تحقق من إعدادات الصوت في النظام
   - تأكد أن المتصفح لديه إذن الصوت

---

### المشكلة 4: الاهتزاز لا يعمل

#### السبب: المتصفح أو النظام لا يدعم

**التحقق:**
```javascript
if ('vibrate' in navigator) {
  console.log('✅ Vibration supported');
  navigator.vibrate([200, 100, 200]);
} else {
  console.log('❌ Vibration not supported');
}
```

**ملاحظة:**
- iOS Safari **لا يدعم** الاهتزاز
- بعض متصفحات Android قد تحتاج إذن إضافي

---

### المشكلة 5: الإشعارات تظهر متأخرة

#### السبب: الـ Polling كل 15 ثانية

**هذا طبيعي!** النظام يتحقق كل 15 ثانية.

**لتسريعه:**
```javascript
// في Console (مؤقت):
clearInterval(window.checkIntervalId);
window.checkIntervalId = setInterval(checkNotifications, 5000); // كل 5 ثواني
```

**لتسريعه بشكل دائم:**
في `user_orders.html`، غيّر:
```javascript
setInterval(checkNotifications, 15000);  // من 15000
```
إلى:
```javascript
setInterval(checkNotifications, 5000);   // إلى 5000 (5 ثواني)
```

---

## 📊 اختبار كامل

### السيناريو الكامل:

1. **افتح نافذتين:**
   - نافذة 1: مسؤول (`/admin/dashboard`)
   - نافذة 2: زبون (`/user/orders`)

2. **في نافذة الزبون:**
   - افتح Console (F12)
   - تأكد من رؤية: `Permission: granted`

3. **في نافذة المسؤول:**
   - اقبل أو ارفض طلب للزبون

4. **في نافذة الزبون:**
   - خلال 15 ثانية، يجب أن يحدث:
     - ✅ إشعار في شريط الإشعارات
     - ✅ اهتزاز (إذا كان هاتف)
     - ✅ رسالة في Console

---

## 🔬 اختبار متقدم

### اختبر إنشاء إشعار من الخادم:

في PythonAnywhere Python Console:
```python
from app import create_user_notification

# استبدل 1 برقم user_id الحقيقي
create_user_notification(
    user_id=1,
    notif_type='order_accepted',
    message='اختبار من Python Console',
    order_id=123
)
```

**يجب أن يظهر الإشعار خلال 15 ثانية!**

---

## 📝 Checklist للتشخيص

قبل أن تقول "لا يعمل"، تحقق من:

- [ ] `Notification.permission === 'granted'`
- [ ] `/user/notifications/count` يعيد JSON صحيح
- [ ] `/user/notifications/list` يعيد JSON صحيح
- [ ] Console لا يظهر أخطاء حمراء
- [ ] الإشعار اليدوي يعمل (الخطوة 4 أعلاه)
- [ ] الهاتف ليس في الوضع الصامت
- [ ] المتصفح لديه إذن الإشعارات من النظام
- [ ] تم عمل Hard Reload (Ctrl+Shift+R)

---

## 🎯 الخلاصة

### إذا كان كل شيء أخضر في Console:
✅ **النظام يعمل!** المشكلة في إعدادات النظام/المتصفح

### إذا كانت هناك أخطاء حمراء:
❌ **هناك مشكلة في الكود** - أرسل الأخطاء

### إذا كان الإشعار اليدوي يعمل لكن التلقائي لا:
⚠️ **مشكلة في الـ Polling أو API** - تحقق من Server Logs

---

## 📞 معلومات إضافية

### Server Logs في PythonAnywhere:
```bash
tail -f /var/log/yourusername.pythonanywhere.com.server.log
```

ابحث عن:
```
📤 PUSH NOTIFICATION ATTEMPT
User ID: ...
Type: order_accepted
```

إذا رأيت هذا، معناه الخادم يحاول إرسال الإشعار.

---

## ✅ التأكيد النهائي

**النظام الحالي يستخدم:**
- ✅ Polling كل 15 ثانية
- ✅ Browser Notifications API
- ✅ Vibration API
- ✅ لا يحتاج Service Worker معقد
- ✅ لا يحتاج اتصالات خارجية

**يجب أن يعمل على PythonAnywhere بدون مشاكل!**

إذا لم يعمل، المشكلة في:
1. إعدادات المتصفح/النظام
2. الإذن غير ممنوح
3. Cache قديم

**جرّب الاختبار اليدوي (الخطوة 4) أولاً!**
