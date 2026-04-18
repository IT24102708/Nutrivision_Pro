# patient_routes.py
from flask import Blueprint, render_template, request, redirect, url_for, session
import mysql.connector
from datetime import datetime
from config import db_config
from datetime import timedelta # Add this to your imports at the top of the file!

# Create the Blueprint
patient_bp = Blueprint('patient', __name__)


# --- 4. PATIENT ROUTES ---

@patient_bp.route('/onboarding', methods=['GET', 'POST'])
def onboarding_logic():
    if request.method == 'GET': return render_template('onboarding.html')
    try:
        # --- NEW FIX: CALCULATE AGE FROM DOB ---
        dob_str = request.form.get('dob')
        dob = datetime.strptime(dob_str, '%Y-%m-%d').date()
        today = datetime.today().date()
        
        # Calculate exact age accounting for leap years and the current month/day
        calculated_age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        
        height = request.form.get('height')
        weight = request.form.get('weight')
        gender = request.form.get('gender')
        allergies = request.form.get('allergies')
        diet_goal = request.form.get('diet_goal')
        diet_pref = request.form.get('diet_preference')
        
        # Validate using the calculated age
        if float(height)<0 or float(weight)<0 or calculated_age<0: return "Error: Negative numbers or future date"
        
        conn=mysql.connector.connect(**db_config); cursor=conn.cursor()
        
        # Save the calculated_age to your existing 'age' column in the database
        cursor.execute("UPDATE user SET age=%s, height=%s, weight=%s, gender=%s, allergies=%s, diet_goal=%s, diet_preference=%s WHERE id=%s", 
                       (calculated_age, height, weight, gender, allergies, diet_goal, diet_pref, session['user_id']))
        
        conn.commit(); conn.close()
        return redirect(url_for('home'))
    except Exception as e: return f"Error: {e}"

@patient_bp.route('/update_health', methods=['POST'])
def update_health():
    try:
        age = request.form.get('age')
        height = request.form.get('height')
        weight = request.form.get('weight')
        
        if float(height) <= 0 or float(weight) <= 0 or int(age) <= 0:
            return "<script>alert('Error: Age, height, and weight must be positive numbers!'); window.location.href='/';</script>"

        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("UPDATE user SET age=%s, height=%s, weight=%s, gender=%s, allergies=%s, diet_goal=%s, diet_preference=%s WHERE id=%s", 
                       (age, height, weight, request.form.get('gender'), request.form.get('allergies'), request.form.get('diet_goal'), request.form.get('diet_preference'), session['user_id']))
        conn.commit()
        conn.close()
        return "<script>alert('Health Profile Updated!'); window.location.href='/';</script>"
    except Exception as e: 
        return f"Error: {e}"

@patient_bp.route('/book_appointment', methods=['POST'])
def book_appointment_logic():
    try:
        doctor_id = request.form.get('doctor_id'); date_str = request.form.get('date'); time_str = request.form.get('time')
        if len(time_str) == 5: time_str += ":00"
        if date_str < datetime.now().strftime('%Y-%m-%d'): return "<script>alert('Cannot book past dates'); window.location.href='/';</script>"
        
        conn = mysql.connector.connect(**db_config); cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM appointment WHERE doctor_id = %s AND date = %s AND time = %s AND status != 'Cancelled'", (doctor_id, date_str, time_str))
        if cursor.fetchone(): conn.close(); return "<script>alert('Slot taken!'); window.location.href='/';</script>"
        
        cursor.execute("INSERT INTO appointment (patient_id, doctor_id, date, time, notes, status) VALUES (%s, %s, %s, %s, %s, 'Pending')", (session['user_id'], doctor_id, date_str, time_str, request.form.get('notes')))
        conn.commit(); conn.close()
        return "<script>alert('Booked!'); window.location.href='/';</script>"
    except Exception as e: return f"Error: {e}"

@patient_bp.route('/my_appointments')
def my_appointments_view():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT a.*, u.name as doctor_name, u.specialization FROM appointment a JOIN user u ON a.doctor_id = u.id WHERE a.patient_id = %s ORDER BY a.date DESC", (session['user_id'],))
    data = cursor.fetchall(); conn.close()
    return render_template('my_appointments.html', appointments=data)

@patient_bp.route('/cancel_appointment', methods=['POST'])
def cancel_appointment_logic():
    conn=mysql.connector.connect(**db_config); cursor=conn.cursor()
    cursor.execute("UPDATE appointment SET status='Cancelled' WHERE id=%s", (request.form.get('appointment_id'),))
    conn.commit(); conn.close(); return redirect(url_for('patient.my_appointments_view'))

# ==========================================
# --- 5. PROGRESS & LOGS ---
# ==========================================


def recalculate_user_stats(patient_id, cursor):
    """Helper function to dynamically calculate true streaks and latest weight"""
    
    # 1. Recalculate True Streak
    cursor.execute("SELECT DISTINCT date FROM health_log WHERE patient_id = %s ORDER BY date DESC", (patient_id,))
    rows = cursor.fetchall()
    
    current_streak = 0
    last_log_date = None
    
    if rows:
        dates = [row['date'] for row in rows]
        today = datetime.now().date()
        
        # A streak is alive ONLY if they logged today OR yesterday
        if dates[0] == today or dates[0] == today - timedelta(days=1):
            current_streak = 1
            last_log_date = dates[0]
            
            # Count backwards checking for exactly 1 day gaps
            for i in range(len(dates) - 1):
                if (dates[i] - dates[i+1]).days == 1:
                    current_streak += 1
                else:
                    break
                    
    # 2. Sync Latest Weight (Chronologically newest log)
    cursor.execute("SELECT weight FROM health_log WHERE patient_id = %s ORDER BY date DESC LIMIT 1", (patient_id,))
    latest_log = cursor.fetchone()
    
    if latest_log:
        cursor.execute("UPDATE user SET streak = %s, last_log_date = %s, weight = %s WHERE id = %s", 
                       (current_streak, last_log_date, latest_log['weight'], patient_id))
    else:
        cursor.execute("UPDATE user SET streak = %s, last_log_date = %s WHERE id = %s", 
                       (current_streak, last_log_date, patient_id))

@patient_bp.route('/progress_tracking')
def progress_view():
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT weight FROM user WHERE id = %s", (session['user_id'],)); current_weight = cursor.fetchone()['weight']
    cursor.execute("SELECT * FROM health_log WHERE patient_id = %s ORDER BY date ASC", (session['user_id'],)); logs = cursor.fetchall()
    conn.close()
    return render_template('progress_tracking.html', logs=logs, current_weight=current_weight, 
                           dates=[l['date'].strftime('%Y-%m-%d') for l in logs], 
                           weight_data=[l['weight'] for l in logs], 
                           sys_data=[l['systolic'] for l in logs], dia_data=[l['diastolic'] for l in logs],
                           today=datetime.now().strftime('%Y-%m-%d'))

@patient_bp.route('/add_health_log', methods=['POST'])
def add_health_log():
    date_str = request.form.get('date')
    weight = request.form.get('weight')
    today_str = datetime.now().strftime('%Y-%m-%d')

    # Allow past dates, but block FUTURE dates
    log_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    if log_date > datetime.now().date():
        return "<script>alert('Error: You cannot log vitals for future dates!'); window.location.href='/progress_tracking';</script>"

    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("INSERT INTO health_log (patient_id, date, weight, blood_sugar, systolic, diastolic) VALUES (%s,%s,%s,%s,%s,%s)", 
                     (session['user_id'], date_str, weight, request.form.get('blood_sugar') or None, request.form.get('systolic'), request.form.get('diastolic')))
        
        # Automatically fix streak & weight sync
        recalculate_user_stats(session['user_id'], cursor)
        
        conn.commit()
        conn.close()
        return redirect(url_for('patient.progress_view'))
    except Exception as e: return f"Error: {e}"

@patient_bp.route('/delete_log', methods=['POST'])
def delete_log():
    try:
        conn = mysql.connector.connect(**db_config); cursor = conn.cursor(dictionary=True)
        cursor.execute("DELETE FROM health_log WHERE id = %s", (request.form.get('log_id'),))
        
        # Automatically fix streak & weight sync after deletion
        recalculate_user_stats(session['user_id'], cursor)
        
        conn.commit(); conn.close()
        return redirect(url_for('patient.progress_view'))
    except Exception as e: return f"Error: {e}"

@patient_bp.route('/edit_health_log', methods=['POST'])
def edit_health_log():
    try:
        conn = mysql.connector.connect(**db_config); cursor = conn.cursor(dictionary=True)
        # Added weight update to the SQL query
        cursor.execute("UPDATE health_log SET weight=%s, blood_sugar=%s, systolic=%s, diastolic=%s WHERE id=%s", 
                       (request.form.get('weight'), request.form.get('blood_sugar') or None, request.form.get('systolic'), request.form.get('diastolic'), request.form.get('log_id')))
        
        # Automatically fix streak & weight sync after edit
        recalculate_user_stats(session['user_id'], cursor)
        
        conn.commit(); conn.close()
        return redirect(url_for('patient.progress_view'))
    except Exception as e: return f"Error: {e}"