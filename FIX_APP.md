# إصلاح app.py

## المشكلة:
السطر 3300-3307 يحتوي على عدة CREATE TABLE statements في execute واحد.

## الحل:
ابحث عن السطر 3300 في app.py:

```python
conn.execute('''CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            image_path TEXT,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            is_active BOOLEAN DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS product_variants (
```

واستبدله بـ:

```python
conn.execute('''CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            image_path TEXT,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            is_active BOOLEAN DEFAULT 1
        )''')
    
    conn.execute('''CREATE TABLE IF NOT EXISTS product_variants (
```

## ملاحظة:
افصل كل CREATE TABLE بـ `conn.execute()` منفصل!

بعد الإصلاح، شغل:
```bash
python app.py
```

يجب أن يعمل بدون أخطاء!
