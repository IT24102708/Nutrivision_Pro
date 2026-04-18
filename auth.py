# auth.py
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
import mysql.connector
from config import db_config
from werkzeug.security import generate_password_hash, check_password_hash # NEW SECURITY IMPORT
import re

# Create the Blueprint
auth_bp = Blueprint('auth', __name__)

# PUBLIC LANDING PAGE 
@auth_bp.route('/')
def index():
    if 'user_id' in session: return redirect(url_for('home'))
    
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM health_tips")
        tips = cursor.fetchall()
        conn.close()
        return render_template('index.html', tips=tips)
    except:
        return render_template('index.html', tips=[])

# AUTHENTICATION 
@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET': return render_template('login.html')

    email = request.form.get('email')
    password = request.form.get('password')
    
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        
        # 1. Fetch user by email only
        cursor.execute("SELECT * FROM user WHERE email = %s", (email,))
        user = cursor.fetchone()
        conn.close()

        # 2. Securely check if the typed password matches the database hash
        if user and check_password_hash(user['password'], password):
            if user['is_approved'] == 0:
                flash('Your account is pending Admin approval. Please wait for confirmation.', 'error')
                return redirect(url_for('auth.login'))

            # --- NEW FIX: UPDATE LAST LOGIN DATE FOR ADMIN TRACKING ---
            # We open a quick connection to update the date now that the password is verified
            update_conn = mysql.connector.connect(**db_config)
            update_cursor = update_conn.cursor()
            update_cursor.execute("UPDATE user SET last_log_date = CURRENT_DATE() WHERE id = %s", (user['id'],))
            update_conn.commit()
            update_conn.close()
            # ----------------------------------------------------------

            session['user_id'] = user['id']
            session['user_role'] = user['role']
            session['user_name'] = user['name']
            
            if user['role'] == 'admin':
                return redirect(url_for('admin.admin_dashboard'))
            else:
                return redirect(url_for('home'))
        else:
            flash('Invalid Email or Password', 'error')
            return redirect(url_for('auth.login'))
    except Exception as e: return f"Error: {e}"

# --- NEW: CHANGE PASSWORD & LOGIN ROUTE ---
@auth_bp.route('/change_password', methods=['POST'])
def change_password():
    email = request.form.get('email')
    current_password = request.form.get('current_password')
    new_password = request.form.get('new_password')
    confirm_password = request.form.get('confirm_password')

    # 1. Frontend validation safety checks
    if new_password != confirm_password:
        flash('Error: New passwords do not match.', 'error')
        return redirect(url_for('auth.login'))

    if not re.match(r'^(?=.*[A-Za-z])(?=.*\d)(?=.*[\W_]).{8,}$', new_password):
        flash('Error: New password must be at least 8 characters, and include a letter, a number, and a symbol.', 'error')
        return redirect(url_for('auth.login'))

    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        # 2. Fetch user by email
        cursor.execute("SELECT * FROM user WHERE email = %s", (email,))
        user = cursor.fetchone()

        # 3. Verify their CURRENT password matches the database
        if user and check_password_hash(user['password'], current_password):
            if user['is_approved'] == 0:
                conn.close()
                flash('Your account is pending Admin approval. Please wait for confirmation.', 'error')
                return redirect(url_for('auth.login'))

            # 4. Hash the NEW password and update the database (also update last_log_date!)
            hashed_new_password = generate_password_hash(new_password)
            cursor.execute("UPDATE user SET password = %s, last_log_date = CURRENT_DATE() WHERE id = %s", (hashed_new_password, user['id']))
            conn.commit()
            conn.close()

            # 5. Log the user in automatically
            session['user_id'] = user['id']
            session['user_role'] = user['role']
            session['user_name'] = user['name']

            flash('Password changed successfully!', 'success')
            
            # 6. Redirect to the correct dashboard
            if user['role'] == 'admin':
                return redirect(url_for('admin.admin_dashboard'))
            else:
                return redirect(url_for('home'))
        else:
            conn.close()
            flash('Invalid Email or Current Password', 'error')
            return redirect(url_for('auth.login'))
            
    except Exception as e: 
        return f"Error: {e}"

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'GET': return render_template('register.html')

    name = request.form.get('name')
    email = request.form.get('email')
    password = request.form.get('password')
    role = request.form.get('role')
    specialization = request.form.get('specialization') if role == 'doctor' else None

    is_approved = 1 if role == 'patient' else 0

    # --- NEW: BACKEND PASSWORD VALIDATION ---
    # Requires: 8+ chars, at least one letter, one number, and one symbol
    if not re.match(r'^(?=.*[A-Za-z])(?=.*\d)(?=.*[\W_]).{8,}$', password):
        flash('Error: Password must be at least 8 characters, and include a letter, a number, and a symbol.', 'error')
        return redirect(url_for('auth.register'))
    # ----------------------------------------

    try:
        conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
        
        cursor.execute("SELECT * FROM user WHERE email = %s", (email,))
        if cursor.fetchone():
            flash('Error: Email already registered!', 'error')
            return redirect(url_for('auth.register'))

        # 3. Hash the password before inserting into the database
        hashed_password = generate_password_hash(password)

        sql = "INSERT INTO user (name, email, password, role, specialization, is_approved) VALUES (%s, %s, %s, %s, %s, %s)"
        # Use hashed_password here instead of the plain text password
        cursor.execute(sql, (name, email, hashed_password, role, specialization, is_approved))
        conn.commit(); conn.close()

        if role == 'patient':
            flash('Account Created Successfully! You can now log in.', 'success')
            return redirect(url_for('auth.login'))
        else:
            flash('Account Created! Please wait for Admin approval.', 'success')
            return redirect(url_for('auth.login'))
    except Exception as e: return f"Error: {e}"
    
@auth_bp.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth.login'))