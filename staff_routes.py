# staff_routes.py
from flask import Blueprint, request, redirect, url_for, session
import mysql.connector
from config import db_config

# Create the Blueprint
staff_bp = Blueprint('staff', __name__)


# --- 6. DOCTOR / STAFF ACTIONS ---


@staff_bp.route('/add_availability', methods=['POST'])
def add_availability():
    if session.get('user_role') != 'doctor': return redirect(url_for('auth.login'))
    conn=mysql.connector.connect(**db_config); cursor=conn.cursor()
    cursor.execute("INSERT INTO doctor_availability (doctor_id, day, start_time, end_time) VALUES (%s,%s,%s,%s)", (session['user_id'], request.form.get('day'), request.form.get('start_time'), request.form.get('end_time')))
    conn.commit(); conn.close(); return redirect(url_for('home'))

@staff_bp.route('/reschedule_appointment', methods=['POST'])
def reschedule_appointment():
    if session.get('user_role') != 'doctor': return redirect(url_for('auth.login'))
    conn=mysql.connector.connect(**db_config); cursor=conn.cursor()
    cursor.execute("UPDATE appointment SET date=%s, time=%s, status='Rescheduled' WHERE id=%s", (request.form.get('new_date'), request.form.get('new_time'), request.form.get('appointment_id')))
    conn.commit(); conn.close(); return redirect(url_for('home'))

@staff_bp.route('/submit_consultation', methods=['POST'])
def submit_consultation():
    if session.get('user_role') != 'doctor': return redirect(url_for('auth.login'))
    conn=mysql.connector.connect(**db_config); cursor=conn.cursor()
    cursor.execute("UPDATE appointment SET diagnosis=%s, medicine=%s, dosage=%s, duration=%s, status='Completed' WHERE id=%s", (request.form.get('diagnosis'), request.form.get('medicine'), request.form.get('dosage'), request.form.get('duration'), request.form.get('appointment_id')))
    conn.commit(); conn.close(); return redirect(url_for('home'))


# --- NUTRITIONIST ACTIONS ---


@staff_bp.route('/assign_diet_plan', methods=['POST'])
def assign_diet_plan():
    if session.get('user_role') != 'nutritionist': return redirect(url_for('auth.login'))
    conn = mysql.connector.connect(**db_config); cursor = conn.cursor()
    cursor.execute("INSERT INTO diet_plan (patient_id, nutritionist_id, breakfast, lunch, dinner, snacks) VALUES (%s, %s, %s, %s, %s, %s)", (request.form.get('patient_id'), session['user_id'], request.form.get('breakfast'), request.form.get('lunch'), request.form.get('dinner'), request.form.get('snacks')))
    conn.commit(); conn.close(); return "<script>alert('Sent!'); window.location.href='/home';</script>"

@staff_bp.route('/verify_diet_plan', methods=['POST'])
def verify_diet_plan():
    if session.get('user_role') != 'nutritionist': return redirect(url_for('auth.login'))
    
    plan_id = request.form.get('plan_id')
    
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    
    # 1. Update the plan to Verified
    cursor.execute("""
        UPDATE diet_plan 
        SET breakfast=%s, lunch=%s, dinner=%s, snacks=%s, nutritionist_id=%s, status='Verified'
        WHERE id=%s
    """, (request.form.get('breakfast'), request.form.get('lunch'), request.form.get('dinner'), 
          request.form.get('snacks'), session['user_id'], plan_id))
    
    # 2. Get the patient's ID and Nutritionist's name to send a targeted notification
    cursor.execute("SELECT patient_id FROM diet_plan WHERE id = %s", (plan_id,))
    patient = cursor.fetchone()
    
    if patient:
        msg = f"Your AI Diet Plan has been reviewed and officially verified by {session.get('user_name', 'your Nutritionist')}!"
        # Insert a notification specifically for this patient
        cursor.execute("INSERT INTO system_messages (message, target_user_id) VALUES (%s, %s)", (msg, patient['patient_id']))
    
    conn.commit()
    conn.close()
    
    # Add a success flash for the nutritionist
    from flask import flash
    flash("Diet Plan successfully verified!", "success")
    return redirect(url_for('home'))

@staff_bp.route('/assign_manual_plan', methods=['POST'])
def assign_manual_plan():
    if session.get('user_role') != 'nutritionist': return redirect(url_for('auth.login'))
    try:
        patient_id = request.form.get('patient_id')
        breakfast = request.form.get('breakfast')
        lunch = request.form.get('lunch')
        dinner = request.form.get('dinner')
        instructions = request.form.get('instructions')
        
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO manual_diet_plan (patient_id, nutritionist_id, breakfast, lunch, dinner, instructions)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (patient_id, session['user_id'], breakfast, lunch, dinner, instructions))
        
        conn.commit()
        conn.close()
        return "<script>alert('Manual Plan Assigned Successfully!'); window.location.href='/home';</script>"
    except Exception as e: return f"Error: {e}"

@staff_bp.route('/update_manual_plan', methods=['POST'])
def update_manual_plan():
    if session.get('user_role') != 'nutritionist': return redirect(url_for('auth.login'))
    try:
        plan_id = request.form.get('plan_id')
        breakfast = request.form.get('breakfast')
        lunch = request.form.get('lunch')
        dinner = request.form.get('dinner')
        instructions = request.form.get('instructions')
        
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE manual_diet_plan 
            SET breakfast=%s, lunch=%s, dinner=%s, instructions=%s 
            WHERE id=%s AND nutritionist_id=%s
        """, (breakfast, lunch, dinner, instructions, plan_id, session['user_id']))
        
        conn.commit()
        conn.close()
        return "<script>alert('Manual Plan Updated!'); window.location.href='/home';</script>"
    except Exception as e: return f"Error: {e}"

@staff_bp.route('/delete_manual_plan', methods=['POST'])
def delete_manual_plan():
    if session.get('user_role') != 'nutritionist': return redirect(url_for('auth.login'))
    try:
        plan_id = request.form.get('plan_id')
        
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM manual_diet_plan WHERE id = %s AND nutritionist_id = %s", (plan_id, session['user_id']))
        
        conn.commit()
        conn.close()
        return "<script>alert('Manual Plan Deleted!'); window.location.href='/home';</script>"
    except Exception as e: return f"Error: {e}"