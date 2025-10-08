# نظام إغلاق الفاتورة

## التاريخ: 2025-10-08

---

## 🎯 **الهدف:**

تنفيذ نظام إغلاق الفاتورة بحيث:
1. **قبل الإغلاق:** زر "🔒 إغلاق الفاتورة" - يفتح شاشة معالجة الدفع
2. **بعد الإغلاق:** زر "🖨️ طباعة" - يفتح صفحة الطباعة مباشرة
3. **منع التكرار:** لا يمكن معالجة الدفع مرتين
4. **منع الاستلام:** المشرف لا يمكنه استلام أصناف بعد إغلاق الفاتورة

---

## 📊 **التغييرات في قاعدة البيانات:**

### حقل جديد في جدول `users`:

```sql
ALTER TABLE users ADD COLUMN invoice_closed_date TEXT;
```

**الغرض:**
- تخزين تاريخ ووقت إغلاق الفاتورة
- `NULL` = الفاتورة مفتوحة
- `NOT NULL` = الفاتورة مغلقة

---

## 🔄 **سير العمل الكامل:**

### 1️⃣ **قبل الإغلاق (الفاتورة مفتوحة)**

#### في شاشة POS:
```
┌─────────────────────────────┐
│ اسم الزبون                 │
│ 3 طلب • مستلم 50 • فرق 5   │
│                             │
│  [🔒 إغلاق الفاتورة]       │ ← زر أحمر
└─────────────────────────────┘
```

#### عند الضغط:
- يفتح صفحة `/pos/daily-invoice/{user_id}`
- تظهر الأصناف المستلمة
- يظهر نموذج معالجة الدفع
- يمكن اختيار (نقدي/آجل)

---

### 2️⃣ **عملية الإغلاق**

#### عند معالجة الدفع:
1. حساب الإجمالي
2. تحديث رصيد الزبون
3. حفظ الفاتورة في `daily_invoices`
4. **تسجيل الإغلاق:**
   ```sql
   UPDATE users 
   SET invoice_closed_date = '2025-10-08T02:00:00'
   WHERE id = {user_id}
   ```
5. فتح صفحة الطباعة تلقائياً
6. إغلاق نافذة الفاتورة

---

### 3️⃣ **بعد الإغلاق (الفاتورة مغلقة)**

#### في شاشة POS:
```
┌─────────────────────────────┐
│ اسم الزبون  [مغلقة]        │ ← علامة خضراء
│ 3 طلب • مستلم 50 • فرق 5   │
│                             │
│  [🖨️ طباعة]                │ ← زر أخضر
└─────────────────────────────┘
```

#### عند الضغط:
- يفتح صفحة الطباعة مباشرة
- `/pos/daily-invoice/{user_id}/print`
- **لا يمكن** معالجة الدفع مرة أخرى

---

### 4️⃣ **منع المشرف من الاستلام**

#### قبل الإغلاق:
```
✅ المشرف يمكنه استلام الأصناف
✅ يمكن تعديل الكميات المستلمة
✅ يمكن إضافة ملاحظات
```

#### بعد الإغلاق:
```
❌ المشرف لا يمكنه استلام أصناف جديدة
❌ رسالة: "لا يمكن استلام أصناف لهذا الزبون - الفاتورة مغلقة من قبل الكاشير"
```

---

## 💻 **التغييرات في الكود:**

### 1. قاعدة البيانات (`app.py`)

```python
# إضافة الحقل
try:
    conn.execute('ALTER TABLE users ADD COLUMN invoice_closed_date TEXT;')
except sqlite3.OperationalError:
    pass
```

---

### 2. API - جلب الزبائن (`app.py`)

```python
customers_today = query_all(
    'SELECT u.id as user_id, u.full_name as customer_name, '
    'COUNT(DISTINCT o.id) as orders_count, '
    'SUM(ir.received_quantity) as total_received_qty, '
    'SUM(ir.difference_quantity) as total_diff_qty, '
    'u.invoice_closed_date '  # ← إضافة الحقل
    'FROM item_receipts ir '
    'JOIN order_items oi ON oi.id = ir.order_item_id '
    'JOIN orders o ON o.id = oi.order_id '
    'JOIN users u ON u.id = o.user_id '
    'WHERE substr(ir.receipt_date,1,10) = ? '
    'GROUP BY u.id, u.full_name, u.invoice_closed_date '
    'ORDER BY u.full_name',
    (date_str,)
)
```

---

### 3. معالجة الدفع (`app.py`)

```python
# بعد تحديث الرصيد
g.db.execute(
    'UPDATE users SET invoice_closed_date = ? WHERE id = ?',
    (datetime.now(UTC).isoformat(), user_id)
)
g.db.commit()
```

---

### 4. منع الاستلام (`app.py`)

```python
# في دالة supervisor_receive_item
order_item = query_one(
    'SELECT oi.id, oi.quantity, oi.order_id, p.name as product_name, '
    'p.category_id, c.full_name as chef_name, c.id as chef_id, '
    'o.user_id, u.invoice_closed_date '  # ← جلب حالة الإغلاق
    'FROM order_items oi '
    'JOIN orders o ON o.id = oi.order_id '
    'JOIN users u ON u.id = o.user_id '
    # ... باقي الاستعلام
)

# التحقق
if order_item['invoice_closed_date']:
    return jsonify({
        'success': False, 
        'message': 'لا يمكن استلام أصناف لهذا الزبون - الفاتورة مغلقة من قبل الكاشير'
    })
```

---

### 5. واجهة POS (`pos_dashboard.html`)

```javascript
function renderCustomers(customers) {
  customers.forEach(c => {
    const isClosed = c.invoice_closed_date ? true : false;
    const buttonText = isClosed ? '🖨️ طباعة' : '🔒 إغلاق الفاتورة';
    const buttonStyle = isClosed 
      ? 'background: #10b981; color: white;' 
      : 'background: #ef4444; color: white;';
    
    // عرض علامة "مغلقة"
    ${isClosed ? '<span style="background: #10b981; color: white; padding: 2px 6px; border-radius: 4px; font-size: 0.7em;">مغلقة</span>' : ''}
    
    // الزر
    <button onclick="openDailyInvoice(${c.user_id}, ${isClosed})" 
            style="${buttonStyle}">
      ${buttonText}
    </button>
  });
}

function openDailyInvoice(userId, isClosed) {
  const dateVal = document.getElementById('posDateFilter').value;
  if (isClosed) {
    // فتح صفحة الطباعة مباشرة
    window.open(`/pos/daily-invoice/${userId}/print?date=${dateVal}`, '_blank');
  } else {
    // فتح صفحة الفاتورة للإغلاق
    window.open(`/pos/daily-invoice/${userId}?date=${dateVal}`, '_blank');
  }
}
```

---

### 6. صفحة الفاتورة (`pos_daily_invoice.html`)

```html
<!-- إذا لم تكن مغلقة - عرض نموذج الدفع -->
{% if not user.invoice_closed_date %}
  <div class="card">
    <h3>🔒 إغلاق الفاتورة ومعالجة الدفع</h3>
    <form id="paymentForm">
      <!-- نموذج الدفع -->
    </form>
  </div>
{% else %}
  <!-- إذا كانت مغلقة - عرض رسالة -->
  <div class="card" style="background: #d1fae5; border: 2px solid #10b981;">
    <div style="text-align: center; padding: 40px;">
      <div style="font-size: 3em;">✅</div>
      <h3 style="color: #10b981;">الفاتورة مغلقة</h3>
      <p style="color: #059669;">تم إغلاق الفاتورة ومعالجة الدفع بنجاح</p>
      <button onclick="window.print()" class="btn primary">
        🖨️ طباعة الفاتورة
      </button>
    </div>
  </div>
{% endif %}
```

---

## 🎨 **التصميم البصري:**

### الألوان:

| الحالة | اللون | الاستخدام |
|--------|-------|-----------|
| مفتوحة | 🔴 أحمر (#ef4444) | زر "إغلاق الفاتورة" |
| مغلقة | 🟢 أخضر (#10b981) | زر "طباعة" + علامة "مغلقة" |
| حدود | 🔵 أزرق (#3b82f6) | الفاتورة المفتوحة |
| حدود | 🟢 أخضر (#10b981) | الفاتورة المغلقة |

---

## 🧪 **سيناريو الاختبار:**

### الخطوة 1: التحضير
```
1. المشرف يستلم أصناف من الشيف
2. الأصناف تظهر في POS
3. الزبون يظهر في القائمة
4. الزر: "🔒 إغلاق الفاتورة" (أحمر)
```

### الخطوة 2: الإغلاق
```
1. الكاشير يضغط "إغلاق الفاتورة"
2. تفتح صفحة الفاتورة
3. يختار طريقة الدفع (نقدي/آجل)
4. يضغط "معالجة الدفع"
5. ✅ تفتح صفحة الطباعة تلقائياً
6. ✅ النافذة تغلق بعد ثانية
```

### الخطوة 3: التحقق من الإغلاق
```
1. العودة لشاشة POS
2. ✅ الزبون يظهر مع علامة "مغلقة" (خضراء)
3. ✅ الزر تغير إلى "🖨️ طباعة" (أخضر)
4. ✅ الحدود تغيرت للأخضر
```

### الخطوة 4: محاولة الطباعة
```
1. الضغط على "طباعة"
2. ✅ تفتح صفحة الطباعة مباشرة
3. ✅ لا يظهر نموذج الدفع
4. ✅ تظهر رسالة "الفاتورة مغلقة"
```

### الخطوة 5: محاولة الاستلام
```
1. سجل دخول كمشرف
2. حاول استلام صنف للزبون نفسه
3. ❌ رسالة خطأ: "لا يمكن استلام أصناف - الفاتورة مغلقة"
4. ✅ لا يتم الحفظ
```

---

## ⚠️ **ملاحظات مهمة:**

### 1. الإغلاق نهائي
- بمجرد إغلاق الفاتورة، **لا يمكن** إعادة فتحها
- لا يمكن تعديل الدفع
- لا يمكن إضافة أصناف جديدة

### 2. الأصناف المستلمة قبل الإغلاق
- الأصناف التي تم استلامها **قبل** الإغلاق تظهر في الفاتورة
- الأصناف التي لم يتم استلامها **لن تظهر**

### 3. إعادة فتح الفاتورة (للمطورين فقط)
```sql
-- إذا احتجت لإعادة فتح فاتورة (للطوارئ فقط!)
UPDATE users SET invoice_closed_date = NULL WHERE id = {user_id};
```

---

## 📋 **الملفات المعدلة:**

1. ✅ `app.py` - Backend logic
2. ✅ `templates/pos_dashboard.html` - واجهة POS
3. ✅ `templates/pos_daily_invoice.html` - صفحة الفاتورة

---

## 🎉 **الفوائد:**

1. ✅ **منع التكرار** - لا يمكن معالجة الدفع مرتين
2. ✅ **منع الأخطاء** - لا يمكن إضافة أصناف بعد الإغلاق
3. ✅ **وضوح الحالة** - يمكن معرفة الفواتير المغلقة بسهولة
4. ✅ **سهولة الطباعة** - زر مباشر للطباعة بعد الإغلاق
5. ✅ **تتبع أفضل** - تاريخ الإغلاق مسجل

---

## 🔮 **تحسينات مستقبلية (اختيارية):**

### 1. تقرير الفواتير المغلقة
```sql
SELECT 
    u.full_name,
    u.invoice_closed_date,
    di.total_amount,
    di.paid_amount
FROM users u
JOIN daily_invoices di ON di.user_id = u.id
WHERE u.invoice_closed_date IS NOT NULL
ORDER BY u.invoice_closed_date DESC;
```

### 2. إحصائيات
- عدد الفواتير المغلقة اليوم
- إجمالي المبالغ المحصلة
- متوسط وقت الإغلاق

### 3. صلاحيات
- فقط المدير يمكنه إعادة فتح الفاتورة
- سجل التعديلات (audit log)

---

**تم بواسطة:** Cascade AI Assistant  
**التاريخ:** 2025-10-08  
**الحالة:** ✅ تم التنفيذ بنجاح - جاهز للاختبار

**ملاحظة:** هذه ميزة مهمة تمنع الأخطاء وتحسن سير العمل!
