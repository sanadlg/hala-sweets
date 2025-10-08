# تشخيص مشكلة عدم ظهور الأصناف في الكاشير

## المشكلة:
الأصناف المستلمة من الشيف لا تظهر في شاشة الكاشير (POS)

---

## الأسباب المحتملة:

### 1. **المشرف لم يستلم الأصناف بعد**
- تأكد من أن المشرف قام بالفعل باستلام الأصناف من الشيف
- الخطوات:
  1. سجل دخول كمشرف
  2. اذهب لحساب الشيف
  3. أدخل الكميات المستلمة
  4. اضغط "حفظ"

### 2. **التاريخ غير متطابق**
- الاستعلام يبحث عن الأصناف المستلمة **اليوم** فقط
- إذا تم الاستلام في يوم سابق، لن يظهر

### 3. **الطلب ليس بحالة "accepted"**
- تأكد من أن المسؤول قبل الطلب أولاً

---

## خطوات التشخيص:

### الخطوة 1: التحقق من وجود بيانات في item_receipts

افتح قاعدة البيانات وتحقق:

```sql
-- فتح قاعدة البيانات
sqlite3 app.db

-- عرض جميع الاستلامات
SELECT 
    ir.id,
    ir.receipt_date,
    u.full_name as customer_name,
    p.name as product_name,
    ir.received_quantity
FROM item_receipts ir
JOIN order_items oi ON oi.id = ir.order_item_id
JOIN orders o ON o.id = oi.order_id
JOIN users u ON u.id = o.user_id
JOIN products p ON p.id = oi.product_id
ORDER BY ir.receipt_date DESC
LIMIT 10;

-- عرض الاستلامات اليوم فقط
SELECT 
    ir.id,
    ir.receipt_date,
    u.full_name as customer_name,
    p.name as product_name,
    ir.received_quantity
FROM item_receipts ir
JOIN order_items oi ON oi.id = ir.order_item_id
JOIN orders o ON o.id = oi.order_id
JOIN users u ON u.id = o.user_id
JOIN products p ON p.id = oi.product_id
WHERE substr(ir.receipt_date,1,10) = date('now')
ORDER BY ir.receipt_date DESC;
```

---

### الخطوة 2: التحقق من حالة الطلبات

```sql
-- عرض الطلبات المقبولة
SELECT 
    o.id,
    o.status,
    o.created_at,
    u.full_name as customer_name
FROM orders o
JOIN users u ON u.id = o.user_id
WHERE o.status = 'accepted'
ORDER BY o.created_at DESC
LIMIT 10;
```

---

### الخطوة 3: التحقق من الزبائن في POS

```sql
-- نفس الاستعلام الذي يستخدمه POS
SELECT 
    u.id as user_id, 
    u.full_name as customer_name,
    COUNT(DISTINCT o.id) as orders_count,
    SUM(ir.received_quantity) as total_received_qty,
    SUM(ir.difference_quantity) as total_diff_qty
FROM item_receipts ir
JOIN order_items oi ON oi.id = ir.order_item_id
JOIN orders o ON o.id = oi.order_id
JOIN users u ON u.id = o.user_id
WHERE substr(ir.receipt_date,1,10) = date('now')
GROUP BY u.id, u.full_name
ORDER BY u.full_name;
```

---

## الحلول:

### الحل 1: تأكد من سير العمل الصحيح

1. **الزبون:** يقدم طلب
2. **الشيف:** يقبل الطلب
3. **المشرف:** يستلم الأصناف من الشيف ← **هذه الخطوة مهمة!**
4. **الكاشير:** يرى الزبون في القائمة

---

### الحل 2: إذا كانت المشكلة في التاريخ

إذا كنت تريد عرض جميع الأصناف المستلمة (بغض النظر عن التاريخ)، يمكن تعديل الاستعلام:

**في `app.py` - دالة `pos_api_customers_today()`:**

```python
# بدلاً من:
'WHERE substr(ir.receipt_date,1,10) = ? '

# استخدم:
'WHERE ir.receipt_date >= date("now", "-7 days") '  # آخر 7 أيام
```

---

### الحل 3: إضافة فلتر تاريخ في الواجهة

يمكن إضافة خيار لاختيار نطاق تاريخ:
- اليوم فقط
- آخر 3 أيام
- آخر أسبوع
- جميع الأصناف المستلمة

---

## اختبار سريع:

### السيناريو الكامل:

1. **كزبون:**
   ```
   - سجل دخول
   - اختر منتجات
   - أرسل الطلب
   ```

2. **كشيف:**
   ```
   - سجل دخول
   - اذهب للطلبات
   - اضغط "قبول" على الطلب
   ```

3. **كمشرف:**
   ```
   - سجل دخول
   - اختر الشيف من القائمة
   - أدخل الكميات المستلمة
   - اضغط "حفظ"
   ✅ يجب أن تظهر رسالة نجاح
   ```

4. **كـ POS:**
   ```
   - سجل دخول
   - ✅ يجب أن يظهر اسم الزبون في القائمة اليمنى
   - اضغط على اسم الزبون
   - ✅ يجب أن تظهر الأصناف المستلمة
   ```

---

## إذا لم تظهر البيانات:

### تحقق من:

1. ✅ **المشرف استلم الأصناف فعلاً؟**
   - افتح قاعدة البيانات
   - تحقق من جدول `item_receipts`
   - يجب أن يكون هناك سجلات

2. ✅ **التاريخ صحيح؟**
   - تحقق من `receipt_date` في `item_receipts`
   - يجب أن يكون تاريخ اليوم

3. ✅ **الطلب مقبول؟**
   - تحقق من `orders.status`
   - يجب أن يكون `"accepted"`

4. ✅ **الشيف مرتبط بالفئة؟**
   - تحقق من جدول `chef_categories`
   - يجب أن يكون الشيف مرتبطاً بفئة المنتج

---

## أوامر SQL مفيدة للتشخيص:

```sql
-- عرض آخر 5 استلامات
SELECT * FROM item_receipts ORDER BY created_at DESC LIMIT 5;

-- عرض الطلبات المقبولة اليوم
SELECT * FROM orders WHERE status = 'accepted' AND date(created_at) = date('now');

-- عرض ارتباطات الشيف بالفئات
SELECT c.full_name as chef_name, cat.name as category_name
FROM chefs c
JOIN chef_categories cc ON cc.chef_id = c.id
JOIN categories cat ON cat.id = cc.category_id;

-- عرض تفاصيل الطلب
SELECT 
    o.id as order_id,
    o.status,
    u.full_name as customer,
    p.name as product,
    oi.quantity,
    ir.received_quantity,
    ir.receipt_date
FROM orders o
JOIN users u ON u.id = o.user_id
JOIN order_items oi ON oi.order_id = o.id
JOIN products p ON p.id = oi.product_id
LEFT JOIN item_receipts ir ON ir.order_item_id = oi.id
WHERE o.id = ?;  -- ضع رقم الطلب هنا
```

---

## الخلاصة:

المشكلة الأكثر احتمالاً هي أن **المشرف لم يستلم الأصناف بعد**.

تأكد من:
1. ✅ الطلب مقبول من الشيف
2. ✅ المشرف استلم الأصناف
3. ✅ التاريخ صحيح (اليوم)

إذا كانت جميع الخطوات صحيحة ولا تزال المشكلة موجودة، أرسل لي:
- نتيجة الاستعلامات SQL أعلاه
- رسائل الخطأ (إن وجدت)
- لقطة شاشة من شاشة POS

---

**تم بواسطة:** Cascade AI Assistant  
**التاريخ:** 2025-10-08
