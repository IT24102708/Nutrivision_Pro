from flask import Flask, render_template, request, redirect, url_for, session, flash
from config import db_config 
from auth import auth_bp
from admin_routes import admin_bp
from patient_routes import patient_bp
from staff_routes import staff_bp
from ai_routes import ai_bp

import mysql.connector
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'nutrivision_secret_key'

# Register all of our new modular Blueprints!
app.register_blueprint(auth_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(patient_bp)
app.register_blueprint(staff_bp)
app.register_blueprint(ai_bp)

# --- 3. MAIN DASHBOARD ROUTER (/home) ---
@app.route('/home')
def home():
    
    if 'user_id' not in session: return redirect(url_for('auth.login'))
    if session['user_role'] == 'admin': return redirect(url_for('admin.admin_dashboard'))

    # FETCH NOTIFICATIONS 
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
    
        # 1. Global Admin Announcements
        cursor.execute("SELECT * FROM announcements WHERE target_id IS NULL OR target_id = %s ORDER BY created_at DESC LIMIT 3", (session['user_id'],))
        system_msgs = cursor.fetchall()
        
        # 2. NEW: Personal Patient Notifications (like Diet Verifications!)
        cursor.execute("SELECT * FROM system_messages WHERE target_user_id = %s ORDER BY created_at DESC LIMIT 3", (session['user_id'],))
        personal_msgs = cursor.fetchall()
    except: 
        system_msgs = []
        personal_msgs = []

    # A. PATIENT DASHBOARD
    if session['user_role'] == 'patient':
        try:
            if not conn.is_connected(): conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor(dictionary=True)

            cursor.execute("SELECT * FROM manual_diet_plan WHERE patient_id=%s ORDER BY id DESC LIMIT 1", (session['user_id'],))
            manual_plan = cursor.fetchone()
            
            # --- NEW FIX: CHECK AI DIET PLAN STATUS ---
            cursor.execute("SELECT status FROM diet_plan WHERE patient_id=%s ORDER BY id DESC LIMIT 1", (session['user_id'],))
            ai_plan = cursor.fetchone()
            
            # If a plan exists, check if it's verified. (If status is None/Null, it counts as pending)
            ai_plan_status = None
            if ai_plan:
                ai_plan_status = 'Verified' if ai_plan['status'] == 'Verified' else 'Pending'

            # Onboarding Check
            cursor.execute("SELECT height FROM user WHERE id = %s", (session['user_id'],))
            if cursor.fetchone()['height'] is None: 
                conn.close(); return redirect(url_for('patient.onboarding_logic'))

            # Dashboard Data
            user_id = session['user_id']
            cursor.execute("SELECT id, name, email, specialization FROM user WHERE role = 'doctor'")
            doctors_list = cursor.fetchall()
            
            cursor.execute("SELECT * FROM doctor_availability")
            availabilities = cursor.fetchall()
            doc_slots = {}
            for slot in availabilities:
                doc_id = slot['doctor_id']
                if doc_id not in doc_slots: doc_slots[doc_id] = []
                doc_slots[doc_id].append(f"{slot['day']}: {slot['start_time']} - {slot['end_time']}")

            cursor.execute("SELECT age, gender, height, weight, allergies, diet_preference, diet_goal FROM user WHERE id = %s", (user_id,))
            my_health = cursor.fetchone()

            # --- THE START VS CURRENT WEIGHT FIX ---
            current_weight = my_health['weight']

            cursor.execute("SELECT weight FROM health_log WHERE patient_id = %s ORDER BY date ASC LIMIT 1", (session['user_id'],))
            first_log = cursor.fetchone()
            start_weight = first_log['weight'] if first_log else current_weight

            # Goal & Badge Logic
            goal = my_health['diet_goal']
            goal_badge = None
            if goal == "Lose weight" and float(current_weight) < float(start_weight): goal_badge = "Goal Crusher! 📉"
            elif goal == "Gain weight" and float(current_weight) > float(start_weight): goal_badge = "Gains Master! 💪"
            elif goal == "Maintain weight" and abs(float(current_weight) - float(start_weight)) < 1.0: goal_badge = "Maintenance Pro! ⚖️"

            if goal_badge:
                cursor.execute("SELECT * FROM badges WHERE user_id = %s AND badge_name = %s", (user_id, goal_badge))
                if not cursor.fetchone():
                    cursor.execute("INSERT INTO badges (user_id, badge_name) VALUES (%s, %s)", (user_id, goal_badge))

            cursor.execute("SELECT streak FROM user WHERE id = %s", (user_id,))
            current_streak = cursor.fetchone()['streak'] or 0
            cursor.execute("SELECT badge_name FROM badges WHERE user_id = %s", (user_id,))
            my_badges = cursor.fetchall()

            # BMI/BMR 
            bmi, bmr = 0, 0
            if my_health['height']:
                h_m = float(my_health['height']) / 100
                bmi = round(float(current_weight) / (h_m * h_m), 1)
                if my_health['gender'] == 'Male': bmr = round((10 * float(current_weight)) + (6.25 * float(my_health['height'])) - (5 * (my_health['age'] or 25)) + 5)
                else: bmr = round((10 * float(current_weight)) + (6.25 * float(my_health['height'])) - (5 * (my_health['age'] or 25)) - 161)
                session['user_bmr'] = bmr
                session['user_goal'] = my_health['diet_goal']

            conn.close()
            return render_template('patient_dashboard.html', 
                                 doctors=doctors_list, doc_slots=doc_slots, my_health=my_health, 
                                 bmi=bmi, bmr=bmr, streak=current_streak, badges=my_badges,
                                 current_weight=current_weight, start_weight=start_weight,
                                 announcements=system_msgs,
                                 personal_msgs=personal_msgs,
                                 manual_plan=manual_plan,
                                 ai_plan_status=ai_plan_status) # <-- Pushed the new status here!

        except Exception as e: return f"Error: {e}"
        
    # B. DOCTOR DASHBOARD
    elif session['user_role'] == 'doctor':
        try:
            if not conn.is_connected(): conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor(dictionary=True)
            
            cursor.execute("""
                SELECT a.id, a.date, a.time, a.status, a.notes, u.name as patient_name, u.email as patient_email, 
                       u.age, u.gender, u.height, u.weight, u.allergies, u.diet_preference, u.diet_goal
                FROM appointment a JOIN user u ON a.patient_id = u.id
                WHERE a.doctor_id = %s ORDER BY a.date DESC, a.time ASC
            """, (session['user_id'],))
            doc_appts = cursor.fetchall()

            cursor.execute("SELECT * FROM doctor_availability WHERE doctor_id = %s", (session['user_id'],))
            my_slots = cursor.fetchall()
            
            conn.close()
            return render_template('doctor_dashboard.html', appointments=doc_appts, availability=my_slots, announcements=system_msgs)
        except Exception as e: return f"Error: {e}"
    
    # C. NUTRITIONIST DASHBOARD
    elif session['user_role'] == 'nutritionist':
        try:
            if not conn.is_connected(): conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor(dictionary=True)
            
            # 1. Get Patients (Upgraded to pull FULL profile data)
            cursor.execute("SELECT id, name, email, age, gender, height, weight, diet_preference, diet_goal, allergies FROM user WHERE role = 'patient'")
            all_patients = cursor.fetchall()
            
            # Fetch the chronologically latest health log for EACH patient
            for patient in all_patients:
                cursor.execute("""
                    SELECT blood_sugar, systolic, diastolic 
                    FROM health_log 
                    WHERE patient_id = %s 
                    ORDER BY date DESC LIMIT 1
                """, (patient['id'],))
                latest_log = cursor.fetchone()
                
                # Attach the vitals to the patient object, or default to "N/A" if they haven't logged anything yet
                if latest_log:
                    patient['blood_sugar'] = latest_log['blood_sugar']
                    patient['systolic'] = latest_log['systolic']
                    patient['diastolic'] = latest_log['diastolic']
                else:
                    patient['blood_sugar'] = 'N/A'
                    patient['systolic'] = 'N/A'
                    patient['diastolic'] = 'N/A'
            
            # 2. Get Pending Diet Plans 
            cursor.execute("""
                SELECT dp.*, u.name as patient_name 
                FROM diet_plan dp JOIN user u ON dp.patient_id = u.id 
                WHERE dp.status = 'Pending' OR dp.status IS NULL
            """)
            pending_plans = cursor.fetchall()

            # 3. Get Nutritionist's Manually Assigned Plans 
            cursor.execute("""
                SELECT mdp.*, u.name as patient_name 
                FROM manual_diet_plan mdp 
                JOIN user u ON mdp.patient_id = u.id 
                WHERE mdp.nutritionist_id = %s
            """, (session['user_id'],))
            assigned_plans = cursor.fetchall()
           
            conn.close()
            return render_template('nutritionist_dashboard.html', 
                                   patients=all_patients, 
                                   pending_plans=pending_plans,
                                   assigned_plans=assigned_plans,
                                   announcements=system_msgs)
        except Exception as e: return f"Error: {e}"

if __name__ == '__main__':
    app.run(debug=True)