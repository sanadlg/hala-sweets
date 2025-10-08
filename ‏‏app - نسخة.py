import os
import sqlite3
from datetime import datetime
from flask import Flask, g, render_template, request, redirect, url_for, send_from_directory, jsonify, Response, flash, session
from werkzeug.utils import secure_filename
try:
    from flask_compress import Compress
except Exception:
    Compress = None  # type: ignore
from queue import Queue
import json
import threading
from datetime import timedelta


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, 'app.db')

# Global queues for real-time notifications
admin_notifications = Queue()
chef_notifications = Queue()

# Simple in-process cache
_SIMPLE_CACHE = {}

def cache_get(key: str, ttl_seconds: int):
    entry = _SIMPLE_CACHE.get(key)
    if not entry:
        return None
    value, ts = entry
    try:
        if (datetime.utcnow() - ts).total_seconds() <= ttl_seconds:
            return value
    except Exception:
        return None
    return None

def cache_set(key: str, value) -> None:
    _SIMPLE_CACHE[key] = (value, datetime.utcnow())

def send_notification(queue, data):
    """Send notification to a specific queue"""
    try:
        queue.put(data)
    except Exception as e:
        print(f"Error sending notification: {e}")
UPLOAD_FOLDER = os.path.join('static', 'uploads')
ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}


def create_app() -> Flask:
    app = Flask(__name__, static_folder='static', template_folder='templates')
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-in-production')
    # Performance tweaks for production-like environments
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 86400  # cache static files for 1 day
    app.config['TEMPLATES_AUTO_RELOAD'] = False
    app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

    # Enable gzip compression when available
    if Compress is not None:
        try:
            Compress(app)  # type: ignore
        except Exception:
            pass

    # Ensure upload folder exists
    os.makedirs(os.path.join(BASE_DIR, UPLOAD_FOLDER), exist_ok=True)

    # SSE subscribers (each is a Queue of string payloads)
    app.sse_subscribers = []  # type: ignore[attr-defined]

    # Initialize database schema once at startup (not per-request)
    def _init_db_once():
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            ensure_schema(conn)
        finally:
            conn.close()
    _init_db_once()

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
        return redirect(url_for('user_login'))

    # Lightweight health check endpoint for warm-ups
    @app.route('/healthz')
    def healthz():
        try:
            g.db.execute('SELECT 1')
            return jsonify({'ok': True}), 200
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 500

    # ----- Admin: Categories -----
    @app.route('/admin/categories', methods=['GET', 'POST'])
    def admin_categories():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            icon = request.form.get('icon', '📦').strip()
            if name:
                g.db.execute('INSERT INTO categories(name, icon) VALUES (?, ?)', (name, icon))
                g.db.commit()
                flash('تمت إضافة التصنيف', 'success')
            return redirect(url_for('admin_categories'))

        categories = query_all('SELECT id, name, icon FROM categories ORDER BY id DESC')
        return render_template('admin_categories.html', categories=categories)

    @app.route('/admin/categories/update', methods=['POST'])
    def admin_update_category():
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
            
        data = request.get_json()
        category_id = data.get('category_id')
        name = data.get('name', '').strip()
        icon = data.get('icon', '📦').strip()
        
        if not category_id or not name:
            return jsonify({'success': False, 'message': 'بيانات ناقصة'})
        
        try:
            g.db.execute('UPDATE categories SET name = ?, icon = ? WHERE id = ?', (name, icon, category_id))
            g.db.commit()
            return jsonify({'success': True, 'message': 'تم تحديث التصنيف بنجاح'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    @app.route('/admin/categories/<int:category_id>/delete', methods=['POST'])
    def admin_delete_category(category_id: int):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        g.db.execute('DELETE FROM categories WHERE id = ?', (category_id,))
        g.db.execute('UPDATE products SET category_id = NULL WHERE category_id = ?', (category_id,))
        g.db.commit()
        flash('تم حذف التصنيف', 'info')
        return redirect(url_for('admin_categories'))

    # ----- Admin: Products -----
    @app.route('/admin/products', methods=['GET', 'POST'])
    def admin_products():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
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
            'SELECT p.id, p.name, p.price, p.image_path, p.is_active, c.name as category_name '
            'FROM products p LEFT JOIN categories c ON p.category_id = c.id ORDER BY p.id DESC'
        )
        return render_template('admin_products.html', categories=categories, products=products)

    @app.route('/admin/products/<int:product_id>/delete', methods=['POST'])
    def admin_delete_product(product_id: int):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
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

    @app.route('/admin/products/<int:product_id>/toggle-active', methods=['POST'])
    def admin_toggle_product_active(product_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        try:
            p = query_one('SELECT is_active FROM products WHERE id = ?', (product_id,))
            if not p:
                return jsonify({'success': False, 'message': 'المنتج غير موجود'})
            new_status = 0 if p['is_active'] else 1
            g.db.execute('UPDATE products SET is_active = ? WHERE id = ?', (new_status, product_id))
            g.db.commit()
            return jsonify({'success': True, 'is_active': new_status})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- Admin: Product Variants -----
    @app.route('/admin/products/<int:product_id>/variants', methods=['GET', 'POST'])
    def admin_product_variants(product_id: int):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        product = query_one('SELECT id, name FROM products WHERE id = ?', (product_id,))
        if not product:
            flash('المنتج غير موجود', 'danger')
            return redirect(url_for('admin_products'))

        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            size = request.form.get('size', '').strip() or None
            price_modifier = request.form.get('price_modifier', '0').strip()
            is_default = 'is_default' in request.form
            image_path = None

            # Handle upload
            file = request.files.get('image')
            if file and file.filename:
                filename = secure_filename(file.filename)
                ext = os.path.splitext(filename)[1].lower()
                if ext not in ALLOWED_EXTENSIONS:
                    flash('نوع الصورة غير مسموح', 'danger')
                    return redirect(url_for('admin_product_variants', product_id=product_id))
                ts = datetime.utcnow().strftime('%Y%m%d%H%M%S%f')
                stored_name = f"variant_{ts}{ext}"
                save_path = os.path.join(BASE_DIR, UPLOAD_FOLDER, stored_name)
                file.save(save_path)
                image_path = os.path.join(UPLOAD_FOLDER, stored_name).replace('\\', '/')

            try:
                price_mod = float(price_modifier) if price_modifier else 0.0
            except ValueError:
                flash('تعديل السعر غير صالح', 'danger')
                return redirect(url_for('admin_product_variants', product_id=product_id))

            if name:
                # If setting as default, unset other defaults first
                if is_default:
                    g.db.execute('UPDATE product_variants SET is_default = 0 WHERE product_id = ?', (product_id,))
                
                g.db.execute(
                    'INSERT INTO product_variants(product_id, name, size, image_path, price_modifier, is_default) VALUES (?, ?, ?, ?, ?, ?)',
                    (product_id, name, size, image_path, price_mod, is_default)
                )
                g.db.commit()
                flash('تمت إضافة المتغير', 'success')
            return redirect(url_for('admin_product_variants', product_id=product_id))

        variants = query_all(
            'SELECT id, name, size, image_path, price_modifier, is_default FROM product_variants WHERE product_id = ? ORDER BY is_default DESC, id',
            (product_id,)
        )
        return render_template('admin_variants.html', product=product, variants=variants)

    @app.route('/admin/variants/<int:variant_id>/delete', methods=['POST'])
    def admin_delete_variant(variant_id: int):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        row = query_one('SELECT image_path FROM product_variants WHERE id = ?', (variant_id,))
        if row and row['image_path']:
            try:
                os.remove(os.path.join(BASE_DIR, row['image_path']))
            except OSError:
                pass
        g.db.execute('DELETE FROM product_variants WHERE id = ?', (variant_id,))
        g.db.commit()
        flash('تم حذف المتغير', 'info')
        return redirect(request.referrer or url_for('admin_products'))

    # ----- Factory Dashboard -----
    @app.route('/dashboard')
    def dashboard():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        # Get recent orders with user names
        recent = query_all(
            'SELECT o.id, u.full_name as user_name, o.created_at, '\
            '(SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.id) AS items_count '\
            'FROM orders o LEFT JOIN users u ON o.user_id = u.id ORDER BY o.id DESC LIMIT 20'
        )
        
        # Get statistics
        total_orders = query_one('SELECT COUNT(*) as count FROM orders')[0]
        accepted_orders = query_one('SELECT COUNT(*) as count FROM orders WHERE status = "accepted"')[0]
        pending_orders = query_one('SELECT COUNT(*) as count FROM orders WHERE status = "pending"')[0]
        total_customers = query_one('SELECT COUNT(*) as count FROM users')[0]
        
        return render_template('dashboard.html', 
                             recent_orders=recent,
                             total_orders=total_orders,
                             accepted_orders=accepted_orders,
                             pending_orders=pending_orders,
                             total_customers=total_customers)

    @app.route('/api/orders/recent')
    def api_orders_recent():
        since_id = request.args.get('since_id', '').strip()
        params = ()
        if since_id.isdigit():
            sql = (
                'SELECT o.id, u.full_name as user_name, o.created_at, '
                '(SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.id) AS items_count '
                'FROM orders o LEFT JOIN users u ON o.user_id = u.id WHERE o.id > ? ORDER BY o.id DESC LIMIT 50'
            )
            params = (int(since_id),)
        else:
            sql = (
                'SELECT o.id, u.full_name as user_name, o.created_at, '
                '(SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.id) AS items_count '
                'FROM orders o LEFT JOIN users u ON o.user_id = u.id ORDER BY o.id DESC LIMIT 20'
            )
        rows = query_all(sql, params)
        return jsonify({'orders': [dict(r) for r in rows]})

    # ----- Reports: Branch invoice-like summary -----
    @app.route('/reports/branch')
    def report_branch():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        # Get all users for filter
        users = [r['full_name'] for r in query_all('SELECT DISTINCT full_name FROM users ORDER BY full_name')]
        selected_user = request.args.get('user') or (users[0] if users else '')
        selected_date = request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')

        rows = []
        totals = { 'grand_qty': 0, 'grand_total': 0.0 }
        if selected_user:
            rows = query_all(
                'SELECT c.name AS category_name, p.name AS product_name, '
                'pv.name AS variant_name, pv.size, '
                'SUM(oi.quantity) AS total_qty, '
                'SUM(oi.quantity * oi.unit_price) AS total_amount '
                'FROM orders o '
                'JOIN order_items oi ON oi.order_id = o.id '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN categories c ON c.id = p.category_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'LEFT JOIN users u ON u.id = o.user_id '
                'WHERE u.full_name = ? AND substr(o.created_at,1,10) = ? '
                'GROUP BY c.name, p.name, pv.name, pv.size '
                'ORDER BY c.name, p.name, pv.name',
                (selected_user, selected_date)
            )
            for r in rows:
                totals['grand_qty'] += int(r['total_qty'] or 0)
                totals['grand_total'] += float(r['total_amount'] or 0.0)

        # Group rows by category for rendering
        cat_map = {}
        for r in rows:
            cat_map.setdefault(r['category_name'] or 'بدون تصنيف', []).append(r)

        return render_template('report_branch.html', users=users, selected_user=selected_user, selected_date=selected_date, grouped=cat_map, totals=totals)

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
            'COALESCE(pv.name, "") AS variant_name, COALESCE(pv.size, "") AS variant_size, '
            'SUM(oi.quantity) AS total_qty, '
            'SUM(oi.quantity * oi.unit_price) AS total_amount '
            'FROM orders o '
            'JOIN order_items oi ON oi.order_id = o.id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN categories c ON c.id = p.category_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'WHERE o.branch_name = ? AND substr(o.created_at,1,10) = ? '
            'GROUP BY c.name, p.name, pv.name, pv.size '
            'ORDER BY c.name, p.name, pv.name',
            (branch, day)
        )

        output = io.StringIO()
        # Add BOM for Excel to recognize UTF-8
        output.write('\ufeff')
        writer = csv.writer(output)
        writer.writerow(['الفرع', branch])
        writer.writerow(['التاريخ', day])
        writer.writerow(['التصنيف', 'المنتج', 'المتغير', 'الحجم', 'الكمية', 'القيمة'])
        grand_qty = 0
        grand_total = 0.0
        for r in rows:
            qty = int(r['total_qty'] or 0)
            total = float(r['total_amount'] or 0.0)
            grand_qty += qty
            grand_total += total
            variant_name = r['variant_name'] or 'بدون متغير'
            variant_size = r['variant_size'] or ''
            writer.writerow([
                r['category_name'] or 'بدون تصنيف', 
                r['product_name'], 
                variant_name,
                variant_size,
                qty, 
                f"{total:.2f}"
            ])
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
        order = query_one('SELECT id, branch_name, created_at, status FROM orders WHERE id = ?', (order_id,))
        if not order:
            return jsonify({'error': 'not_found'}), 404
        items = query_all(
            'SELECT oi.id as order_item_id, p.id as product_id, p.name as product_name, pv.id as variant_id, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price '\
            'FROM order_items oi '\
            'JOIN products p ON p.id = oi.product_id '\
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '\
            'WHERE oi.order_id = ? ORDER BY p.name, pv.name',
            (order_id,)
        )
        return jsonify({'order': dict(order), 'items': [dict(i) for i in items]})

    @app.route('/admin/orders/<int:order_id>/remove-item', methods=['POST'])
    def admin_remove_order_item(order_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        data = request.get_json() or {}
        order_item_id = data.get('order_item_id')
        if not order_item_id:
            return jsonify({'success': False, 'message': 'معرف الصنف مفقود'})
        try:
            # Ensure order item belongs to the order and order still pending
            order = query_one('SELECT status FROM orders WHERE id = ?', (order_id,))
            if not order:
                return jsonify({'success': False, 'message': 'الطلب غير موجود'})
            if (order['status'] or 'pending') != 'pending':
                return jsonify({'success': False, 'message': 'لا يمكن التعديل بعد تأكيد الطلب'})
            row = query_one('SELECT id FROM order_items WHERE id = ? AND order_id = ?', (order_item_id, order_id))
            if not row:
                return jsonify({'success': False, 'message': 'العنصر غير موجود في هذا الطلب'})
            # Capture product name for user notification before deletion
            item_info = query_one(
                'SELECT p.name as product_name, o.user_id FROM order_items oi '\
                'JOIN products p ON p.id = oi.product_id '\
                'JOIN orders o ON o.id = oi.order_id '\
                'WHERE oi.id = ? AND oi.order_id = ?',
                (order_item_id, order_id)
            )
            g.db.execute('DELETE FROM order_items WHERE id = ?', (order_item_id,))
            g.db.commit()

            # Store a lightweight user event for notification
            try:
                if item_info:
                    g.db.execute(
                        'INSERT INTO user_events(user_id, event_type, payload, created_at, read) VALUES (?, ?, ?, ?, 0)',
                        (item_info['user_id'], 'item_removed', json.dumps({'order_id': order_id, 'product_name': item_info['product_name']}, ensure_ascii=False), datetime.utcnow().isoformat())
                    )
                    g.db.commit()
            except Exception as e:
                # Best effort; ignore event logging failure
                pass

            return jsonify({'success': True})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})


    # Print Order
    @app.route('/orders/<int:order_id>/print')
    def print_order(order_id: int):
        order = query_one('SELECT id, branch_name, created_at, status FROM orders WHERE id = ?', (order_id,))
        if not order:
            flash('الطلب غير موجود', 'danger')
            return redirect(url_for('admin_orders'))
        
        items = query_all(
            'SELECT p.name as product_name, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price '
            'FROM order_items oi '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'WHERE oi.order_id = ? ORDER BY p.name, pv.name',
            (order_id,)
        )
        
        
        # Calculate total
        total = sum(item['unit_price'] * item['quantity'] for item in items) if items else 0
        
        # Convert items to list of dictionaries
        items_list = []
        if items:
            for item in items:
                item_dict = {
                    'product_name': item['product_name'],
                    'variant_name': item['variant_name'],
                    'size': item['size'],
                    'quantity': item['quantity'],
                    'unit_price': item['unit_price']
                }
                items_list.append(item_dict)
        
        # Convert order to dictionary properly
        order_dict = {
            'id': order['id'],
            'branch_name': order['branch_name'] or 'الفرع الرئيسي',
            'created_at': order['created_at'],
            'status': order['status'],
            'items': items_list,
            'total': total
        }
        
        
        return render_template('order_print.html', order=order_dict)

    # Admin Orders Management
    @app.route('/admin/orders')
    def admin_orders():
        # Check if user is authenticated as admin
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        # Get orders with their items
        try:
            req_limit = int(request.args.get('limit', '200'))
        except ValueError:
            req_limit = 200
        limit = max(1, min(req_limit, 500))
        orders = query_all(
            'SELECT o.id, u.full_name as user_name, o.created_at, o.status, '
            'SUM(oi.quantity * oi.unit_price) as total '
            'FROM orders o '
            'LEFT JOIN users u ON u.id = o.user_id '
            'LEFT JOIN order_items oi ON oi.order_id = o.id '
            'GROUP BY o.id, u.full_name, o.created_at, o.status '
            'ORDER BY o.created_at DESC LIMIT ?'
            , (limit,)
        )
        
        # Get items for each order
        orders_with_items = []
        for order in orders:
            order_dict = dict(order)
            items = query_all(
                'SELECT oi.id as order_item_id, p.name as product_name, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'WHERE oi.order_id = ? ORDER BY p.name, pv.name',
                (order_dict['id'],)
            )
            order_dict['items'] = [dict(item) for item in items]
            orders_with_items.append(order_dict)
        
        return render_template('admin_orders.html', orders=orders_with_items)

    @app.route('/admin/orders/update-status', methods=['POST'])
    def admin_update_order_status():
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        order_id = data.get('order_id')
        status = data.get('status')
        
        if not order_id or not status:
            return jsonify({'success': False, 'message': 'بيانات ناقصة'})
        
        try:
            g.db.execute('UPDATE orders SET status = ? WHERE id = ?', (status, order_id))
            g.db.commit()
            return jsonify({'success': True, 'message': 'تم تحديث حالة الطلب بنجاح'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # Admin Login
    @app.route('/admin/login', methods=['GET', 'POST'])
    def admin_login():
        if request.method == 'POST':
            password = request.form.get('password', '').strip()
            admin_password = os.environ.get('ADMIN_PASSWORD', 'admin123')
            if password == admin_password:  # Use env var with fallback
                session['admin_logged_in'] = True
                flash('تم تسجيل الدخول بنجاح', 'success')
                return redirect(url_for('admin_orders'))
            else:
                flash('كلمة المرور غير صحيحة', 'danger')
        
        return render_template('admin_login.html')

    @app.route('/admin/logout')
    def admin_logout():
        session.pop('admin_logged_in', None)
        flash('تم تسجيل الخروج بنجاح', 'info')
        return redirect(url_for('admin_login'))

    # ----- Admin: Chefs Management -----
    @app.route('/admin/chefs', methods=['GET', 'POST'])
    def admin_chefs():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        if request.method == 'POST':
            full_name = request.form.get('full_name', '').strip()
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            phone = request.form.get('phone', '').strip()
            category_ids = request.form.getlist('categories')
            
            if not all([full_name, username, password]):
                flash('يرجى ملء جميع الحقول المطلوبة', 'danger')
                return redirect(url_for('admin_chefs'))
            
            # Check if username exists
            existing_chef = query_one('SELECT id FROM chefs WHERE username = ?', (username,))
            if existing_chef:
                flash('اسم المستخدم موجود بالفعل', 'danger')
                return redirect(url_for('admin_chefs'))
            
            try:
                # Create chef
                cur = g.db.cursor()
                cur.execute(
                    'INSERT INTO chefs(username, password, full_name, phone, created_at) VALUES (?, ?, ?, ?, ?)',
                    (username, password, full_name, phone, datetime.utcnow().isoformat())
                )
                chef_id = cur.lastrowid
                
                # Assign categories
                for category_id in category_ids:
                    if category_id:
                        cur.execute(
                            'INSERT INTO chef_categories(chef_id, category_id) VALUES (?, ?)',
                            (chef_id, int(category_id))
                        )
                
                g.db.commit()
                flash('تم إنشاء حساب الشيف بنجاح', 'success')
            except Exception as e:
                flash('حدث خطأ في إنشاء حساب الشيف', 'danger')
            
            return redirect(url_for('admin_chefs'))

        # Get all chefs
        chefs = query_all(
            'SELECT c.id, c.username, c.full_name, c.phone, c.created_at, c.is_active, '
            'GROUP_CONCAT(cat.name) as assigned_categories '
            'FROM chefs c '
            'LEFT JOIN chef_categories cc ON c.id = cc.chef_id '
            'LEFT JOIN categories cat ON cc.category_id = cat.id '
            'GROUP BY c.id, c.username, c.full_name, c.phone, c.created_at, c.is_active '
            'ORDER BY c.created_at DESC'
        )
        
        # Get all categories for assignment
        categories = query_all('SELECT id, name, icon FROM categories ORDER BY name')
        
        # Convert Row objects to dictionaries for JSON serialization
        chefs_dict = [dict(chef) for chef in chefs]
        categories_dict = [dict(category) for category in categories]
        
        return render_template('admin_chefs.html', chefs=chefs_dict, categories=categories_dict)

    # ----- Admin: Users Management -----
    @app.route('/admin/users')
    def admin_users():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        users = query_all('SELECT id, username, password, full_name, phone, created_at, approved, is_active FROM users ORDER BY created_at DESC')
        return render_template('admin_users.html', users=[dict(u) for u in users])

    @app.route('/admin/users/<int:user_id>/approve', methods=['POST'])
    def admin_approve_user(user_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        g.db.execute('UPDATE users SET approved = 1, is_active = 1 WHERE id = ?', (user_id,))
        g.db.commit()
        return jsonify({'success': True})

    @app.route('/admin/users/<int:user_id>/reject', methods=['POST'])
    def admin_reject_user(user_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        g.db.execute('UPDATE users SET approved = 0, is_active = 0 WHERE id = ?', (user_id,))
        g.db.commit()
        return jsonify({'success': True})

    @app.route('/admin/users/<int:user_id>/toggle-active', methods=['POST'])
    def admin_toggle_user_active(user_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        row = query_one('SELECT is_active FROM users WHERE id = ?', (user_id,))
        if not row:
            return jsonify({'success': False, 'message': 'المستخدم غير موجود'})
        new_val = 0 if (row['is_active'] or 0) else 1
        g.db.execute('UPDATE users SET is_active = ? WHERE id = ?', (new_val, user_id))
        g.db.commit()
        return jsonify({'success': True, 'is_active': new_val})

    @app.route('/admin/users/<int:user_id>/update', methods=['POST'])
    def admin_update_user(user_id: int):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        data = request.get_json() or {}
        full_name = (data.get('full_name') or '').strip()
        phone = (data.get('phone') or '').strip()
        password = (data.get('password') or '').strip()
        if not full_name:
            return jsonify({'success': False, 'message': 'الاسم مطلوب'})
        if password:
            g.db.execute('UPDATE users SET full_name = ?, phone = ?, password = ? WHERE id = ?', (full_name, phone, password, user_id))
        else:
            g.db.execute('UPDATE users SET full_name = ?, phone = ? WHERE id = ?', (full_name, phone, user_id))
        g.db.commit()
        return jsonify({'success': True})

    @app.route('/admin/users/create', methods=['POST'])
    def admin_create_user():
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        data = request.get_json() or {}
        username = (data.get('username') or '').strip()
        password = (data.get('password') or '').strip()
        full_name = (data.get('full_name') or '').strip()
        phone = (data.get('phone') or '').strip()
        if not all([username, password, full_name]):
            return jsonify({'success': False, 'message': 'بيانات ناقصة'})
        exists = query_one('SELECT id FROM users WHERE username = ?', (username,))
        if exists:
            return jsonify({'success': False, 'message': 'اسم المستخدم موجود بالفعل'})
        g.db.execute(
            'INSERT INTO users(username, password, full_name, phone, created_at, approved, is_active) VALUES (?, ?, ?, ?, ?, 1, 1)',
            (username, password, full_name, phone, datetime.utcnow().isoformat())
        )
        g.db.commit()
        return jsonify({'success': True})

    @app.route('/admin/chefs/<int:chef_id>/toggle-status', methods=['POST'])
    def admin_toggle_chef_status(chef_id):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        try:
            # Toggle chef status
            chef = query_one('SELECT is_active FROM chefs WHERE id = ?', (chef_id,))
            if chef:
                new_status = 0 if chef['is_active'] else 1
                g.db.execute('UPDATE chefs SET is_active = ? WHERE id = ?', (new_status, chef_id))
                g.db.commit()
                return jsonify({'success': True, 'message': 'تم تحديث حالة الشيف بنجاح'})
            else:
                return jsonify({'success': False, 'message': 'الشيف غير موجود'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    @app.route('/admin/chefs/<int:chef_id>/update-categories', methods=['POST'])
    def admin_update_chef_categories(chef_id):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        category_ids = data.get('category_ids', [])
        
        try:
            # Remove existing categories
            g.db.execute('DELETE FROM chef_categories WHERE chef_id = ?', (chef_id,))
            
            # Add new categories
            for category_id in category_ids:
                if category_id:
                    g.db.execute(
                        'INSERT INTO chef_categories(chef_id, category_id) VALUES (?, ?)',
                        (chef_id, int(category_id))
                    )
            
            g.db.commit()
            return jsonify({'success': True, 'message': 'تم تحديث تصنيفات الشيف بنجاح'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    @app.route('/admin/chefs/<int:chef_id>/delete', methods=['POST'])
    def admin_delete_chef(chef_id):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        try:
            g.db.execute('DELETE FROM chef_categories WHERE chef_id = ?', (chef_id,))
            g.db.execute('DELETE FROM chefs WHERE id = ?', (chef_id,))
            g.db.commit()
            flash('تم حذف الشيف بنجاح', 'info')
        except Exception as e:
            flash('حدث خطأ في حذف الشيف', 'danger')
        
        return redirect(url_for('admin_chefs'))

    # ----- Admin: POS Users Management -----
    @app.route('/admin/pos-users', methods=['GET', 'POST'])
    def admin_pos_users():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
            
        if request.method == 'POST':
            full_name = request.form.get('full_name', '').strip()
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            phone = request.form.get('phone', '').strip()
            
            if not all([full_name, username, password]):
                flash('يرجى ملء جميع الحقول المطلوبة', 'danger')
                return redirect(url_for('admin_pos_users'))
            
            # Check if username exists
            existing_user = query_one('SELECT id FROM pos_users WHERE username = ?', (username,))
            if existing_user:
                flash('اسم المستخدم موجود بالفعل', 'danger')
                return redirect(url_for('admin_pos_users'))
            
            try:
                g.db.execute(
                    'INSERT INTO pos_users(username, password, full_name, phone, created_at) VALUES (?, ?, ?, ?, ?)',
                    (username, password, full_name, phone, datetime.utcnow().isoformat())
                )
                g.db.commit()
                flash('تم إنشاء حساب نقطة البيع بنجاح', 'success')
            except Exception as e:
                flash('حدث خطأ في إنشاء حساب نقطة البيع', 'danger')
            
            return redirect(url_for('admin_pos_users'))

        # Get all POS users
        pos_users = query_all(
            'SELECT id, username, full_name, phone, created_at, is_active FROM pos_users ORDER BY created_at DESC'
        )
        
        # Convert Row objects to dictionaries
        pos_users_dict = [dict(user) for user in pos_users]
        
        return render_template('admin_pos_users.html', pos_users=pos_users_dict)

    @app.route('/admin/pos-users/<int:pos_user_id>/toggle-status', methods=['POST'])
    def admin_toggle_pos_user_status(pos_user_id):
        if not session.get('admin_logged_in'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        try:
            # Toggle POS user status
            pos_user = query_one('SELECT is_active FROM pos_users WHERE id = ?', (pos_user_id,))
            if pos_user:
                new_status = 0 if pos_user['is_active'] else 1
                g.db.execute('UPDATE pos_users SET is_active = ? WHERE id = ?', (new_status, pos_user_id))
                g.db.commit()
                return jsonify({'success': True, 'message': 'تم تحديث حالة المستخدم بنجاح'})
            else:
                return jsonify({'success': False, 'message': 'المستخدم غير موجود'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    @app.route('/admin/pos-users/<int:pos_user_id>/delete', methods=['POST'])
    def admin_delete_pos_user(pos_user_id):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        try:
            g.db.execute('DELETE FROM pos_users WHERE id = ?', (pos_user_id,))
            g.db.commit()
            flash('تم حذف المستخدم بنجاح', 'info')
        except Exception as e:
            flash('حدث خطأ في حذف المستخدم', 'danger')
        
        return redirect(url_for('admin_pos_users'))

    # ----- Admin: Invoices Management -----
    @app.route('/admin/invoices')
    def admin_invoices():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        # Get date filter
        selected_date = request.args.get('date', '')
        if not selected_date:
            from datetime import date
            selected_date = date.today().strftime('%Y-%m-%d')
        
        invoices = query_all(
            'SELECT i.id, i.customer_name, i.total_amount, i.payment_method, i.payment_status, i.created_at, i.paid_at, pu.full_name as pos_user_name '
            'FROM invoices i '
            'JOIN pos_users pu ON pu.id = i.pos_user_id '
            'WHERE substr(i.created_at,1,10) = ? '
            'ORDER BY i.created_at DESC',
            (selected_date,)
        )
        
        # Convert Row objects to dictionaries
        invoices_dict = [dict(invoice) for invoice in invoices]
        
        return render_template('admin_invoices.html', invoices=invoices_dict, selected_date=selected_date)

    # ----- Admin: Company Settings -----
    @app.route('/admin/company-settings', methods=['GET', 'POST'])
    def admin_company_settings():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        if request.method == 'POST':
            company_name = request.form.get('company_name', '').strip()
            company_address = request.form.get('company_address', '').strip()
            company_phone = request.form.get('company_phone', '').strip()
            company_email = request.form.get('company_email', '').strip()
            
            # Handle logo upload
            company_logo = None
            file = request.files.get('company_logo')
            if file and file.filename:
                filename = secure_filename(file.filename)
                ext = os.path.splitext(filename)[1].lower()
                if ext in ALLOWED_EXTENSIONS:
                    ts = datetime.utcnow().strftime('%Y%m%d%H%M%S%f')
                    stored_name = f"logo_{ts}{ext}"
                    save_path = os.path.join(BASE_DIR, UPLOAD_FOLDER, stored_name)
                    file.save(save_path)
                    company_logo = os.path.join(UPLOAD_FOLDER, stored_name).replace('\\', '/')
            
            try:
                # Update or insert company settings
                existing = query_one('SELECT id FROM company_settings ORDER BY id DESC LIMIT 1')
                if existing:
                    if company_logo:
                        g.db.execute(
                            'UPDATE company_settings SET company_name = ?, company_address = ?, company_phone = ?, company_email = ?, company_logo = ?, updated_at = ? WHERE id = ?',
                            (company_name, company_address, company_phone, company_email, company_logo, datetime.utcnow().isoformat(), existing['id'])
                        )
                    else:
                        g.db.execute(
                            'UPDATE company_settings SET company_name = ?, company_address = ?, company_phone = ?, company_email = ?, updated_at = ? WHERE id = ?',
                            (company_name, company_address, company_phone, company_email, datetime.utcnow().isoformat(), existing['id'])
                        )
                else:
                    g.db.execute(
                        'INSERT INTO company_settings(company_name, company_address, company_phone, company_email, company_logo, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
                        (company_name, company_address, company_phone, company_email, company_logo, datetime.utcnow().isoformat())
                    )
                g.db.commit()
                flash('تم تحديث إعدادات الشركة بنجاح', 'success')
            except Exception as e:
                flash('حدث خطأ في تحديث الإعدادات', 'danger')
            
            return redirect(url_for('admin_company_settings'))
        
        # Get current settings
        settings = query_one('SELECT * FROM company_settings ORDER BY id DESC LIMIT 1')
        settings_dict = dict(settings) if settings else {}
        
        return render_template('admin_company_settings.html', settings=settings_dict)

    # ----- Admin Supervisors Management -----
    @app.route('/admin/supervisors', methods=['GET', 'POST'])
    def admin_supervisors():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        if request.method == 'POST':
            action = request.form.get('action')
            
            if action == 'add':
                username = request.form.get('username', '').strip()
                password = request.form.get('password', '').strip()
                full_name = request.form.get('full_name', '').strip()
                phone = request.form.get('phone', '').strip()
                
                if not username or not password or not full_name:
                    flash('يرجى ملء جميع الحقول المطلوبة', 'danger')
                    return redirect(url_for('admin_supervisors'))
                
                # Check if username exists
                existing = query_one('SELECT id FROM supervisors WHERE username = ?', (username,))
                if existing:
                    flash('اسم المستخدم موجود بالفعل', 'danger')
                    return redirect(url_for('admin_supervisors'))
                
                try:
                    g.db.execute(
                        'INSERT INTO supervisors(username, password, full_name, phone, created_at) VALUES (?, ?, ?, ?, ?)',
                        (username, password, full_name, phone, datetime.utcnow().isoformat())
                    )
                    g.db.commit()
                    flash('تم إضافة المشرف بنجاح', 'success')
                except Exception as e:
                    flash(f'خطأ في إضافة المشرف: {str(e)}', 'danger')
            
            elif action == 'toggle_status':
                supervisor_id = request.form.get('supervisor_id')
                if supervisor_id:
                    try:
                        g.db.execute('UPDATE supervisors SET is_active = NOT is_active WHERE id = ?', (supervisor_id,))
                        g.db.commit()
                        flash('تم تحديث حالة المشرف', 'success')
                    except Exception as e:
                        flash(f'خطأ في تحديث الحالة: {str(e)}', 'danger')
            
            elif action == 'delete':
                supervisor_id = request.form.get('supervisor_id')
                if supervisor_id:
                    try:
                        g.db.execute('DELETE FROM supervisors WHERE id = ?', (supervisor_id,))
                        g.db.commit()
                        flash('تم حذف المشرف', 'success')
                    except Exception as e:
                        flash(f'خطأ في حذف المشرف: {str(e)}', 'danger')
            
            return redirect(url_for('admin_supervisors'))
        
        # Get all supervisors
        supervisors = query_all('SELECT * FROM supervisors ORDER BY created_at DESC')
        
        return render_template('admin_supervisors.html', supervisors=[dict(s) for s in supervisors])

    # ----- Admin Receipt Reports -----
    @app.route('/admin/receipt-reports')
    def admin_receipt_reports():
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        
        # Get date filter
        date_filter = request.args.get('date', '')
        if not date_filter:
            from datetime import date
            date_filter = date.today().strftime('%Y-%m-%d')
        
        # Get receipt reports
        reports = query_all(
            'SELECT ir.id, ir.receipt_date, ir.required_quantity, ir.received_quantity, ir.difference_quantity, ir.notes, '
            's.full_name as supervisor_name, c.full_name as chef_name, '
            'p.name as product_name, pv.name as variant_name, pv.size, '
            'u.full_name as customer_name, o.id as order_id '
            'FROM item_receipts ir '
            'JOIN supervisors s ON s.id = ir.supervisor_id '
            'JOIN chefs c ON c.id = ir.chef_id '
            'JOIN order_items oi ON oi.id = ir.order_item_id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'JOIN orders o ON o.id = oi.order_id '
            'JOIN users u ON u.id = o.user_id '
            'WHERE substr(ir.receipt_date,1,10) = ? '
            'ORDER BY ir.receipt_date DESC, c.full_name, p.name',
            (date_filter,)
        )
        
        # Get summary statistics
        summary = query_one(
            'SELECT COUNT(*) as total_items, '
            'COALESCE(SUM(required_quantity), 0) as total_required, '
            'COALESCE(SUM(received_quantity), 0) as total_received, '
            'COALESCE(SUM(difference_quantity), 0) as total_difference, '
            'COUNT(DISTINCT chef_id) as total_chefs, '
            'COUNT(DISTINCT supervisor_id) as total_supervisors '
            'FROM item_receipts WHERE substr(receipt_date,1,10) = ?',
            (date_filter,)
        )
        
        return render_template('admin_receipt_reports.html', 
                             reports=[dict(r) for r in reports],
                             summary=dict(summary) if summary else None,
                             selected_date=date_filter)

    # ----- Daily Invoice Management -----
    @app.route('/pos/daily-invoice/<int:user_id>')
    def pos_daily_invoice(user_id: int):
        if not session.get('pos_user_id'):
            return redirect(url_for('pos_login'))
        
        # Get user info
        user = query_one('SELECT id, full_name, phone FROM users WHERE id = ?', (user_id,))
        if not user:
            flash('العميل غير موجود', 'danger')
            return redirect(url_for('pos_dashboard'))
        
        # Get today's date
        from datetime import date
        today = date.today().strftime('%Y-%m-%d')
        
        # Get today's invoices for this user
        today_invoices = query_all(
            'SELECT i.id, i.customer_name, i.total_amount, i.payment_method, i.payment_status, i.created_at, i.notes '
            'FROM invoices i '
            'WHERE i.order_id IN (SELECT id FROM orders WHERE user_id = ?) AND substr(i.created_at,1,10) = ? '
            'ORDER BY i.created_at ASC',
            (user_id, today)
        )
        
        # Get invoice items for all today's invoices
        invoice_items = []
        total_amount = 0
        for invoice in today_invoices:
            items = query_all(
                'SELECT product_name, variant_name, quantity, unit_price, total_price '
                'FROM invoice_items WHERE invoice_id = ?',
                (invoice['id'],)
            )
            for item in items:
                invoice_items.append({
                    'product_name': item['product_name'],
                    'variant_name': item['variant_name'],
                    'quantity': item['quantity'],
                    'unit_price': item['unit_price'],
                    'total_price': item['total_price'],
                    'invoice_id': invoice['id'],
                    'created_at': invoice['created_at']
                })
            total_amount += invoice['total_amount']
        
        # Get customer balance
        customer_balance = query_one('SELECT balance FROM customer_balances WHERE user_id = ?', (user_id,))
        current_balance = customer_balance['balance'] if customer_balance else 0
        
        # Get company settings
        company_settings = query_one('SELECT * FROM company_settings ORDER BY id DESC LIMIT 1')
        
        return render_template('pos_daily_invoice.html', 
                             user=dict(user),
                             today_invoices=[dict(inv) for inv in today_invoices],
                             invoice_items=invoice_items,
                             total_amount=total_amount,
                             current_balance=current_balance,
                             company_settings=dict(company_settings) if company_settings else {},
                             invoice_date=today)

    @app.route('/pos/daily-invoice/<int:user_id>/process', methods=['POST'])
    def pos_process_daily_invoice(user_id: int):
        if not session.get('pos_user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        payment_amount = float(data.get('payment_amount', 0))
        payment_method = data.get('payment_method', 'cash')
        notes = data.get('notes', '')
        
        try:
            # Get today's date
            from datetime import date
            today = date.today().strftime('%Y-%m-%d')
            
            # Get today's invoices for this user
            today_invoices = query_all(
                'SELECT id, total_amount FROM invoices i '
                'WHERE i.order_id IN (SELECT id FROM orders WHERE user_id = ?) AND substr(i.created_at,1,10) = ?',
                (user_id, today)
            )
            
            if not today_invoices:
                return jsonify({'success': False, 'message': 'لا توجد فواتير لهذا العميل اليوم'})
            
            total_amount = sum(invoice['total_amount'] for invoice in today_invoices)
            
            # Calculate new balance
            customer_balance = query_one('SELECT balance FROM customer_balances WHERE user_id = ?', (user_id,))
            current_balance = customer_balance['balance'] if customer_balance else 0
            
            if payment_method == 'credit':
                # Credit payment - add to balance
                new_balance = current_balance + total_amount
                paid_amount = 0
                balance_amount = total_amount
                status = 'pending'
            else:
                # Cash payment
                if payment_amount >= total_amount:
                    # Full payment
                    new_balance = current_balance
                    paid_amount = total_amount
                    balance_amount = 0
                    status = 'paid'
                else:
                    # Partial payment
                    new_balance = current_balance + (total_amount - payment_amount)
                    paid_amount = payment_amount
                    balance_amount = total_amount - payment_amount
                    status = 'partial'
            
            # Create daily invoice record
            cur = g.db.cursor()
            cur.execute(
                'INSERT INTO daily_invoices(user_id, invoice_date, total_amount, paid_amount, balance_amount, invoice_count, created_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (user_id, today, total_amount, paid_amount, balance_amount, len(today_invoices), datetime.utcnow().isoformat(), status)
            )
            daily_invoice_id = cur.lastrowid
            
            # Update customer balance
            if customer_balance:
                g.db.execute(
                    'UPDATE customer_balances SET balance = ?, last_updated = ? WHERE user_id = ?',
                    (new_balance, datetime.utcnow().isoformat(), user_id)
                )
            else:
                g.db.execute(
                    'INSERT INTO customer_balances(user_id, balance, last_updated) VALUES (?, ?, ?)',
                    (user_id, new_balance, datetime.utcnow().isoformat())
                )
            
            # Update individual invoices status
            for invoice in today_invoices:
                if payment_method == 'credit':
                    invoice_status = 'pending'
                elif payment_amount >= total_amount:
                    invoice_status = 'paid'
                else:
                    invoice_status = 'partial'
                
                g.db.execute(
                    'UPDATE invoices SET payment_status = ?, paid_at = ? WHERE id = ?',
                    (invoice_status, datetime.utcnow().isoformat() if invoice_status == 'paid' else None, invoice['id'])
                )
            
            g.db.commit()
            
            return jsonify({
                'success': True,
                'message': 'تم معالجة الفاتورة اليومية بنجاح',
                'daily_invoice_id': daily_invoice_id,
                'total_amount': total_amount,
                'paid_amount': paid_amount,
                'balance_amount': balance_amount,
                'new_balance': new_balance
            })
            
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    @app.route('/pos/daily-invoice/<int:user_id>/print')
    def pos_print_daily_invoice(user_id: int):
        if not session.get('pos_user_id'):
            return redirect(url_for('pos_login'))
        
        # Get user info
        user = query_one('SELECT id, full_name, phone FROM users WHERE id = ?', (user_id,))
        if not user:
            flash('العميل غير موجود', 'danger')
            return redirect(url_for('pos_dashboard'))
        
        # Get today's date
        from datetime import date
        today = date.today().strftime('%Y-%m-%d')
        
        # Get today's invoices for this user
        today_invoices = query_all(
            'SELECT i.id, i.customer_name, i.total_amount, i.payment_method, i.payment_status, i.created_at, i.notes '
            'FROM invoices i '
            'WHERE i.order_id IN (SELECT id FROM orders WHERE user_id = ?) AND substr(i.created_at,1,10) = ? '
            'ORDER BY i.created_at ASC',
            (user_id, today)
        )
        
        # Get invoice items for all today's invoices
        invoice_items = []
        total_amount = 0
        for invoice in today_invoices:
            items = query_all(
                'SELECT product_name, variant_name, quantity, unit_price, total_price '
                'FROM invoice_items WHERE invoice_id = ?',
                (invoice['id'],)
            )
            for item in items:
                invoice_items.append({
                    'product_name': item['product_name'],
                    'variant_name': item['variant_name'],
                    'quantity': item['quantity'],
                    'unit_price': item['unit_price'],
                    'total_price': item['total_price'],
                    'invoice_id': invoice['id'],
                    'created_at': invoice['created_at']
                })
            total_amount += invoice['total_amount']
        
        # Get customer balance
        customer_balance = query_one('SELECT balance FROM customer_balances WHERE user_id = ?', (user_id,))
        current_balance = customer_balance['balance'] if customer_balance else 0
        
        # Get company settings
        company_settings = query_one('SELECT * FROM company_settings ORDER BY id DESC LIMIT 1')
        
        return render_template('pos_daily_invoice_print.html', 
                             user=dict(user),
                             today_invoices=[dict(inv) for inv in today_invoices],
                             invoice_items=invoice_items,
                             total_amount=total_amount,
                             current_balance=current_balance,
                             company_settings=dict(company_settings) if company_settings else {},
                             invoice_date=today)

    # User Authentication
    @app.route('/login', methods=['GET', 'POST'])
    def user_login():
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            
            if not username or not password:
                flash('يرجى إدخال اسم المستخدم وكلمة المرور', 'danger')
                return redirect(url_for('user_login'))
            
            # Ensure we fetch approval and activation flags
            user = query_one('SELECT id, username, password, full_name, approved, is_active FROM users WHERE username = ?', (username,))
            
            if user and user['password'] == password:
                # Enforce approval/activation
                approved = int(user['approved'] or 0)
                is_active = int(user['is_active'] or 0)
                if not approved:
                    flash('حسابك ينتظر موافقة الإدارة', 'warning')
                    return redirect(url_for('user_login'))
                if not is_active:
                    flash('حسابك غير مفعل، تواصل مع الإدارة', 'danger')
                    return redirect(url_for('user_login'))
                session['user_id'] = user['id']
                session['user_name'] = user['full_name']
                flash('تم تسجيل الدخول بنجاح', 'success')
                return redirect(url_for('user_orders'))
            else:
                flash('اسم المستخدم أو كلمة المرور غير صحيحة', 'danger')
        
        return render_template('user_login.html')

    @app.route('/register', methods=['GET', 'POST'])
    def user_register():
        if request.method == 'POST':
            full_name = request.form.get('full_name', '').strip()
            username = request.form.get('username', '').strip()
            phone = request.form.get('phone', '').strip()
            password = request.form.get('password', '').strip()
            confirm_password = request.form.get('confirm_password', '').strip()
            
            if not all([full_name, username, password]):
                flash('يرجى ملء جميع الحقول المطلوبة', 'danger')
                return redirect(url_for('user_register'))
            
            if password != confirm_password:
                flash('كلمة المرور غير متطابقة', 'danger')
                return redirect(url_for('user_register'))
            
            # Check if username exists
            existing_user = query_one('SELECT id FROM users WHERE username = ?', (username,))
            if existing_user:
                flash('اسم المستخدم موجود بالفعل', 'danger')
                return redirect(url_for('user_register'))
            
            try:
                g.db.execute(
                    'INSERT INTO users(username, password, full_name, phone, created_at, approved, is_active) VALUES (?, ?, ?, ?, ?, 0, 0)',
                    (username, password, full_name, phone, datetime.utcnow().isoformat())
                )
                g.db.commit()
                flash('تم إنشاء الحساب بنجاح، بانتظار موافقة الإدارة', 'success')
                return redirect(url_for('user_login'))
            except Exception as e:
                flash('حدث خطأ في إنشاء الحساب', 'danger')
        
        return render_template('user_register.html')

    @app.route('/logout')
    def user_logout():
        session.pop('user_id', None)
        session.pop('user_name', None)
        flash('تم تسجيل الخروج بنجاح', 'info')
        return redirect(url_for('user_login'))

    # ----- Chef Authentication -----
    @app.route('/chef/login', methods=['GET', 'POST'])
    def chef_login():
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            
            if not username or not password:
                flash('يرجى إدخال اسم المستخدم وكلمة المرور', 'danger')
                return redirect(url_for('chef_login'))
            
            chef = query_one('SELECT id, username, password, full_name, is_active FROM chefs WHERE username = ?', (username,))
            
            if chef and chef['password'] == password and chef['is_active']:
                session['chef_id'] = chef['id']
                session['chef_name'] = chef['full_name']
                flash('تم تسجيل الدخول بنجاح', 'success')
                return redirect(url_for('chef_dashboard'))
            else:
                flash('اسم المستخدم أو كلمة المرور غير صحيحة أو الحساب غير مفعل', 'danger')
        
        return render_template('chef_login.html')

    @app.route('/chef/logout')
    def chef_logout():
        session.pop('chef_id', None)
        session.pop('chef_name', None)
        flash('تم تسجيل الخروج بنجاح', 'info')
        return redirect(url_for('chef_login'))

    # ----- POS Authentication -----
    @app.route('/pos/login', methods=['GET', 'POST'])
    def pos_login():
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            
            if not username or not password:
                flash('يرجى إدخال اسم المستخدم وكلمة المرور', 'danger')
                return redirect(url_for('pos_login'))
            
            pos_user = query_one('SELECT id, username, password, full_name, is_active FROM pos_users WHERE username = ?', (username,))
            
            if pos_user and pos_user['password'] == password and pos_user['is_active']:
                session['pos_user_id'] = pos_user['id']
                session['pos_user_name'] = pos_user['full_name']
                flash('تم تسجيل الدخول بنجاح', 'success')
                return redirect(url_for('pos_dashboard'))
            else:
                flash('اسم المستخدم أو كلمة المرور غير صحيحة أو الحساب غير مفعل', 'danger')
        
        return render_template('pos_login.html')

    @app.route('/pos/logout')
    def pos_logout():
        session.pop('pos_user_id', None)
        session.pop('pos_user_name', None)
        flash('تم تسجيل الخروج بنجاح', 'info')
        return redirect(url_for('pos_login'))

    # ----- Supervisor Authentication -----
    @app.route('/supervisor/login', methods=['GET', 'POST'])
    def supervisor_login():
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            
            if not username or not password:
                flash('يرجى إدخال اسم المستخدم وكلمة المرور', 'danger')
                return redirect(url_for('supervisor_login'))
            
            supervisor = query_one('SELECT id, username, password, full_name, is_active FROM supervisors WHERE username = ?', (username,))
            
            if supervisor and supervisor['password'] == password and supervisor['is_active']:
                session['supervisor_id'] = supervisor['id']
                session['supervisor_name'] = supervisor['full_name']
                flash('تم تسجيل الدخول بنجاح', 'success')
                return redirect(url_for('supervisor_dashboard'))
            else:
                flash('اسم المستخدم أو كلمة المرور غير صحيحة أو الحساب غير مفعل', 'danger')
        
        return render_template('supervisor_login.html')

    @app.route('/supervisor/logout')
    def supervisor_logout():
        session.pop('supervisor_id', None)
        session.pop('supervisor_name', None)
        flash('تم تسجيل الخروج بنجاح', 'info')
        return redirect(url_for('supervisor_login'))

    # ----- Supervisor Dashboard -----
    @app.route('/supervisor/dashboard')
    def supervisor_dashboard():
        if not session.get('supervisor_id'):
            return redirect(url_for('supervisor_login'))
        
        supervisor = query_one('SELECT id, full_name FROM supervisors WHERE id = ?', (session['supervisor_id'],))
        
        # Get today's date
        from datetime import date
        today = date.today().strftime('%Y-%m-%d')
        
        # Get all active chefs
        chefs = query_all(
            'SELECT c.id, c.full_name, c.phone, '
            'GROUP_CONCAT(cat.name) as assigned_categories '
            'FROM chefs c '
            'LEFT JOIN chef_categories cc ON c.id = cc.chef_id '
            'LEFT JOIN categories cat ON cc.category_id = cat.id '
            'WHERE c.is_active = 1 '
            'GROUP BY c.id, c.full_name, c.phone '
            'ORDER BY c.full_name'
        )
        
        # Get today's receipts summary
        today_receipts = query_all(
            'SELECT ir.chef_id, c.full_name as chef_name, '
            'COUNT(*) as total_items, '
            'SUM(ir.required_quantity) as total_required, '
            'SUM(ir.received_quantity) as total_received, '
            'SUM(ir.difference_quantity) as total_difference '
            'FROM item_receipts ir '
            'JOIN chefs c ON c.id = ir.chef_id '
            'WHERE substr(ir.receipt_date,1,10) = ? '
            'GROUP BY ir.chef_id, c.full_name '
            'ORDER BY c.full_name',
            (today,)
        )
        
        return render_template('supervisor_dashboard.html', 
                             supervisor=dict(supervisor) if supervisor else None,
                             chefs=[dict(chef) for chef in chefs],
                             today_receipts=[dict(receipt) for receipt in today_receipts],
                             selected_date=today)

    @app.route('/supervisor/chef/<int:chef_id>/items')
    def supervisor_chef_items(chef_id: int):
        if not session.get('supervisor_id'):
            return redirect(url_for('supervisor_login'))
        
        # Get chef info
        chef = query_one('SELECT id, full_name FROM chefs WHERE id = ? AND is_active = 1', (chef_id,))
        if not chef:
            flash('الشيف غير موجود أو غير مفعل', 'danger')
            return redirect(url_for('supervisor_dashboard'))
        
        # Get today's date
        from datetime import date
        today = date.today().strftime('%Y-%m-%d')
        
        # Get chef's assigned categories
        chef_categories = query_all(
            'SELECT c.id, c.name, c.icon FROM categories c '
            'JOIN chef_categories cc ON c.id = cc.category_id '
            'WHERE cc.chef_id = ? ORDER BY c.name',
            (chef_id,)
        )
        
        # Get today's order items for this chef's categories
        order_items = query_all(
            'SELECT oi.id as order_item_id, oi.quantity as required_quantity, '
            'p.name as product_name, pv.name as variant_name, pv.size, '
            'c.name as category_name, c.icon as category_icon, '
            'o.id as order_id, o.created_at as order_time, '
            'u.full_name as customer_name, '
            'COALESCE(ir.received_quantity, 0) as received_quantity, '
            'COALESCE(ir.difference_quantity, 0) as difference_quantity, '
            'CASE WHEN ir.id IS NOT NULL THEN 1 ELSE 0 END as is_received '
            'FROM order_items oi '
            'JOIN orders o ON o.id = oi.order_id '
            'JOIN users u ON u.id = o.user_id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'JOIN categories c ON c.id = p.category_id '
            'JOIN chef_categories cc ON cc.category_id = c.id '
            'LEFT JOIN item_receipts ir ON ir.order_item_id = oi.id AND substr(ir.receipt_date,1,10) = ? '
            'WHERE cc.chef_id = ? AND o.status = "accepted" AND substr(o.created_at,1,10) = ? '
            'ORDER BY c.name, p.name, o.created_at',
            (today, chef_id, today)
        )
        
        return render_template('supervisor_chef_items.html',
                             chef=dict(chef),
                             chef_categories=[dict(cat) for cat in chef_categories],
                             order_items=[dict(item) for item in order_items],
                             selected_date=today)

    @app.route('/supervisor/receive-item', methods=['POST'])
    def supervisor_receive_item():
        if not session.get('supervisor_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        # Avoid NameError for date by deriving today's date string from datetime only
        today_str = datetime.utcnow().date().isoformat()
        data = request.get_json()
        order_item_id = data.get('order_item_id')
        received_quantity = int(data.get('received_quantity', 0))
        notes = data.get('notes', '')
        
        if not order_item_id or received_quantity < 0:
            return jsonify({'success': False, 'message': 'بيانات غير صحيحة'})
        
        try:
            # Get order item details
            order_item = query_one(
                'SELECT oi.id, oi.quantity, oi.order_id, p.name as product_name, '
                'p.category_id, c.full_name as chef_name, c.id as chef_id '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'JOIN categories cat ON cat.id = p.category_id '
                'JOIN chef_categories cc ON cc.category_id = cat.id '
                'JOIN chefs c ON c.id = cc.chef_id '
                'WHERE oi.id = ?',
                (order_item_id,)
            )
            
            if not order_item:
                return jsonify({'success': False, 'message': 'عنصر الطلب غير موجود'})
            
            required_quantity = order_item['quantity']
            difference_quantity = required_quantity - received_quantity
            
            # Check if already received
            existing_receipt = query_one(
                'SELECT id FROM item_receipts WHERE order_item_id = ? AND substr(receipt_date,1,10) = ?',
                (order_item_id, today_str)
            )
            
            if existing_receipt:
                # Update existing receipt
                g.db.execute(
                    'UPDATE item_receipts SET received_quantity = ?, difference_quantity = ?, notes = ? WHERE id = ?',
                    (received_quantity, difference_quantity, notes, existing_receipt['id'])
                )
            else:
                # Create new receipt
                g.db.execute(
                    'INSERT INTO item_receipts(supervisor_id, chef_id, order_item_id, required_quantity, received_quantity, difference_quantity, receipt_date, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (session['supervisor_id'], order_item['chef_id'], order_item_id, required_quantity, received_quantity, difference_quantity, today_str, notes, datetime.utcnow().isoformat())
                )
            
            g.db.commit()
            
            return jsonify({
                'success': True,
                'message': 'تم تسجيل الاستلام بنجاح',
                'required_quantity': required_quantity,
                'received_quantity': received_quantity,
                'difference_quantity': difference_quantity
            })
            
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- POS Dashboard -----
    @app.route('/pos/dashboard')
    def pos_dashboard():
        if not session.get('pos_user_id'):
            return redirect(url_for('pos_login'))
        
        pos_user = query_one('SELECT id, full_name FROM pos_users WHERE id = ?', (session['pos_user_id'],))
        
        # Get ready orders (accepted orders that haven't been invoiced yet)
        ready_orders = query_all(
            'SELECT DISTINCT o.id, o.branch_name, o.created_at, o.status, u.full_name as user_name, '
            'SUM(oi.quantity * oi.unit_price) as total '
            'FROM orders o '
            'JOIN users u ON u.id = o.user_id '
            'JOIN order_items oi ON oi.order_id = o.id '
            'LEFT JOIN invoices i ON i.order_id = o.id '
            'WHERE o.status = "accepted" AND i.id IS NULL '
            'GROUP BY o.id, o.branch_name, o.created_at, o.status, u.full_name '
            'ORDER BY o.created_at ASC'
        )
        
        # Get today's invoices
        from datetime import date
        today = date.today().strftime('%Y-%m-%d')
        
        today_invoices = query_all(
            'SELECT i.id, i.customer_name, i.total_amount, i.payment_method, i.payment_status, i.created_at, i.paid_at '
            'FROM invoices i '
            'WHERE substr(i.created_at,1,10) = ? AND i.pos_user_id = ? '
            'ORDER BY i.created_at DESC',
            (today, session['pos_user_id'])
        )

        # Get today's customers list from supervisor receipts (to drive the right pane)
        customers_today = query_all(
            'SELECT u.id as user_id, u.full_name as customer_name, '
            'COUNT(DISTINCT o.id) as orders_count, '
            'SUM(ir.received_quantity) as total_received_qty, '
            'SUM(ir.difference_quantity) as total_diff_qty '
            'FROM item_receipts ir '
            'JOIN order_items oi ON oi.id = ir.order_item_id '
            'JOIN orders o ON o.id = oi.order_id '
            'JOIN users u ON u.id = o.user_id '
            'WHERE substr(ir.receipt_date,1,10) = ? '
            'GROUP BY u.id, u.full_name '
            'ORDER BY u.full_name',
            (today,)
        )

        # Build grouped items per customer for the selected date (today)
        customer_items_rows = query_all(
            'SELECT u.id as user_id, u.full_name as customer_name, o.id as order_id, '
            'p.name as product_name, pv.name as variant_name, pv.size, '
            'ir.required_quantity, ir.received_quantity, ir.difference_quantity, '
            'oi.unit_price, (COALESCE(ir.received_quantity,0) * COALESCE(oi.unit_price,0)) as line_total '
            'FROM item_receipts ir '
            'JOIN order_items oi ON oi.id = ir.order_item_id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'JOIN orders o ON o.id = oi.order_id '
            'JOIN users u ON u.id = o.user_id '
            'WHERE substr(ir.receipt_date,1,10) = ? '
            'ORDER BY u.full_name, o.id, p.name, pv.name',
            (today,)
        )
        customers_items_grouped = {}
        for row in customer_items_rows:
            r = dict(row)
            key = (r['user_id'], r['customer_name'])
            if key not in customers_items_grouped:
                customers_items_grouped[key] = {
                    'user_id': r['user_id'],
                    'customer_name': r['customer_name'],
                    'lines': [],
                    'total_amount': 0.0,
                }
            customers_items_grouped[key]['lines'].append({
                'order_id': r['order_id'],
                'product_name': r['product_name'],
                'variant_name': r['variant_name'],
                'size': r['size'],
                'required_quantity': r['required_quantity'],
                'received_quantity': r['received_quantity'],
                'difference_quantity': r['difference_quantity'],
                'unit_price': r['unit_price'],
                'line_total': r['line_total'],
            })
            customers_items_grouped[key]['total_amount'] += (r['line_total'] or 0)
        customers_items_grouped_list = list(customers_items_grouped.values())
        
        # Get items for each ready order
        orders_with_items = []
        for order in ready_orders:
            order_dict = dict(order)
            items = query_all(
                'SELECT p.name as product_name, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'WHERE oi.order_id = ? ORDER BY p.name, pv.name',
                (order_dict['id'],)
            )
            order_dict['items'] = [dict(item) for item in items]
            orders_with_items.append(order_dict)
        
        # Convert Row objects to dictionaries
        pos_user_dict = dict(pos_user) if pos_user else None
        invoices_dict = [dict(invoice) for invoice in today_invoices]
        
        return render_template('pos_dashboard.html', 
                             pos_user=pos_user_dict, 
                             ready_orders=orders_with_items, 
                             today_invoices=invoices_dict,
                             customers_today=[dict(c) for c in customers_today],
                             customers_items_grouped=customers_items_grouped_list,
                             selected_date=today)

    # ----- POS Invoice Creation -----
    @app.route('/pos/orders/<int:order_id>/create-invoice', methods=['POST'])
    def pos_create_invoice(order_id: int):
        if not session.get('pos_user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        payment_method = data.get('payment_method', 'cash')
        notes = data.get('notes', '')
        
        if payment_method not in ['cash', 'credit']:
            return jsonify({'success': False, 'message': 'طريقة الدفع غير صحيحة'})
        
        try:
            # Get order details
            order = query_one('SELECT o.id, o.user_id, u.full_name as customer_name FROM orders o JOIN users u ON u.id = o.user_id WHERE o.id = ?', (order_id,))
            if not order:
                return jsonify({'success': False, 'message': 'الطلب غير موجود'})
            
            # Check if invoice already exists
            existing_invoice = query_one('SELECT id FROM invoices WHERE order_id = ?', (order_id,))
            if existing_invoice:
                return jsonify({'success': False, 'message': 'تم إنشاء فاتورة لهذا الطلب مسبقاً'})
            
            # Get order items
            order_items = query_all(
                'SELECT p.name as product_name, pv.name as variant_name, oi.quantity, oi.unit_price '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'WHERE oi.order_id = ?',
                (order_id,)
            )
            
            if not order_items:
                return jsonify({'success': False, 'message': 'الطلب فارغ'})
            
            # Calculate total
            total_amount = sum(item['quantity'] * item['unit_price'] for item in order_items)
            
            # Create invoice
            cur = g.db.cursor()
            cur.execute(
                'INSERT INTO invoices(order_id, pos_user_id, customer_name, total_amount, payment_method, payment_status, created_at, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (order_id, session['pos_user_id'], order['customer_name'], total_amount, payment_method, 'pending', datetime.utcnow().isoformat(), notes)
            )
            invoice_id = cur.lastrowid
            
            # Create invoice items
            for item in order_items:
                total_price = item['quantity'] * item['unit_price']
                cur.execute(
                    'INSERT INTO invoice_items(invoice_id, product_name, variant_name, quantity, unit_price, total_price) VALUES (?, ?, ?, ?, ?, ?)',
                    (invoice_id, item['product_name'], item['variant_name'], item['quantity'], item['unit_price'], total_price)
                )
            
            g.db.commit()
            
            return jsonify({
                'success': True, 
                'message': 'تم إنشاء الفاتورة بنجاح',
                'invoice_id': invoice_id,
                'total_amount': total_amount
            })
            
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- POS: Fetch customer's items for a date -----
    @app.route('/pos/api/customer-items')
    def pos_api_customer_items():
        if not session.get('pos_user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        try:
            user_id = request.args.get('user_id', type=int)
            date_str = request.args.get('date')
            if not date_str:
                from datetime import date
                date_str = date.today().strftime('%Y-%m-%d')
            if not user_id:
                return jsonify({'success': False, 'message': 'user_id مفقود'})
            
            items = query_all(
                'SELECT o.id as order_id, p.name as product_name, pv.name as variant_name, pv.size, '
                'ir.required_quantity, ir.received_quantity, ir.difference_quantity, '
                'oi.unit_price, (ir.received_quantity * oi.unit_price) as line_total, '
                'ir.receipt_date '
                'FROM item_receipts ir '
                'JOIN order_items oi ON oi.id = ir.order_item_id '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'JOIN orders o ON o.id = oi.order_id '
                'WHERE o.user_id = ? AND substr(ir.receipt_date,1,10) = ? '
                'ORDER BY o.id, p.name, pv.name',
                (user_id, date_str)
            )
            items_list = [dict(row) for row in items]
            total_amount = sum((row['line_total'] or 0) for row in items_list)
            
            return jsonify({'success': True, 'items': items_list, 'total_amount': total_amount})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- POS Payment Processing -----
    @app.route('/pos/invoices/<int:invoice_id>/process-payment', methods=['POST'])
    def pos_process_payment(invoice_id: int):
        if not session.get('pos_user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        payment_status = data.get('payment_status', 'paid')
        
        if payment_status not in ['paid', 'cancelled']:
            return jsonify({'success': False, 'message': 'حالة الدفع غير صحيحة'})
        
        try:
            # Update invoice payment status
            paid_at = datetime.utcnow().isoformat() if payment_status == 'paid' else None
            g.db.execute(
                'UPDATE invoices SET payment_status = ?, paid_at = ? WHERE id = ? AND pos_user_id = ?',
                (payment_status, paid_at, invoice_id, session['pos_user_id'])
            )
            g.db.commit()
            
            return jsonify({'success': True, 'message': f'تم {payment_status == "paid" and "تأكيد الدفع" or "إلغاء الفاتورة"} بنجاح'})
            
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- Chef Dashboard -----
    @app.route('/chef/dashboard')
    def chef_dashboard():
        if not session.get('chef_id'):
            return redirect(url_for('chef_login'))
        
        chef = query_one('SELECT id, full_name FROM chefs WHERE id = ?', (session['chef_id'],))
        
        # Get chef's assigned categories
        chef_categories = query_all(
            'SELECT c.id, c.name, c.icon FROM categories c '
            'JOIN chef_categories cc ON c.id = cc.category_id '
            'WHERE cc.chef_id = ? ORDER BY c.name',
            (session['chef_id'],)
        )
        
        # Get today's accepted orders for chef's categories
        from datetime import datetime, date
        today = date.today().strftime('%Y-%m-%d')
        
        orders = query_all(
            'SELECT DISTINCT o.id, o.branch_name, o.created_at, o.status, u.full_name as user_name, '
            'SUM(oi.quantity * oi.unit_price) as total '
            'FROM orders o '
            'JOIN users u ON u.id = o.user_id '
            'JOIN order_items oi ON oi.order_id = o.id '
            'JOIN products p ON p.id = oi.product_id '
            'JOIN chef_categories cc ON cc.category_id = p.category_id '
            'WHERE cc.chef_id = ? AND o.status = "accepted" AND substr(o.created_at,1,10) = ? '
            'GROUP BY o.id, o.branch_name, o.created_at, o.status, u.full_name '
            'ORDER BY o.created_at DESC',
            (session['chef_id'], today)
        )
        
        # Get items for each order
        orders_with_items = []
        for order in orders:
            order_dict = dict(order)
            items = query_all(
                'SELECT p.name as product_name, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price, c.name as category_name '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'LEFT JOIN categories c ON c.id = p.category_id '
                'JOIN chef_categories cc ON cc.category_id = p.category_id '
                'WHERE oi.order_id = ? AND cc.chef_id = ? '
                'ORDER BY c.name, p.name, pv.name',
                (order_dict['id'], session['chef_id'])
            )
            order_dict['items'] = [dict(item) for item in items]
            orders_with_items.append(order_dict)
        
        # Convert Row objects to dictionaries
        chef_dict = dict(chef) if chef else None
        categories_dict = [dict(cat) for cat in chef_categories]
        
        return render_template('chef_dashboard.html', 
                             chef=chef_dict, 
                             categories=categories_dict, 
                             orders=orders_with_items, 
                             selected_date=today)

    @app.route('/chef/orders')
    def chef_orders():
        if not session.get('chef_id'):
            return redirect(url_for('chef_login'))
        
        # Get date filter
        selected_date = request.args.get('date', '')
        if not selected_date:
            from datetime import date
            selected_date = date.today().strftime('%Y-%m-%d')
        
        # Get chef's assigned categories
        chef_categories = query_all(
            'SELECT c.id, c.name, c.icon FROM categories c '
            'JOIN chef_categories cc ON c.id = cc.category_id '
            'WHERE cc.chef_id = ? ORDER BY c.name',
            (session['chef_id'],)
        )
        
        # Get orders for selected date
        orders = query_all(
            'SELECT DISTINCT o.id, o.branch_name, o.created_at, o.status, u.full_name as user_name, '
            'SUM(oi.quantity * oi.unit_price) as total '
            'FROM orders o '
            'JOIN users u ON u.id = o.user_id '
            'JOIN order_items oi ON oi.order_id = o.id '
            'JOIN products p ON p.id = oi.product_id '
            'JOIN chef_categories cc ON cc.category_id = p.category_id '
            'WHERE cc.chef_id = ? AND o.status = "accepted" AND substr(o.created_at,1,10) = ? '
            'GROUP BY o.id, o.branch_name, o.created_at, o.status, u.full_name '
            'ORDER BY o.created_at DESC',
            (session['chef_id'], selected_date)
        )
        
        # Get items for each order
        orders_with_items = []
        for order in orders:
            order_dict = dict(order)
            items = query_all(
                'SELECT p.name as product_name, pv.name as variant_name, pv.size, oi.quantity, oi.unit_price, c.name as category_name '
                'FROM order_items oi '
                'JOIN products p ON p.id = oi.product_id '
                'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
                'LEFT JOIN categories c ON c.id = p.category_id '
                'JOIN chef_categories cc ON cc.category_id = p.category_id '
                'WHERE oi.order_id = ? AND cc.chef_id = ? '
                'ORDER BY c.name, p.name, pv.name',
                (order_dict['id'], session['chef_id'])
            )
            order_dict['items'] = [dict(item) for item in items]
            orders_with_items.append(order_dict)
        
        # Convert Row objects to dictionaries
        categories_dict = [dict(cat) for cat in chef_categories]
        
        return render_template('chef_orders.html', 
                             categories=categories_dict, 
                             orders=orders_with_items, 
                             selected_date=selected_date)

    @app.route('/chef/orders/summary')
    def chef_orders_summary():
        if not session.get('chef_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        # Get date filter (default to today)
        selected_date = request.args.get('date', '')
        if not selected_date:
            from datetime import date
            selected_date = date.today().strftime('%Y-%m-%d')
        
        # Get summary by product for the chef's assigned categories
        summary = query_all(
            'SELECT p.name as product_name, pv.name as variant_name, pv.size, c.name as category_name, c.icon, SUM(oi.quantity) as total '
            'FROM orders o '
            'JOIN order_items oi ON oi.order_id = o.id '
            'JOIN products p ON p.id = oi.product_id '
            'LEFT JOIN product_variants pv ON pv.id = oi.variant_id '
            'JOIN categories c ON c.id = p.category_id '
            'JOIN chef_categories cc ON cc.category_id = c.id '
            'WHERE cc.chef_id = ? AND o.status = "accepted" AND substr(o.created_at,1,10) = ? '
            'GROUP BY p.id, p.name, pv.id, pv.name, pv.size, c.name, c.icon '
            'ORDER BY total DESC',
            (session['chef_id'], selected_date)
        )
        
        # Convert Row objects to dictionaries
        summary_dict = [dict(item) for item in summary]
        
        return jsonify({
            'success': True,
            'summary': summary_dict,
            'date': selected_date
        })

    # User Orders
    @app.route('/orders')
    def user_orders():
        if not session.get('user_id'):
            return redirect(url_for('user_login'))
        
        user = dict(query_one('SELECT id, full_name FROM users WHERE id = ?', (session['user_id'],)))
        
        # Try cached categories/sizes/products to speed up first paint
        cached = cache_get('categories_sizes_products', ttl_seconds=60)
        if cached:
            categories = cached['categories']
            sizes = cached['sizes']
            products_by_category = cached['products_by_category']
        else:
            # Get all categories with icons
            categories = [dict(cat) for cat in query_all('SELECT id, name, icon FROM categories ORDER BY name')]
        
        # Do not auto-create default categories; show empty state if none
        
            # Get sizes (product variants)
            sizes = [dict(size) for size in query_all('SELECT id, name, price_modifier FROM product_variants ORDER BY price_modifier')]
            
            # Get all products grouped by category
            products_by_category = {}
            for category in categories:
                products = query_all(
                    'SELECT id, name, COALESCE(image_path, "https://via.placeholder.com/200x150.png?text=No+Image") as image_path, COALESCE(price, 0) as price FROM products WHERE category_id = ? AND is_active = 1 ORDER BY name',
                    (category['id'],)
                )
                
                # Always add category, even if no products
                products_by_category[category['name']] = {
                    'category': dict(category),
                    'products': [dict(product) for product in products]
                }
            # Cache assembled data for a short time window
            cache_set('categories_sizes_products', {
                'categories': categories,
                'sizes': sizes,
                'products_by_category': products_by_category
            })
        
        # Get user orders (cached briefly to speed up)
        cache_key_orders = f"user_orders_{session['user_id']}"
        cached_orders = cache_get(cache_key_orders, ttl_seconds=30)
        if cached_orders is not None:
            orders_with_items = cached_orders
        else:
            orders = query_all(
                'SELECT o.id, o.created_at, o.status, '
                'SUM(oi.quantity * oi.unit_price) as total '
                'FROM orders o '
                'LEFT JOIN order_items oi ON oi.order_id = o.id '
                'WHERE o.user_id = ? '
                'GROUP BY o.id, o.created_at, o.status '
                'ORDER BY o.created_at DESC',
                (session['user_id'],)
            )
            
            orders_with_items = []
            for order in orders:
                order_dict = dict(order)
                items = query_all(
                    'SELECT p.name as product_name, oi.quantity, oi.unit_price '
                    'FROM order_items oi '
                    'JOIN products p ON p.id = oi.product_id '
                    'WHERE oi.order_id = ? ORDER BY p.name',
                    (order_dict['id'],)
                )
                order_dict['items'] = [dict(item) for item in items]
                orders_with_items.append(order_dict)
            cache_set(cache_key_orders, orders_with_items)
        
        # Safety: ensure sizes is defined
        try:
            _ = sizes  # type: ignore[name-defined]
        except NameError:
            sizes = []
        return render_template('user_orders.html', user=user, sizes=sizes, orders=orders_with_items, categories=categories, products_by_category=products_by_category)


    @app.route('/admin/notifications')
    def admin_notifications_stream():
        """Server-Sent Events endpoint for admin notifications"""
        def event_stream():
            while True:
                try:
                    # Wait for notification with timeout
                    notification = admin_notifications.get(timeout=30)
                    yield f"data: {json.dumps(notification)}\n\n"
                except:
                    # Send keep-alive
                    yield "data: {}\n\n"
        
        return Response(event_stream(), mimetype='text/event-stream')

    @app.route('/chef/notifications')
    def chef_notifications_stream():
        """Server-Sent Events endpoint for chef notifications"""
        def event_stream():
            while True:
                try:
                    # Wait for notification with timeout
                    notification = chef_notifications.get(timeout=30)
                    yield f"data: {json.dumps(notification)}\n\n"
                except:
                    # Send keep-alive
                    yield "data: {}\n\n"
        
        return Response(event_stream(), mimetype='text/event-stream')

    @app.route('/orders/submit', methods=['POST'])
    def submit_user_order():
        if not session.get('user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        data = request.get_json()
        items = data.get('items', [])
        
        if not items:
            return jsonify({'success': False, 'message': 'السلة فارغة'})
        
        try:
            # Create order
            cur = g.db.cursor()
            cur.execute(
                'INSERT INTO orders(user_id, branch_name, created_at) VALUES (?, ?, ?)',
                (session['user_id'], 'الفرع الرئيسي', datetime.utcnow().isoformat())
            )
            order_id = cur.lastrowid
            
            # Add order items
            for item in items:
                # Get product price
                product = query_one('SELECT price FROM products WHERE id = ?', (item['productId'],))
                if product:
                    # For tortas, use size price modifier
                    if item.get('sizeId'):
                        size = query_one('SELECT price_modifier FROM product_variants WHERE id = ?', (item['sizeId'],))
                        unit_price = (product['price'] or 0) + (size['price_modifier'] if size else 0)
                    else:
                        unit_price = product['price'] or 0
                    
                    cur.execute(
                        'INSERT INTO order_items(order_id, product_id, variant_id, quantity, unit_price) VALUES (?, ?, ?, ?, ?)',
                        (order_id, item['productId'], item.get('sizeId'), item['quantity'], unit_price)
                    )
            
            g.db.commit()
            
            # Get user info for notification
            user = query_one('SELECT full_name FROM users WHERE id = ?', (session['user_id'],))
            user_name = user['full_name'] if user else 'مستخدم'
            
            # Calculate total from DB to avoid trusting client payload
            total_row = query_one('SELECT COALESCE(SUM(quantity * unit_price), 0) AS total FROM order_items WHERE order_id = ?', (order_id,))
            total = float(total_row['total'] if total_row and total_row['total'] is not None else 0.0)
            
            # Send notifications to admin and chef
            notification_data = {
                'type': 'new_order',
                'order_id': order_id,
                'user_name': user_name,
                'total': total,
                'items_count': len(items),
                'timestamp': datetime.utcnow().isoformat()
            }
            
            send_notification(admin_notifications, notification_data)
            send_notification(chef_notifications, notification_data)
            
            return jsonify({'success': True, 'message': 'تم إرسال الطلب بنجاح'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)})

    # ----- User Notifications -----
    @app.route('/user/notifications')
    def user_notifications():
        if not session.get('user_id'):
            return redirect(url_for('user_login'))
        
        # Get user's recent orders with status updates
        orders = query_all(
            'SELECT id, status, created_at FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT 10',
            (session['user_id'],)
        )
        
        return render_template('user_notifications.html', orders=orders)

    @app.route('/user/orders/status')
    def user_orders_status():
        if not session.get('user_id'):
            return jsonify({'success': False, 'message': 'غير مصرح'}), 401
        
        # Check if there are any recent status changes
        recent_orders = query_all(
            'SELECT id, status, created_at FROM orders WHERE user_id = ? AND created_at > datetime("now", "-1 minute") ORDER BY created_at DESC',
            (session['user_id'],)
        )
        
        # Convert Row objects to dictionaries for JSON serialization
        recent_orders_dict = [dict(order) for order in recent_orders]
        
        # Pull pending user events (e.g., admin removed item)
        events = query_all(
            'SELECT id, event_type, payload, created_at FROM user_events WHERE user_id = ? AND read = 0 ORDER BY id DESC LIMIT 20',
            (session['user_id'],)
        )
        events_list = [
            {
                'id': e['id'],
                'event_type': e['event_type'],
                'payload': json.loads(e['payload'] or '{}'),
                'created_at': e['created_at']
            } for e in events
        ]

        # Mark fetched events as read
        if events:
            placeholders = ','.join(['?'] * len(events))
            params = tuple(int(e['id']) for e in events)
            g.db.execute(f'UPDATE user_events SET read = 1 WHERE id IN ({placeholders})', params)
            g.db.commit()

        return jsonify({'updated': len(recent_orders_dict) > 0, 'orders': recent_orders_dict, 'events': events_list})

    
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

    # Warm prime simple cache to reduce first-hit latency
    try:
        with app.app_context():
            # Build categories/sizes/products once
            categories = [dict(cat) for cat in query_all('SELECT id, name, icon FROM categories ORDER BY name')]
            sizes = [dict(size) for size in query_all('SELECT id, name, price_modifier FROM product_variants ORDER BY price_modifier')]
            products_by_category = {}
            for category in categories:
                products = query_all(
                    'SELECT id, name, COALESCE(image_path, "https://via.placeholder.com/200x150.png?text=No+Image") as image_path, COALESCE(price, 0) as price FROM products WHERE category_id = ? AND is_active = 1 ORDER BY name',
                    (category['id'],)
                )
                products_by_category[category['name']] = {
                    'category': dict(category),
                    'products': [dict(product) for product in products]
                }
            cache_set('categories_sizes_products', {
                'categories': categories,
                'sizes': sizes,
                'products_by_category': products_by_category
            })
            
            # Create default POS user if none exists
            existing_pos_user = query_one('SELECT id FROM pos_users LIMIT 1')
            if not existing_pos_user:
                g.db.execute(
                    'INSERT INTO pos_users (username, password, full_name, phone, created_at, is_active) VALUES (?, ?, ?, ?, ?, ?)',
                    ('pos_user', '123456', 'موظف نقطة البيع', '0123456789', datetime.utcnow().isoformat(), 1)
                )
                g.db.commit()
                print('تم إنشاء مستخدم نقطة البيع التجريبي:')
            
            # Create default supervisor if none exists
            existing_supervisor = query_one('SELECT id FROM supervisors LIMIT 1')
            if not existing_supervisor:
                g.db.execute(
                    'INSERT INTO supervisors (username, password, full_name, phone, created_at, is_active) VALUES (?, ?, ?, ?, ?, ?)',
                    ('supervisor', '123456', 'المشرف العام', '0123456789', datetime.utcnow().isoformat(), 1)
                )
                g.db.commit()
                print('تم إنشاء المشرف التجريبي:')
                print('اسم المستخدم: pos_user')
                print('كلمة المرور: 123456')
            
            # Create default company settings if none exists
            existing_settings = query_one('SELECT id FROM company_settings LIMIT 1')
            if not existing_settings:
                g.db.execute(
                    'INSERT INTO company_settings (company_name, company_address, company_phone, company_email, updated_at) VALUES (?, ?, ?, ?, ?)',
                    ('مطعم الفروع', 'شارع الملك فهد، الرياض', '0112345678', 'info@restaurant.com', datetime.utcnow().isoformat())
                )
                g.db.commit()
                print('تم إنشاء إعدادات الشركة الافتراضية')
    except Exception:
        pass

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
    # Use check_same_thread=False for WSGI multi-threads; set pragmas for faster reads
    conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)
    try:
        conn.execute('PRAGMA journal_mode=WAL;')
        conn.execute('PRAGMA synchronous=NORMAL;')
        conn.execute('PRAGMA temp_store=MEMORY;')
        conn.execute('PRAGMA cache_size=-16000;')  # ~16MB cache
        conn.execute('PRAGMA busy_timeout=3000;')
    except Exception:
        pass
    return conn


def query_all(sql: str, params: tuple = ()):
    cur = g.db.execute(sql, params)
    return cur.fetchall()


def query_one(sql: str, params: tuple = ()):  # returns sqlite3.Row or None
    cur = g.db.execute(sql, params)
    return cur.fetchone()


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute('PRAGMA foreign_keys = ON;')
    
    # Add branch_name column if it doesn't exist
    try:
        conn.execute('ALTER TABLE orders ADD COLUMN branch_name TEXT;')
    except sqlite3.OperationalError:
        # Column already exists, ignore
        pass
    # Add is_active column to products if it doesn't exist
    try:
        conn.execute('ALTER TABLE products ADD COLUMN is_active BOOLEAN DEFAULT 1;')
    except sqlite3.OperationalError:
        # Column already exists
        pass
    
    conn.executescript(
        '''
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            icon TEXT DEFAULT '📦'
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            image_path TEXT,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            is_active BOOLEAN DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS product_variants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            size TEXT,
            image_path TEXT,
            price_modifier REAL DEFAULT 0,
            is_default BOOLEAN DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            branch_name TEXT,
            created_at TEXT NOT NULL,
            status TEXT DEFAULT 'pending'
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            variant_id INTEGER REFERENCES product_variants(id) ON DELETE SET NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS chefs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT,
            created_at TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS chef_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chef_id INTEGER NOT NULL REFERENCES chefs(id) ON DELETE CASCADE,
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            UNIQUE(chef_id, category_id)
        );

        CREATE TABLE IF NOT EXISTS user_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            payload TEXT,
            created_at TEXT NOT NULL,
            read INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS pos_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT,
            created_at TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            pos_user_id INTEGER NOT NULL REFERENCES pos_users(id),
            customer_name TEXT NOT NULL,
            total_amount REAL NOT NULL,
            payment_method TEXT NOT NULL, -- 'cash' or 'credit'
            payment_status TEXT DEFAULT 'pending', -- 'pending', 'paid', 'cancelled'
            created_at TEXT NOT NULL,
            paid_at TEXT,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS invoice_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
            product_name TEXT NOT NULL,
            variant_name TEXT,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            total_price REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS company_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL DEFAULT 'شركة المطعم',
            company_logo TEXT,
            company_address TEXT,
            company_phone TEXT,
            company_email TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS customer_balances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            balance REAL NOT NULL DEFAULT 0,
            last_updated TEXT NOT NULL,
            UNIQUE(user_id)
        );

        CREATE TABLE IF NOT EXISTS daily_invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            invoice_date TEXT NOT NULL,
            total_amount REAL NOT NULL,
            paid_amount REAL NOT NULL DEFAULT 0,
            balance_amount REAL NOT NULL DEFAULT 0,
            invoice_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            status TEXT DEFAULT 'pending' -- 'pending', 'paid', 'partial'
        );

        CREATE TABLE IF NOT EXISTS supervisors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT,
            created_at TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS item_receipts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            supervisor_id INTEGER NOT NULL REFERENCES supervisors(id),
            chef_id INTEGER NOT NULL REFERENCES chefs(id),
            order_item_id INTEGER NOT NULL REFERENCES order_items(id),
            required_quantity INTEGER NOT NULL,
            received_quantity INTEGER NOT NULL,
            difference_quantity INTEGER NOT NULL, -- required - received
            receipt_date TEXT NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL
        );

        '''
    )
    # Performance indexes (idempotent)
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_orders_user_created ON orders(user_id, created_at)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders(status, created_at)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_invoices_pos_user ON invoices(pos_user_id, created_at)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_invoices_payment_status ON invoices(payment_status, created_at)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_daily_invoices_user_date ON daily_invoices(user_id, invoice_date)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_customer_balances_user ON customer_balances(user_id)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_item_receipts_supervisor ON item_receipts(supervisor_id, receipt_date)')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('CREATE INDEX IF NOT EXISTS idx_item_receipts_chef ON item_receipts(chef_id, receipt_date)')
    except sqlite3.OperationalError:
        pass
    # Add approval/status columns to users if missing
    try:
        conn.execute('ALTER TABLE users ADD COLUMN approved BOOLEAN DEFAULT 0;')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT 0;')
    except sqlite3.OperationalError:
        pass
    conn.commit()


# تم إلغاء التجزئة بناءً على طلب العميل — نحتفظ بكلمات المرور كما هي


if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT', 5000))
    # Disable debug for production hosting like PythonAnywhere
    app.run(host='0.0.0.0', port=port, debug=False)


