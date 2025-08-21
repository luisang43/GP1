from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime, timedelta
import sqlite3
import os
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch
import io

app = Flask(__name__, template_folder='templates')
app.secret_key = 'tu_clave_secreta_aqui_cambiala'

# Configuración de la base de datos
DATABASE = 'prestamos.db'

def init_db():
    """Inicializar la base de datos con las tablas necesarias"""
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    cursor.execute('DROP TABLE IF EXISTS settings')
    
    # Tabla de usuarios
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP,
            failed_attempts INTEGER DEFAULT 0,
            locked_until TIMESTAMP
        )
    ''')
    
    # Tabla de clientes
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            cedula TEXT UNIQUE NOT NULL,
            phone TEXT,
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Tabla de préstamos
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS loans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            interest_rate REAL NOT NULL,
            term INTEGER NOT NULL,
            frequency TEXT NOT NULL,
            installment REAL NOT NULL,
            total_amount REAL NOT NULL,
            balance REAL NOT NULL,
            status TEXT DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            due_date DATE,
            FOREIGN KEY (client_id) REFERENCES clients (id)
        )
    ''')
    
    # Tabla de pagos
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            payment_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            receipt_number TEXT,
            notes TEXT,
            FOREIGN KEY (loan_id) REFERENCES loans (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Insertar usuario administrador por defecto
    cursor.execute('SELECT COUNT(*) FROM users WHERE username = ?', ('admin',))
    if cursor.fetchone()[0] == 0:
        admin_password = generate_password_hash('admin123')
        cursor.execute('''
            INSERT INTO users (username, password_hash, role) 
            VALUES (?, ?, ?)
        ''', ('admin', admin_password, 'admin'))
    
    # Insertar configuraciones por defecto
    default_settings = [
        ('company_name', 'Mi Empresa de Préstamos'),
        ('company_address', 'Dirección de la empresa'),
        ('company_phone', 'Teléfono de contacto'),
        ('default_interest_rate', '10.0'),
        ('currency', 'RD$')
    ]
    
    for key, value in default_settings:
        cursor.execute('INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)', (key, value))
    
    conn.commit()
    conn.close()

def get_db_connection():
    """Obtener conexión a la base de datos"""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def login_required(f):
    """Decorador para requerir autenticación"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Debes iniciar sesión para acceder a esta página', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    """Decorador para requerir permisos de administrador"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        
        conn = get_db_connection()
        user = conn.execute('SELECT role FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        conn.close()
        
        if not user or user['role'] != 'admin':
            flash('No tienes permisos para acceder a esta página', 'error')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function

# Funciones de base de datos
def get_user_by_username(username):
    """Obtener usuario por nombre de usuario"""
    conn = get_db_connection()
    user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    conn.close()
    return user

def get_all_clients():
    """Obtener todos los clientes"""
    conn = get_db_connection()
    clients = conn.execute('SELECT * FROM clients ORDER BY name').fetchall()
    conn.close()
    return clients

def search_clients(search):
    """Buscar clientes por nombre o cédula"""
    conn = get_db_connection()
    clients = conn.execute('''
        SELECT * FROM clients 
        WHERE name LIKE ? OR cedula LIKE ? 
        ORDER BY name
    ''', (f'%{search}%', f'%{search}%')).fetchall()
    conn.close()
    return clients

def add_client_to_db(name, cedula, phone, address):
    """Agregar cliente a la base de datos"""
    try:
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO clients (name, cedula, phone, address) 
            VALUES (?, ?, ?, ?)
        ''', (name, cedula, phone, address))
        conn.commit()
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False

def get_client_by_id(client_id):
    """Obtener cliente por ID"""
    conn = get_db_connection()
    client = conn.execute('SELECT * FROM clients WHERE id = ?', (client_id,)).fetchone()
    conn.close()
    return client

def update_client(client_id, name, cedula, phone, address):
    """Actualizar información del cliente"""
    try:
        conn = get_db_connection()
        conn.execute('''
            UPDATE clients 
            SET name = ?, cedula = ?, phone = ?, address = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (name, cedula, phone, address, client_id))
        conn.commit()
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False

def get_all_loans():
    """Obtener todos los préstamos con información del cliente"""
    conn = get_db_connection()
    loans = conn.execute('''
        SELECT l.*, c.name as client_name, c.cedula 
        FROM loans l 
        JOIN clients c ON l.client_id = c.id 
        ORDER BY l.created_at DESC
    ''').fetchall()
    conn.close()
    return loans

def search_loans(search, status_filter):
    """Buscar préstamos por cliente o estado"""
    conn = get_db_connection()
    query = '''
        SELECT l.*, c.name as client_name 
        FROM loans l 
        JOIN clients c ON l.client_id = c.id 
        WHERE 1=1
    '''
    params = []
    
    if search:
        query += ' AND (c.name LIKE ? OR c.cedula LIKE ?)'
        params.extend([f'%{search}%', f'%{search}%'])
    
    if status_filter:
        query += ' AND l.status = ?'
        params.append(status_filter)
    
    query += ' ORDER BY l.created_at DESC'
    
    loans = conn.execute(query, params).fetchall()
    conn.close()
    return loans

def calculate_loan_details(amount, interest_rate, term, frequency):
    """Calcular detalles del préstamo"""
    # Calcular cuota según frecuencia
    if frequency == 'daily':
        installment = (amount * (1 + interest_rate/100)) / term
    elif frequency == 'weekly':
        installment = (amount * (1 + interest_rate/100)) / term
    elif frequency == 'biweekly':
        installment = (amount * (1 + interest_rate/100)) / term
    elif frequency == 'monthly':
        installment = (amount * (1 + interest_rate/100)) / term
    
    total_amount = installment * term
    
    return {
        'installment': round(installment, 2),
        'total_amount': round(total_amount, 2),
        'total_interest': round(total_amount - amount, 2)
    }

def add_loan_to_db(client_id, amount, interest_rate, term, frequency, installment, total_amount):
    """Agregar préstamo a la base de datos"""
    try:
        # Calcular fecha de vencimiento
        if frequency == 'daily':
            due_date = datetime.now() + timedelta(days=term)
        elif frequency == 'weekly':
            due_date = datetime.now() + timedelta(weeks=term)
        elif frequency == 'biweekly':
            due_date = datetime.now() + timedelta(weeks=term*2)
        elif frequency == 'monthly':
            due_date = datetime.now() + timedelta(days=term*30)
        
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO loans (client_id, amount, interest_rate, term, frequency, 
                             installment, total_amount, balance, due_date) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (client_id, amount, interest_rate, term, frequency, 
              installment, total_amount, total_amount, due_date.date()))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error al agregar préstamo: {e}")
        return False

def get_active_loans():
    """Obtener préstamos activos"""
    conn = get_db_connection()
    loans = conn.execute('''
        SELECT l.*, c.name as client_name 
        FROM loans l 
        JOIN clients c ON l.client_id = c.id 
        WHERE l.status = 'active' AND l.balance > 0
        ORDER BY c.name
    ''').fetchall()
    conn.close()
    return loans

def add_payment_to_db(loan_id, amount):
    """Agregar pago a la base de datos"""
    try:
        conn = get_db_connection()
        
        # Obtener préstamo actual
        loan = conn.execute('SELECT * FROM loans WHERE id = ?', (loan_id,)).fetchone()
        if not loan:
            return False
        
        # Generar número de recibo
        receipt_number = f"REC-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        # Insertar pago
        conn.execute('''
            INSERT INTO payments (loan_id, amount, receipt_number) 
            VALUES (?, ?, ?)
        ''', (loan_id, amount, receipt_number))
        
        # Actualizar balance del préstamo
        new_balance = loan['balance'] - amount
        status = 'paid' if new_balance <= 0 else 'active'
        
        conn.execute('''
            UPDATE loans 
            SET balance = ?, status = ? 
            WHERE id = ?
        ''', (max(0, new_balance), status, loan_id))
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error al agregar pago: {e}")
        return False

def get_all_payments():
    """Obtener todos los pagos"""
    conn = get_db_connection()
    payments = conn.execute('''
        SELECT p.*, c.name as client_name, l.amount as loan_amount
        FROM payments p
        JOIN loans l ON p.loan_id = l.id
        JOIN clients c ON l.client_id = c.id
        ORDER BY p.payment_date DESC
    ''').fetchall()
    conn.close()
    return payments

def search_payments(search):
    """Buscar pagos por cliente o número de recibo"""
    conn = get_db_connection()
    payments = conn.execute('''
        SELECT p.*, c.name as client_name, c.cedula, c.phone, c.address
        FROM payments p
        JOIN loans l ON p.loan_id = l.id
        JOIN clients c ON l.client_id = c.id
        WHERE c.name LIKE ? OR p.receipt_number LIKE ?
        ORDER BY p.payment_date DESC
    ''', (f'%{search}%', f'%{search}%')).fetchall()
    conn.close()
    return payments

def get_all_users():
    """Obtener todos los usuarios"""
    conn = get_db_connection()
    users = conn.execute('SELECT id, username, role, created_at, last_login FROM users').fetchall()
    conn.close()
    return users

def get_collections_data(date_filter):
    """Obtener datos de cobranza para una fecha específica"""
    conn = get_db_connection()
    
    # Préstamos con pagos vencidos
    overdue = conn.execute('''
        SELECT l.*, c.name as client_name, c.phone, c.address
        FROM loans l
        JOIN clients c ON l.client_id = c.id
        WHERE l.status = 'active' AND l.due_date < ? AND l.balance > 0
        ORDER BY l.due_date
    ''', (date_filter,)).fetchall()
    
    # Préstamos con pagos para hoy
    today = conn.execute('''
        SELECT l.*, c.name as client_name, c.phone, c.address
        FROM loans l
        JOIN clients c ON l.client_id = c.id
        WHERE l.status = 'active' AND l.due_date = ? AND l.balance > 0
        ORDER BY c.name
    ''', (date_filter,)).fetchall()
    
    # Próximos pagos (próximos 7 días)
    upcoming = conn.execute('''
        SELECT l.*, c.name as client_name, c.phone, c.address
        FROM loans l
        JOIN clients c ON l.client_id = c.id
        WHERE l.status = 'active' AND l.due_date > ? AND l.due_date <= date(?, '+7 days') AND l.balance > 0
        ORDER BY l.due_date
    ''', (date_filter, date_filter)).fetchall()
    
    conn.close()
    
    return {
        'overdue': overdue,
        'today': today,
        'upcoming': upcoming,
        'total_overdue': len(overdue),
        'total_today': len(today),
        'total_upcoming': len(upcoming)
    }

def generate_payment_receipt(payment_id):
    """Generar recibo de pago en PDF"""
    conn = get_db_connection()
    payment_data = conn.execute('''
        SELECT p.*, c.name as client_name, c.cedula, c.phone, c.address,
               l.amount as loan_amount, l.balance, l.interest_rate
        FROM payments p
        JOIN loans l ON p.loan_id = l.id
        JOIN clients c ON l.client_id = c.id
        WHERE p.id = ?
    ''', (payment_id,)).fetchone()
    
    settings = conn.execute('SELECT key, value FROM settings').fetchall()
    settings_dict = {s['key']: s['value'] for s in settings}
    conn.close()
    
    if not payment_data:
        return None
    
    # Crear PDF en memoria
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    
    # Encabezado de la empresa
    p.setFont("Helvetica-Bold", 16)
    p.drawString(50, height - 50, settings_dict.get('company_name', 'Mi Empresa'))
    
    p.setFont("Helvetica", 10)
    p.drawString(50, height - 70, settings_dict.get('company_address', ''))
    p.drawString(50, height - 85, f"Tel: {settings_dict.get('company_phone', '')}")
    
    # Título del recibo
    p.setFont("Helvetica-Bold", 14)
    p.drawString(50, height - 120, "RECIBO DE PAGO")
    
    # Información del recibo
    p.setFont("Helvetica", 10)
    y_pos = height - 150
    
    p.drawString(50, y_pos, f"Número de Recibo: {payment_data['receipt_number']}")
    p.drawString(300, y_pos, f"Fecha: {payment_data['payment_date'][:10]}")
    
    y_pos -= 30
    p.drawString(50, y_pos, f"Cliente: {payment_data['client_name']}")
    p.drawString(300, y_pos, f"Cédula: {payment_data['cedula']}")
    
    y_pos -= 20
    p.drawString(50, y_pos, f"Teléfono: {payment_data['phone']}")
    
    y_pos -= 20
    p.drawString(50, y_pos, f"Dirección: {payment_data['address']}")
    
    # Detalles del pago
    y_pos -= 40
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y_pos, "DETALLES DEL PAGO")
    
    y_pos -= 25
    p.setFont("Helvetica", 10)
    currency = settings_dict.get('currency', 'RD$')
    
    p.drawString(50, y_pos, f"Monto del Préstamo: {currency} {payment_data['loan_amount']:,.2f}")
    y_pos -= 20
    p.drawString(50, y_pos, f"Monto Pagado: {currency} {payment_data['amount']:,.2f}")
    y_pos -= 20
    p.drawString(50, y_pos, f"Balance Restante: {currency} {payment_data['balance']:,.2f}")
    
    # Firma
    y_pos -= 60
    p.drawString(50, y_pos, "Recibido por: _________________________")
    p.drawString(300, y_pos, "Firma: _________________________")
    
    p.showPage()
    p.save()
    
    buffer.seek(0)
    return buffer

# Rutas de la aplicación
@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        user = get_user_by_username(username)
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            
            # Actualizar último login
            conn = get_db_connection()
            conn.execute('UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?', (user['id'],))
            conn.commit()
            conn.close()
            
            flash('Inicio de sesión exitoso', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Usuario o contraseña incorrectos', 'error')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Has cerrado sesión exitosamente', 'success')
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db_connection()
    
    # Estadísticas del dashboard
    total_clients = conn.execute('SELECT COUNT(*) FROM clients').fetchone()[0]
    active_loans = conn.execute('SELECT COUNT(*) FROM loans WHERE status = "active"').fetchone()[0]
    total_amount_lent = conn.execute('SELECT COALESCE(SUM(amount), 0) FROM loans WHERE status = "active"').fetchone()[0]
    total_collected = conn.execute('SELECT COALESCE(SUM(amount), 0) FROM payments').fetchone()[0]
    recent_loans = conn.execute('''
        SELECT p.*, c.name as client_name 
        FROM payments p
        JOIN loans l ON p.loan_id = l.id
        JOIN clients c ON l.client_id = c.id
        ORDER BY p.payment_date DESC LIMIT 5
    ''').fetchall()
    
    conn.close()
    
    return render_template('dashboard.html', 
                         total_clients=total_clients,
                         active_loans=active_loans,
                         total_amount_lent=total_amount_lent,
                         total_collected=total_collected,
                         recent_loans=recent_loans)

@app.route('/clients')
@login_required
def clients():
    search = request.args.get('search', '')
    clients = search_clients(search) if search else get_all_clients()
    return render_template('clientes.html', clients=clients, search=search)

@app.route('/add_client', methods=['GET', 'POST'])
@login_required
def add_client():
    if request.method == 'POST':
        name = request.form['name']
        cedula = request.form['cedula']
        phone = request.form['phone']
        address = request.form['address']
        
        if add_client_to_db(name, cedula, phone, address):
            flash('Cliente agregado exitosamente', 'success')
            return redirect(url_for('clients'))
        else:
            flash('Error: La cédula ya existe en el sistema', 'error')
    
    return render_template('agregar_cliente.html')

@app.route('/edit_client/<int:client_id>', methods=['GET', 'POST'])
@login_required
def edit_client(client_id):
    client = get_client_by_id(client_id)
    if not client:
        flash('Cliente no encontrado', 'error')
        return redirect(url_for('clients'))
    
    if request.method == 'POST':
        name = request.form['name']
        cedula = request.form['cedula']
        phone = request.form['phone']
        address = request.form['address']
        
        if update_client(client_id, name, cedula, phone, address):
            flash('Cliente actualizado exitosamente', 'success')
            return redirect(url_for('clients'))
        else:
            flash('Error al actualizar cliente', 'error')
    
    return render_template('editar_cliente.html', client=client)

@app.route('/loans')
@login_required
def loans():
    search = request.args.get('search', '')
    status_filter = request.args.get('status', '')
    loans = search_loans(search, status_filter)
    return render_template('prestamos.html', loans=loans, search=search, status_filter=status_filter)

@app.route('/add_loan', methods=['GET', 'POST'])
@login_required
def add_loan():
    if request.method == 'POST':
        client_id = request.form['client_id']
        amount = float(request.form['amount'])
        interest_rate = float(request.form['interest_rate'])
        term = int(request.form['term'])
        frequency = request.form['frequency']
        
        loan_details = calculate_loan_details(amount, interest_rate, term, frequency)
        
        if add_loan_to_db(client_id, amount, interest_rate, term, frequency, 
                         loan_details['installment'], loan_details['total_amount']):
            flash('Préstamo agregado exitosamente', 'success')
            return redirect(url_for('loans'))
        else:
            flash('Error al agregar préstamo', 'error')
    
    clients = get_all_clients()
    rates = {
        'daily': 0.05,    # 5% diario
        'weekly': 0.10,   # 10% semanal
        'biweekly': 0.15, # 15% quincenal
        'monthly': 0.20   # 20% mensual
    }
    return render_template('agregar_prestamo.html', clients=clients, rates=rates)

@app.route('/payments')
@login_required
def payments():
    search = request.args.get('search', '')
    payments = search_payments(search) if search else get_all_payments()
    return render_template('pagos.html', payments=payments, search=search)

@app.route('/add_payment', methods=['GET', 'POST'])
@login_required
def add_payment():
    if request.method == 'POST':
        loan_id = request.form['loan_id']
        amount = float(request.form['amount'])
        
        if add_payment_to_db(loan_id, amount):
            flash('Pago registrado exitosamente', 'success')
            return redirect(url_for('payments'))
        else:
            flash('Error al registrar pago', 'error')
    
    loans = get_active_loans()
    return render_template('agregar_pago.html', loans=loans, datetime=datetime)

@app.route('/recibo/<int:payment_id>')
@login_required
def download_receipt(payment_id):
    """Descargar recibo de pago en PDF"""
    buffer = generate_payment_receipt(payment_id)
    if buffer:
        return send_file(buffer, as_attachment=True, 
                        download_name=f'recibo_{payment_id}.pdf',
                        mimetype='application/pdf')
    else:
        flash('Recibo no encontrado', 'error')
        return redirect(url_for('payments'))

@app.route('/users')
@login_required
@admin_required
def users():
    users = get_all_users()
    return render_template('usuarios.html', users=users)

@app.route('/collections')
@login_required
def collections():
    date_filter = request.args.get('date', datetime.now().strftime('%Y-%m-%d'))
    view_type = request.args.get('view', 'today')
    
    conn = get_db_connection()
    
    stats = {}
    
    # Pagos esperados hoy
    today_due = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(installment), 0) as amount
        FROM loans l
        WHERE l.status = 'active' AND l.due_date = ? AND l.balance > 0
    ''', (date_filter,)).fetchone()
    stats['today_due_count'] = today_due['count']
    stats['today_due_amount'] = today_due['amount']
    
    # Pagos cobrados hoy
    today_collected = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(amount), 0) as amount
        FROM payments
        WHERE DATE(payment_date) = ?
    ''', (date_filter,)).fetchone()
    stats['today_collected_count'] = today_collected['count']
    stats['today_collected_amount'] = today_collected['amount']
    
    # Pagos vencidos
    overdue = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(installment), 0) as amount
        FROM loans l
        WHERE l.status = 'active' AND l.due_date < ? AND l.balance > 0
    ''', (date_filter,)).fetchone()
    stats['overdue_count'] = overdue['count']
    stats['overdue_amount'] = overdue['amount']
    
    # Cobros de la semana
    week_start = (datetime.strptime(date_filter, '%Y-%m-%d') - timedelta(days=7)).strftime('%Y-%m-%d')
    week_collected = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(amount), 0) as amount
        FROM payments
        WHERE DATE(payment_date) BETWEEN ? AND ?
    ''', (week_start, date_filter)).fetchone()
    stats['week_collected_count'] = week_collected['count']
    stats['week_collected_amount'] = week_collected['amount']
    
    # Obtener datos según el tipo de vista
    collections = []
    if view_type == 'today':
        collections = conn.execute('''
            SELECT l.*, c.name as client_name, c.cedula, c.phone, c.address, c.id as client_id,
                   l.id as loan_id, l.installment as installment_amount
            FROM loans l
            JOIN clients c ON l.client_id = c.id
            WHERE l.status = 'active' AND l.due_date = ? AND l.balance > 0
            ORDER BY c.name
        ''', (date_filter,)).fetchall()
    elif view_type == 'overdue':
        collections = conn.execute('''
            SELECT l.*, c.name as client_name, c.cedula, c.phone, c.address, c.id as client_id,
                   l.id as loan_id, l.installment as installment_amount,
                   julianday(?) - julianday(l.due_date) as days_overdue
            FROM loans l
            JOIN clients c ON l.client_id = c.id
            WHERE l.status = 'active' AND l.due_date < ? AND l.balance > 0
            ORDER BY l.due_date
        ''', (date_filter, date_filter)).fetchall()
    elif view_type == 'upcoming':
        collections = conn.execute('''
            SELECT l.*, c.name as client_name, c.cedula, c.phone, c.address, c.id as client_id,
                   l.id as loan_id, l.installment as installment_amount, l.due_date as next_due_date
            FROM loans l
            JOIN clients c ON l.client_id = c.id
            WHERE l.status = 'active' AND l.due_date > ? AND l.due_date <= date(?, '+7 days') AND l.balance > 0
            ORDER BY l.due_date
        ''', (date_filter, date_filter)).fetchall()
    else:  # all
        collections = conn.execute('''
            SELECT l.*, c.name as client_name, c.cedula, c.phone, c.address, c.id as client_id,
                   l.id as loan_id, l.installment as installment_amount
            FROM loans l
            JOIN clients c ON l.client_id = c.id
            WHERE l.status = 'active' AND l.balance > 0
            ORDER BY c.name
        ''').fetchall()
    
    conn.close()
    
    return render_template('cobranzas.html', 
                         collections=collections, 
                         stats=stats,
                         target_date=date_filter,
                         view_type=view_type)

@app.route('/settings')
@login_required
@admin_required
def settings():
    conn = get_db_connection()
    settings = conn.execute('SELECT key, value FROM settings').fetchall()
    conn.close()
    settings_dict = {s['key']: s['value'] for s in settings}
    return render_template('configuracion.html', settings=settings_dict)

@app.route('/reports')
@login_required
def reports():
    conn = get_db_connection()
    
    # Estadísticas generales
    stats = {
        'total_clients': conn.execute('SELECT COUNT(*) FROM clients').fetchone()[0],
        'active_loans': conn.execute('SELECT COUNT(*) FROM loans WHERE status = "active"').fetchone()[0],
        'total_disbursed': conn.execute('SELECT SUM(amount) FROM loans').fetchone()[0] or 0,
        'total_collected': conn.execute('SELECT SUM(amount) FROM payments').fetchone()[0] or 0,
        'pending_balance': conn.execute('SELECT SUM(balance) FROM loans WHERE status = "active"').fetchone()[0] or 0
    }
    
    conn.close()
    return render_template('informes.html', stats=stats)

@app.route('/change_password', methods=['GET', 'POST'])
@login_required
def change_password():
    """Cambiar contraseña del usuario"""
    if request.method == 'POST':
        current_password = request.form['current_password']
        new_password = request.form['new_password']
        confirm_password = request.form['confirm_password']
        
        # Verificar contraseña actual
        conn = get_db_connection()
        user = conn.execute('SELECT password_hash FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        
        if not user or not check_password_hash(user['password_hash'], current_password):
            flash('Contraseña actual incorrecta', 'error')
            conn.close()
            return render_template('cambiar_contraseña.html')
        
        # Verificar que las nuevas contraseñas coincidan
        if new_password != confirm_password:
            flash('Las nuevas contraseñas no coinciden', 'error')
            conn.close()
            return render_template('cambiar_contraseña.html')
        
        # Actualizar contraseña
        new_password_hash = generate_password_hash(new_password)
        conn.execute('UPDATE users SET password_hash = ? WHERE id = ?', 
                    (new_password_hash, session['user_id']))
        conn.commit()
        conn.close()
        
        flash('Contraseña cambiada exitosamente', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('cambiar_contraseña.html')

@app.route('/quick_payment', methods=['POST'])
@login_required
def quick_payment():
    """Registrar pago rápido desde la interfaz de cobranza"""
    loan_id = request.form['loan_id']
    amount = float(request.form['amount'])
    
    if add_payment_to_db(loan_id, amount):
        flash('Pago registrado exitosamente', 'success')
    else:
        flash('Error al registrar pago', 'error')
    
    return redirect(url_for('collections'))

if __name__ == '__main__':
    # Inicializar base de datos solo si no existe
    if not os.path.exists('prestamos.db'):
        init_db()
    app.run(debug=True, host='0.0.0.0', port=5000)


