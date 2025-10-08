# دليل رفع المشروع على PythonAnywhere

## الخطوة 1: إنشاء حساب
1. اذهب إلى: https://www.pythonanywhere.com
2. اضغط "Start running Python online in less than a minute!"
3. سجل حساب مجاني

## الخطوة 2: رفع الملفات

### الطريقة 1: عبر Git (الأفضل)
```bash
# من Bash console
cd ~
git clone https://github.com/yourusername/your-repo.git
cd your-repo
```

### الطريقة 2: رفع يدوي
1. اذهب إلى تبويب "Files"
2. ارفع جميع ملفات المشروع

## الخطوة 3: تثبيت المكتبات
```bash
# من Bash console
pip3.10 install --user flask pywebpush
```

## الخطوة 4: إعداد Web App

1. اذهب إلى تبويب "Web"
2. اضغط "Add a new web app"
3. اختر "Manual configuration"
4. اختر "Python 3.10"

### تعديل WSGI Configuration File:
```python
import sys
import os

# إضافة مسار المشروع
path = '/home/yourusername/your-project-folder'
if path not in sys.path:
    sys.path.append(path)

# استيراد التطبيق
from app import create_app
application = create_app()
```

## الخطوة 5: إعداد Static Files

في صفحة Web:
- URL: `/static/`
- Directory: `/home/yourusername/your-project-folder/static`

## الخطوة 6: إنشاء قاعدة البيانات

```bash
# من Bash console
cd ~/your-project-folder
python3.10 app.py
# سينشئ ملف orders.db تلقائياً
```

## الخطوة 7: إعداد Push Notifications (اختياري)

### توليد VAPID Keys:
```bash
python3.10 generate_vapid_keys.py
```

### تحديث الكود:
1. انسخ Public Key → ضعه في `templates/base.html`
2. انسخ Private Key → ضعه في `app.py`

## الخطوة 8: إعادة تحميل التطبيق

1. اذهب إلى تبويب "Web"
2. اضغط الزر الأخضر "Reload"

## الخطوة 9: اختبار التطبيق

افتح: `https://yourusername.pythonanywhere.com`

---

## ⚠️ ملاحظات مهمة:

### 1. Server-Sent Events (SSE)
SSE قد لا تعمل على الخطة المجانية. لتعطيلها:

في `templates/dashboard.html`، احذف أو علق:
```javascript
// setInterval(poll, 5000);  // تعطيل polling
```

### 2. حجم قاعدة البيانات
- راقب حجم `orders.db`
- احذف الطلبات القديمة بانتظام

### 3. الصور
- المساحة محدودة (512 MB)
- فكر في استخدام Cloudinary للصور

### 4. النسخ الاحتياطي
```bash
# تحميل نسخة احتياطية من قاعدة البيانات
# من تبويب Files، حمل orders.db
```

---

## 🚀 بدائل PythonAnywhere:

### Railway (موصى به)
- ✅ خطة مجانية جيدة
- ✅ سهل الاستخدام
- ✅ دعم Git مباشر
- الموقع: https://railway.app

### Render
- ✅ خطة مجانية
- ✅ HTTPS تلقائي
- ⚠️ قد يتوقف بعد فترة من عدم الاستخدام
- الموقع: https://render.com

### Heroku
- ❌ لا توجد خطة مجانية
- ✅ ممتاز للإنتاج
- الموقع: https://heroku.com

---

## 📞 الدعم

إذا واجهت مشاكل:
1. تحقق من "Error log" في تبويب Web
2. تحقق من "Server log"
3. اسأل في منتدى PythonAnywhere

---

## ✅ قائمة التحقق النهائية:

- [ ] تم رفع جميع الملفات
- [ ] تم تثبيت المكتبات
- [ ] تم إعداد WSGI
- [ ] تم إعداد Static Files
- [ ] تم إنشاء قاعدة البيانات
- [ ] تم اختبار تسجيل الدخول
- [ ] تم اختبار إنشاء طلب
- [ ] تم اختبار Push Notifications (اختياري)

**مبروك! تطبيقك الآن على الإنترنت! 🎉**
