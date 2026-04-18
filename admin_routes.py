# admin_routes.py
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
import mysql.connector
from datetime import datetime
from config import db_config

# Create the Blueprint
admin_bp = Blueprint('admin', __name__)

# ADMIN DASHBOARD & FEATURES 

@admin_bp.route('/admin_dashboard')
def admin_dashboard():
    if session.get('user_role') != 'admin': return redirect(url_for('auth.login'))

    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        # 1. Stats
        cursor.execute("SELECT role, COUNT(*) as count FROM user WHERE is_approved = 1 GROUP BY role")
        stats = {row['role'] + 's': row['count'] for row in cursor.fetchall()}
        
        for k in ['patients', 'doctors', 'nutritionists']: 
            if k not in stats: stats[k] = 0

        # 2. Pending Users
        cursor.execute("SELECT * FROM user WHERE is_approved = 0")
        pending_users = cursor.fetchall()

        # 3. Notifications 
        cursor.execute("SELECT a.*, u.name as target_name FROM announcements a LEFT JOIN user u ON a.target_id = u.id ORDER BY a.created_at DESC")
        announcements = cursor.fetchall()

        # 4. All Users (Now fetching last_log_date!)
        cursor.execute("SELECT id, name, email, role, last_log_date FROM user WHERE is_approved = 1 ORDER BY role, name")
        all_users = cursor.fetchall()
        
        # --- NEW: Separate users for the UI cards ---
        patients_list = [u for u in all_users if u['role'] == 'patient']
        doctors_list = [u for u in all_users if u['role'] == 'doctor']
        nutritionists_list = [u for u in all_users if u['role'] == 'nutritionist']

        # 5. Health Tips 
        cursor.execute("SELECT * FROM health_tips")
        tips = cursor.fetchall()

        conn.close()
        return render_template('admin_dashboard.html', 
                               stats=stats, 
                               pending_users=pending_users, 
                               announcements=announcements, 
                               users=all_users, # Kept for backward compatibility
                               patients=patients_list, 
                               doctors=doctors_list, 
                               nutritionists=nutritionists_list, 
                               tips=tips)
    except Exception as e: return f"Error: {e}"

# ADMIN ACTIONS 
@admin_bp.route('/approve_user', methods=['POST'])
def approve_user():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("UPDATE user SET is_approved = 1 WHERE id = %s", (request.form.get('user_id'),))
    conn.commit(); conn.close()
    flash('User Approved Successfully!', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/reject_user', methods=['POST'])
def reject_user():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("DELETE FROM user WHERE id = %s", (request.form.get('user_id'),))
    conn.commit(); conn.close()
    flash('User Rejected and Deleted.', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/delete_user', methods=['POST'])
def delete_user():
    try:
        user_id = request.form.get('user_id')
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()

        # CASCADE DELETE
        cursor.execute("DELETE FROM health_log WHERE patient_id = %s", (user_id,))
        cursor.execute("DELETE FROM appointment WHERE patient_id = %s OR doctor_id = %s", (user_id, user_id))
        cursor.execute("DELETE FROM diet_plan WHERE patient_id = %s OR nutritionist_id = %s", (user_id, user_id))
        cursor.execute("DELETE FROM manual_diet_plan WHERE patient_id = %s OR nutritionist_id = %s", (user_id, user_id))
        cursor.execute("DELETE FROM badges WHERE user_id = %s", (user_id,))

        # DELETE THE USER
        cursor.execute("DELETE FROM user WHERE id = %s", (user_id,))
        conn.commit()
        conn.close()

        # REPLACED BROWSER ALERT WITH FLASH
        flash('User and all associated records have been completely deleted.', 'success')
        return redirect(url_for('admin.admin_dashboard'))

    except Exception as e:
        flash(f"Error: {e}", 'error')
        return redirect(url_for('admin.admin_dashboard'))
    
@admin_bp.route('/add_announcement', methods=['POST'])
def add_announcement():
    target = request.form.get('target_id')
    final_target = None if target == 'all' else target
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("INSERT INTO announcements (message, target_id, created_at) VALUES (%s, %s, %s)", (request.form.get('message'), final_target, datetime.now().strftime('%Y-%m-%d')))
    conn.commit(); conn.close()
    flash('Notification Posted Successfully!', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/delete_announcement', methods=['POST'])
def delete_announcement():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("DELETE FROM announcements WHERE id = %s", (request.form.get('ann_id'),))
    conn.commit(); conn.close()
    flash('Notification Deleted.', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/edit_announcement', methods=['POST'])
def edit_announcement():
    target = request.form.get('target_id')
    final_target = None if target == 'all' else target
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("UPDATE announcements SET message = %s, target_id = %s WHERE id = %s", (request.form.get('message'), final_target, request.form.get('ann_id')))
    conn.commit(); conn.close()
    flash('Notification Updated.', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/add_tip', methods=['POST'])
def add_tip():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("INSERT INTO health_tips (title, description, icon) VALUES (%s, %s, %s)", (request.form.get('title'), request.form.get('description'), request.form.get('icon')))
    conn.commit(); conn.close()
    flash('Landing Page Habit Added!', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/delete_tip', methods=['POST'])
def delete_tip():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("DELETE FROM health_tips WHERE id = %s", (request.form.get('tip_id'),))
    conn.commit(); conn.close()
    flash('Habit Removed from Landing Page.', 'success')
    return redirect(url_for('admin.admin_dashboard'))

@admin_bp.route('/edit_tip', methods=['POST'])
def edit_tip():
    if session.get('user_role') != 'admin': return redirect(url_for('auth.login'))
    
    tip_id = request.form.get('tip_id')
    title = request.form.get('title')
    description = request.form.get('description')
    icon = request.form.get('icon')
    
    try:
        conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
        cursor.execute("UPDATE health_tips SET title=%s, description=%s, icon=%s WHERE id=%s", (title, description, icon, tip_id))
        conn.commit(); conn.close()
        flash('Habit Updated!', 'success')
        return redirect(url_for('admin.admin_dashboard'))
    except Exception as e: 
        flash(f"Error: {e}", 'error')
        return redirect(url_for('admin.admin_dashboard'))