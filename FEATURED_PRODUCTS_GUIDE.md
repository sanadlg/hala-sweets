# دليل إضافة ميزة "المنتجات المميزة" 🌟

## الفكرة:
إضافة إمكانية تمييز منتجات معينة لتظهر بشكل خاص في شاشة الزبون (مثل: منتجات جديدة، عروض خاصة، إلخ)

---

## الخطوات:

### 1. إضافة عمود `is_featured` في قاعدة البيانات

في Bash Console على PythonAnywhere:
```bash
cd "/home/halatlabat/منظومة طلبيات الفروع"
sqlite3 orders.db
```

ثم:
```sql
ALTER TABLE products ADD COLUMN is_featured INTEGER DEFAULT 0;
.exit
```

---

### 2. إضافة API لتمييز المنتج

أضف هذا الكود في `app.py` بعد route `/admin/products`:

```python
@app.route('/admin/products/<int:product_id>/toggle-featured', methods=['POST'])
def toggle_product_featured(product_id: int):
    if not session.get('admin_id'):
        return jsonify({'success': False, 'message': 'غير مصرح'}), 401
    
    try:
        # Get current status
        product = query_one('SELECT is_featured FROM products WHERE id = ?', (product_id,))
        if not product:
            return jsonify({'success': False, 'message': 'المنتج غير موجود'})
        
        # Toggle status
        new_status = 0 if product['is_featured'] else 1
        g.db.execute('UPDATE products SET is_featured = ? WHERE id = ?', (new_status, product_id))
        g.db.commit()
        
        return jsonify({
            'success': True,
            'is_featured': new_status,
            'message': 'تم تحديث حالة المنتج'
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
```

---

### 3. إضافة زر في صفحة المنتجات (admin_products.html)

ابحث عن:
```html
<button onclick="editProduct(...)">تعديل</button>
```

وأضف بعده:
```html
<button onclick="toggleFeatured({{ product['id'] }}, {{ product.get('is_featured', 0) }})" 
        class="btn" 
        style="background: {{ '#fbbf24' if product.get('is_featured') else '#6b7280' }}; color: white;">
  {{ '⭐ مميز' if product.get('is_featured') else '☆ تمييز' }}
</button>
```

وأضف JavaScript:
```javascript
async function toggleFeatured(productId, currentStatus) {
  try {
    const response = await fetch(`/admin/products/${productId}/toggle-featured`, {
      method: 'POST'
    });
    const data = await response.json();
    
    if (data.success) {
      alert(data.is_featured ? '⭐ تم تمييز المنتج!' : '☆ تم إلغاء التمييز');
      location.reload();
    } else {
      alert('خطأ: ' + data.message);
    }
  } catch (error) {
    alert('خطأ: ' + error);
  }
}
</script>
```

---

### 4. عرض المنتجات المميزة في شاشة الزبون

في `user_orders.html`، أضف قسم "المنتجات المميزة" قبل الفئات:

```html
<!-- Featured Products Section -->
{% set featured_products = products_by_category.get('featured', []) %}
{% if featured_products %}
<div style="background: linear-gradient(135deg, #fbbf24, #f59e0b); padding: 16px; margin: 16px; border-radius: 12px;">
  <h3 style="margin: 0 0 12px 0; color: white; display: flex; align-items: center; gap: 8px;">
    ⭐ منتجات مميزة
  </h3>
  <div style="display: flex; overflow-x: auto; gap: 12px; padding-bottom: 8px;">
    {% for product in featured_products %}
    <div onclick="openProductModal({{ product['id'] }}, '{{ product['name'] }}', {{ product['price'] }}, '{{ product['image_path'] or '' }}')" 
         style="min-width: 140px; background: white; border-radius: 12px; padding: 12px; cursor: pointer; box-shadow: 0 4px 12px rgba(0,0,0,0.1);">
      {% if product['image_path'] %}
      <img src="{{ product['image_path'] }}" style="width: 100%; height: 100px; object-fit: cover; border-radius: 8px; margin-bottom: 8px;">
      {% endif %}
      <div style="font-weight: bold; font-size: 0.9em; margin-bottom: 4px;">{{ product['name'] }}</div>
      <div style="color: #10b981; font-weight: bold;">{{ product['price'] }} د.ل</div>
      <div style="background: #fbbf24; color: white; padding: 4px 8px; border-radius: 4px; font-size: 0.7em; margin-top: 4px; text-align: center;">⭐ مميز</div>
    </div>
    {% endfor %}
  </div>
</div>
{% endif %}
```

---

### 5. تحديث route `/orders` في app.py

ابحث عن:
```python
products_by_category = {}
for cat in categories:
    products = query_all(...)
```

وأضف قبله:
```python
# Get featured products
featured = query_all(
    'SELECT id, name, price, image_path FROM products WHERE is_featured = 1 AND is_active = 1'
)
products_by_category['featured'] = [dict(p) for p in featured]
```

---

## النتيجة:

### في لوحة المسؤول:
- ✅ زر "⭐ مميز" / "☆ تمييز" بجانب كل منتج
- ✅ لون ذهبي للمنتجات المميزة
- ✅ ضغطة واحدة للتمييز/إلغاء التمييز

### في شاشة الزبون:
- ✅ قسم "منتجات مميزة" في الأعلى
- ✅ تصميم جذاب بخلفية ذهبية
- ✅ عرض أفقي قابل للتمرير
- ✅ علامة "⭐ مميز" على كل منتج

---

## استخدامات:

- 🆕 منتجات جديدة
- 🔥 عروض خاصة
- ⭐ الأكثر مبيعاً
- 🎉 منتجات موسمية

---

**ملاحظة:** هذه الميزة لا تؤثر على الوظائف الحالية، فقط تضيف طريقة عرض إضافية!
