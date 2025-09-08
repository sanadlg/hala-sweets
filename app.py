import os
import sqlite3
from datetime import datetime
from flask import Flask, g, render_template, request, redirect, url_for, send_from_directory, jsonify, Response, flash
from werkzeug.utils import secure_filename
from queue import Queue


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, 'app.db')
UPLOAD_FOLDER = os.path.join('static', 'uploads')
ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}


def create_app() -> Flask:
    app = Flask(__name__, static_folder='static', template_folder='templates')
    app.config['SECRET_KEY'] = 'change-this-in-production'
    app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

    # Ensure upload folder exists
    os.makedirs(os.path.join(BASE_DIR, UPLOAD_FOLDER), exist_ok=True)

    # SSE subscribers (each is a Queue of string payloads)
    app.sse_subscribers = []  # type: ignore[attr-defined]

    @app.before_request
    def before_request() -> None:
        g.db = get_db()

    @app.teardown_appcontext
    def close_connection(exception) -> None:  # type: ignore[no-untyped-def]
        db = getattr(g, 'db', None)
        if db is not None:
            db.close()

    @app.route('/')
    def index():
        return redirect(url_for('order'))

    # ----- Admin: Categories -----
    @app.route('/admin/categories', methods=['GET', 'POST'])
    def admin_categories():
        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            if name:
                g.db.execute('INSERT INTO categories(name) VALUES (?)', (name,))
                g.db.commit()
                flash('تمت إضافة التصنيف', 'success')
            return redirect(url_for('admin_categories'))

        categories = query_all('SELECT id, name FROM categories ORDER BY id DESC')
        return render_template('admin_categories.html', categories=categories)

    @app.route('/admin/categories/<int:category_id>/delete', methods=['POST'])
    def admin_delete_category(category_id: int):
        g.db.execute('DELETE FROM categories WHERE id = ?', (category_id,))
        g.db.execute('UPDATE products SET category_id = NULL WHERE category_id = ?', (category_id,))
        g.db.commit()
        flash('تم حذف التصنيف', 'info')
        return redirect(url_for('admin_categories'))

    # ----- Admin: Products -----
    @app.route('/admin/products', methods=['GET', 'POST'])
    def admin_products():
        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            price = request.form.get('price', '').strip()
            category_id = request.form.get('category_id', '').strip() or None
            image_path = None

            # Handle upload
            file = request.files.get('image')
            if file and file.filename:
                filename = secure_filename(file.filename)
                ext = os.path.splitext(filename)[1].lower()
                if ext not in ALLOWED_EXTENSIONS:
                    flash('نوع الصورة غير مسموح', 'danger')
                    return redirect(url_for('admin_products'))
                ts = datetime.utcnow().strftime('%Y%m%d%H%M%S%f')
                stored_name = f"{ts}{ext}"
                save_path = os.path.join(BASE_DIR, UPLOAD_FOLDER, stored_name)
                file.save(save_path)
                image_path = os.path.join(UPLOAD_FOLDER, stored_name).replace('\\', '/')

            try:
                price_val = float(price) if price else 0.0
            except ValueError:
                flash('السعر غير صالح', 'danger')
                return redirect(url_for('admin_products'))

            g.db.execute(
                'INSERT INTO products(name, price, image_path, category_id) VALUES (?, ?, ?, ?)',
                (name, price_val, image_path, int(category_id) if category_id else None),
            )
            g.db.commit()
            flash('تمت إضافة المنتج', 'success')
            return redirect(url_for('admin_products'))

        categories = query_all('SELECT id, name FROM categories ORDER BY name ASC')
        products = query_all(
            'SELECT p.id, p.name, p.price, p.image_path, c.name as category_name '\
            'FROM products p LEFT JOIN categories c ON p.category_id = c.id ORDER BY p.id DESC'
        )
        return render_template('admin_products.html', categories=categories, products=products)

    @app.route('/admin/products/<int:product_id>/delete', methods=['POST'])
    def admin_delete_product(product_id: int):
        row = query_one('SELECT image_path FROM products WHERE id = ?', (product_id,))
        if row and row['image_path']:
            try:
                os.remove(os.path.join(BASE_DIR, row['image_path']))
            except OSError:
                pass
        g.db.execute('DELETE FROM products WHERE id = ?', (product_id,))
        g.db.commit()
        flash('تم حذف المنتج', 'info')
        return redirect(url_for('admin_products'))

    # ----- Branch Order UI -----
    @app.route('/order', methods=['GET'])
    def order():
        categories = query_all('SELECT id, name FROM categories ORDER BY name')
        # Load products grouped by category
        products = query_all('SELECT id, name, price, image_path, category_id FROM products ORDER BY name')
        cat_to_products = {}
        for p in products:
            cat_to_products.setdefault(p['category_id'], []).append(p)
        return render_template('order.html', categories=categories, cat_to_products=cat_to_products)

    @app.route('/order', methods=['POST'])
    def submit_order():
        branch_name = request.form.get('branch_name', '').strip()
        items = []
        for key, value in request.form.items():
            if key.startswith('qty_'):
                product_id = int(key.split('_', 1)[1])
                try:
                    qty = int(value)
                except ValueError:
                    qty = 0
                if qty > 0:
                    items.append((product_id, qty))

        if not branch_name or not items:
            flash('يجب إدخال اسم المحل واختيار كميات المنتجات', 'danger')
            return redirect(url_for('order'))

        cur = g.db.cursor()
        cur.execute('INSERT INTO orders(branch_name, created_at) VALUES (?, ?)', (branch_name, datetime.utcnow().isoformat()))
        order_id = cur.lastrowid

        # Fetch product prices
        price_map = {r['id']: r['price'] for r in query_all('SELECT id, price FROM products WHERE id IN (%s)' % ','.join(['?']*len(items)), tuple(pid for pid, _ in items))} if items else {}

        for product_id, qty in items:
            cur.execute('INSERT INTO order_items(order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)',
                        (order_id, product_id, qty, float(price_map.get(product_id, 0.0))))

        g.db.commit()

        # Notify factory via SSE
        push_sse_event(app, {
            'type': 'new_order',
            'order_id': order_id,
            'branch_name': branch_name,
            'created_at': datetime.utcnow().isoformat()
        })

        flash('تم إرسال الطلب بنجاح', 'success')
        return redirect(url_for('order'))

    # ----- Factory Dashboard -----
    @app.route('/dashboard')
    def dashboard():
        recent = query_all(
            'SELECT o.id, o.branch_name, o.created_at, '\
            '(SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.id) AS items_count '\
            'FROM orders o ORDER BY o.id DESC LIMIT 20'
        )
        return render_template('dashboard.html', recent_orders=recent)

    # ----- Reports: Branch invoice-like summary -----
    @app.route('/reports/branch')
    def report_branch():
        # Distinct branches for filter
        branches = [r['branch_name'] for r in query_all('SELECT DISTINCT branch_name FROM orders ORDER BY branch_name')]
        branch = request.args.get('branch') or (branches[0] if branches else '')
        selected_date = request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')

        rows = []
        totals = { 'grand_qty': 0, 'grand_total': 0.0 }
        if branch:
            rows = query_all(
                'SELECT c.name AS category_name, p.name AS product_name, '
                'SUM(oi.quantity) AS total_qty, '
                'SUM(oi.quantity * oi.unit_price) AS total_amount '
                'FROM orders o '
                'JOIN order_items oi ON oi.order_id = o.id '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN categories c ON c.id = p.category_id '
                'WHERE o.branch_name = ? AND substr(o.created_at,1,10) = ? '
                'GROUP BY c.name, p.name '
                'ORDER BY c.name, p.name',
                (branch, selected_date)
            )
            for r in rows:
                totals['grand_qty'] += int(r['total_qty'] or 0)
                totals['grand_total'] += float(r['total_amount'] or 0.0)

        # Group rows by category for rendering
        cat_map = {}
        for r in rows:
            cat_map.setdefault(r['category_name'] or 'بدون تصنيف', []).append(r)

        return render_template('report_branch.html', branches=branches, selected_branch=branch, selected_date=selected_date, grouped=cat_map, totals=totals)

    @app.route('/reports/branch/export')
    def report_branch_export():
        import csv
        import io
        branch = request.args.get('branch', '').strip()
        day = request.args.get('date', '').strip()
        if not branch:
            return jsonify({'error': 'branch_required'}), 400
        if not day:
            day = datetime.utcnow().strftime('%Y-%m-%d')
        rows = query_all(
            'SELECT COALESCE(c.name, "بدون تصنيف") AS category_name, p.name AS product_name, '
            'SUM(oi.quantity) AS total_qty, '
            'SUM(oi.quantity * oi.unit_price) AS total_amount '
            'FROM orders o '
            'JOIN order_items oi ON oi.order_id = o.id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN categories c ON c.id = p.category_id '
            'WHERE o.branch_name = ? AND substr(o.created_at,1,10) = ? '
            'GROUP BY c.name, p.name '
            'ORDER BY c.name, p.name',
            (branch, day)
        )

        output = io.StringIO()
        # Add BOM for Excel to recognize UTF-8
        output.write('\ufeff')
        writer = csv.writer(output)
        writer.writerow(['الفرع', branch])
        writer.writerow(['التاريخ', day])
        writer.writerow(['التصنيف', 'المنتج', 'الكمية', 'القيمة'])
        grand_qty = 0
        grand_total = 0.0
        for r in rows:
            qty = int(r['total_qty'] or 0)
            total = float(r['total_amount'] or 0.0)
            grand_qty += qty
            grand_total += total
            writer.writerow([r['category_name'] or 'بدون تصنيف', r['product_name'], qty, f"{total:.2f}"])
        writer.writerow([])
        writer.writerow(['الإجمالي', '', grand_qty, f"{grand_total:.2f}"])

        csv_data = output.getvalue()
        return Response(
            csv_data,
            mimetype='text/csv; charset=utf-8',
            headers={
                'Content-Disposition': f'attachment; filename="report_{branch}_{day}.csv"'
            }
        )

    @app.route('/api/orders/<int:order_id>')
    def api_order_details(order_id: int):
        order = query_one('SELECT id, branch_name, created_at FROM orders WHERE id = ?', (order_id,))
        if not order:
            return jsonify({'error': 'not_found'}), 404
        items = query_all(
            'SELECT p.name, oi.quantity, oi.unit_price FROM order_items oi '\
            'JOIN products p ON p.id = oi.product_id WHERE oi.order_id = ?',
            (order_id,)
        )
        return jsonify({'order': dict(order), 'items': [dict(i) for i in items]})

    # ----- SSE Events -----
    @app.route('/events')
    def sse_events():
        q: Queue[str] = Queue()
        app.sse_subscribers.append(q)  # type: ignore[attr-defined]

        def stream():
            try:
                # Send a ping to open the stream on some proxies
                yield 'event: ping\ndata: {}\n\n'
                while True:
                    data = q.get()
                    yield f"data: {data}\n\n"
            finally:
                try:
                    app.sse_subscribers.remove(q)  # type: ignore[attr-defined]
                except ValueError:
                    pass

        return Response(stream(), mimetype='text/event-stream')

    # Static uploaded files served by Flask static; helper if needed
    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename: str):
        return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

    return app


def push_sse_event(app: Flask, payload: dict) -> None:
    import json
    serialized = json.dumps(payload, ensure_ascii=False)
    # Broadcast to all subscribers
    stale = []
    for q in getattr(app, 'sse_subscribers', []):  # type: ignore[attr-defined]
        try:
            q.put_nowait(serialized)
        except Exception:
            stale.append(q)
    # Cleanup
    for q in stale:
        try:
            app.sse_subscribers.remove(q)  # type: ignore[attr-defined]
        except ValueError:
            pass


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)
    return conn


def query_all(sql: str, params: tuple = ()):
    cur = g.db.execute(sql, params)
    return cur.fetchall()


def query_one(sql: str, params: tuple = ()):  # returns sqlite3.Row or None
    cur = g.db.execute(sql, params)
    return cur.fetchone()


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute('PRAGMA foreign_keys = ON;')
    conn.executescript(
        '''
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            image_path TEXT,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            branch_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );
        '''
    )
    conn.commit()


if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)


