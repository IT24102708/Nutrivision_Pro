# ai_routes.py
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
import mysql.connector
from datetime import datetime
from config import db_config
from flask import jsonify

# MACHINE LEARNING IMPORTS 
import numpy as np
import pandas as pd
import pickle
from tensorflow.keras.models import load_model
from tensorflow.keras.preprocessing.image import img_to_array
from PIL import Image
import os
import random


# Create the Blueprint
ai_bp = Blueprint('ai', __name__)


print("🧠 Loading AI Models in Blueprint...")

# 1. Load Vision Model 
vision_model = None
INGREDIENT_CLASSES = ['apple', 'banana', 'beef', 'carrot', 'chicken', 'onion', 'potato', 'tomato']

try:
    if os.path.exists('ingredient_model.h5'):
        vision_model = load_model('ingredient_model.h5')
        try:
            from ingredient_classes import INGREDIENT_CLASSES
        except:
            pass 
        print("Vision Model Loaded!")
    else:
        print("ingredient_model.h5 not found. Scanner will not work.")
except Exception as e:
    print(f" Vision Model Failed: {e}")

# 2. Load Diet Engine
knn_model = None
scaler = None
recipes_df = None

try:
    if os.path.exists('diet_model.pkl') and os.path.exists('processed_recipes.pkl'):
        with open('diet_model.pkl', 'rb') as f:
            diet_data = pickle.load(f)
            knn_model = diet_data['model']
            scaler = diet_data['scaler']
        
        recipes_df = pd.read_pickle('processed_recipes.pkl')
        print(f" Diet Engine Loaded! ({len(recipes_df)} recipes)")
    else:
        print(" Diet model files not found. Weekly plan will not work.")
except Exception as e:
    print(f" Diet Engine Failed: {e}")


@ai_bp.route('/generate_plan')
def generate_plan():
    if 'user_id' not in session: return redirect(url_for('auth.login'))
    
    bmr = session.get('user_bmr', 2000)
    goal = session.get('user_goal', 'Maintain')
    
    target_calories = bmr
    if goal == 'Lose weight': target_calories -= 300
    elif goal == 'Gain weight': target_calories += 300
    
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM diet_plan WHERE patient_id=%s", (session['user_id'],))
    existing_plan = cursor.fetchone() 

    plan_status = existing_plan['status'] if existing_plan else 'Pending'
    
    days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    plan = {}
    
    if existing_plan:
        b_names = [m.split(': ')[1].strip() for m in existing_plan['breakfast'].split('|') if ':' in m]
        l_names = [m.split(': ')[1].strip() for m in existing_plan['lunch'].split('|') if ':' in m]
        d_names = [m.split(': ')[1].strip() for m in existing_plan['dinner'].split('|') if ':' in m]
        
        def get_meal(name_list, idx):
            if idx < len(name_list):
                match = recipes_df[recipes_df['name'].str.title() == name_list[idx]]
                if not match.empty:
                    return match.iloc[0].to_dict()
            return {'name': name_list[idx] if idx < len(name_list) else 'Healthy Meal', 'calories': round(target_calories/3), 'protein': 20, 'carbs': 30, 'fat': 10}

        for i, day in enumerate(days):
            plan[day] = {
                'breakfast': get_meal(b_names, i),
                'lunch': get_meal(l_names, i),
                'dinner': get_meal(d_names, i)
            }
            
    else:
        meal_cal = target_calories / 3
        target_vector = [[meal_cal, meal_cal*0.075, meal_cal*0.1, meal_cal*0.03]] 
        
        if knn_model and recipes_df is not None:
            scaled_input = scaler.transform(target_vector)
            distances, indices = knn_model.kneighbors(scaled_input, n_neighbors=30)
            top_matches = recipes_df.iloc[indices[0]].to_dict('records')
            suggestions = random.sample(top_matches, 21)
        else:
            suggestions = []
            
        db_breakfast = ""
        db_lunch = ""
        db_dinner = ""
        
        # AI MEAL SORTING LOGIC 
        
        breakfast_keywords = ['oat', 'egg', 'pancake', 'smoothie', 'toast', 'waffle', 'cereal', 'muffin', 'fruit', 'yogurt', 'bread', 'pudding']
        
        # 2. Separate the 21 AI suggestions into Breakfasts vs Main Meals
        b_list = [m for m in suggestions if any(kw in str(m.get('name', '')).lower() for kw in breakfast_keywords)]
        main_list = [m for m in suggestions if m not in b_list]
        
        for i, day in enumerate(days):
            # 3. Assign Breakfast 
            if b_list: b_meal = b_list.pop(0)
            elif main_list: b_meal = main_list.pop(0)
            else: b_meal = {'name': 'Healthy Oatmeal', 'calories': round(target_calories/3)}
            
            # 4. Assign Lunch
            if main_list: l_meal = main_list.pop(0)
            elif b_list: l_meal = b_list.pop(0)
            else: l_meal = {'name': 'Healthy Salad', 'calories': round(target_calories/3)}
            
            # 5. Assign Dinner
            if main_list: d_meal = main_list.pop(0)
            elif b_list: d_meal = b_list.pop(0)
            else: d_meal = {'name': 'Healthy Chicken', 'calories': round(target_calories/3)}
            
            
            plan[day] = {'breakfast': b_meal, 'lunch': l_meal, 'dinner': d_meal}
            
            db_breakfast += f"{day[:3]}: {b_meal['name'].title()} | "
            db_lunch += f"{day[:3]}: {l_meal['name'].title()} | "
            db_dinner += f"{day[:3]}: {d_meal['name'].title()} | "

        cursor.execute("""
            INSERT INTO diet_plan (patient_id, nutritionist_id, breakfast, lunch, dinner, snacks, status) 
            VALUES (%s, %s, %s, %s, %s, %s, 'Pending')
        """, (session['user_id'], None, db_breakfast, db_lunch, db_dinner, "Mixed Fruits & Nuts (Daily)"))
        conn.commit()

    cursor.execute("SELECT * FROM user WHERE id=%s", (session['user_id'],))
    user = cursor.fetchone()
    conn.close()

    return render_template('diet_plan.html', plan=plan, user=user, calories=target_calories, plan_status=plan_status)

@ai_bp.route('/delete_diet_plan', methods=['POST'])
def delete_diet_plan():
    if 'user_id' not in session: 
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM diet_plan WHERE patient_id = %s", (session['user_id'],))
        conn.commit()
        conn.close()
        
        # Return a clean JSON response instead of a script alert
        return jsonify({"status": "success", "message": "Diet Plan Deleted!"})
    except Exception as e: 
        return jsonify({"status": "error", "message": str(e)}), 500


@ai_bp.route('/scanner', methods=['GET', 'POST'])
def scanner():
    if 'user_id' not in session: return redirect(url_for('auth.login'))
    user_id = session['user_id']
    recipes = []
    pending_ingredient = None # Used to trigger the Quantity Modal after a scan

    # --- HELPER: Read current fridge ---
    def get_fridge():
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM fridge_inventory WHERE patient_id = %s", (user_id,))
        items = cursor.fetchall()
        conn.close()
        return items

    # --- NEW HELPER: Read Favorite Recipes ---
    def get_favorites():
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM favorite_recipes WHERE patient_id = %s ORDER BY saved_at DESC", (user_id,))
        favs = cursor.fetchall()
        conn.close()
        return favs

    current_fridge = get_fridge()
    current_names = [f['ingredient'] for f in current_fridge]
    favorite_recipes = get_favorites() # Fetch the favorites!

    if request.method == 'POST':
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()

        # 1. CREATE (AI Vision Scanner)
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '' and vision_model:
                try:
                    img = Image.open(file.stream).convert('RGB')
                    img = img.resize((224, 224))
                    img_array = img_to_array(img)
                    img_array = np.expand_dims(img_array, axis=0) / 255.0
                    predictions = vision_model.predict(img_array)
                    idx = np.argmax(predictions)
                    detected = INGREDIENT_CLASSES[idx]

                    if detected not in current_names:
                        pending_ingredient = detected 
                    else:
                        flash(f"You already have {detected} in your fridge!", "warning")
                except Exception as e:
                    print(f"Error: {e}")
                    flash("Error scanning image.", "error")

        # 2. CREATE (Manual Text Entry AND Image Confirmation)
        elif 'manual_add' in request.form:
            item = request.form.get('manual_add').strip().lower()
            qty = request.form.get('quantity', '1').strip() 
            
            if item and item not in current_names:
                cursor.execute("INSERT INTO fridge_inventory (patient_id, ingredient, quantity) VALUES (%s, %s, %s)", (user_id, item, qty))
                conn.commit()
                flash(f"Added {qty} of {item} to your fridge!", "success")

        # 3. DELETE (Single Item Remove)
        elif 'remove_item' in request.form:
            item_to_remove = request.form.get('remove_item')
            cursor.execute("DELETE FROM fridge_inventory WHERE patient_id = %s AND ingredient = %s", (user_id, item_to_remove))
            conn.commit()
            
        # 4. NEW: DELETE (Remove a Favorite Recipe)
        elif 'remove_favorite' in request.form:
            fav_id = request.form.get('remove_favorite')
            cursor.execute("DELETE FROM favorite_recipes WHERE id = %s AND patient_id = %s", (fav_id, user_id))
            conn.commit()
            flash("Recipe removed from favorites.", "success")

        conn.close()

        # Refresh the lists if we didn't just trigger the pending modal
        if not pending_ingredient:
            current_fridge = get_fridge()
            current_names = [f['ingredient'] for f in current_fridge]
            favorite_recipes = get_favorites() # Refresh favorites!

        # 5. READ (Recipe Matching Logic)
        if 'find_recipes' in request.form:
            if recipes_df is not None and len(current_names) > 0:
                search_pattern = '|'.join(current_names) 
                matches = recipes_df[
                    (recipes_df['ingredients'].astype(str).str.contains(search_pattern, case=False, na=False)) & 
                    (recipes_df['calories'] < 800)
                ]
                if not matches.empty:
                    recipes = matches.sample(n=min(10, len(matches))).to_dict('records')
                else:
                    flash("No recipes found matching these ingredients.", "warning")

        # Pass favorites to template
        return render_template('scanner.html', fridge=current_fridge, recipes=recipes, pending_ingredient=pending_ingredient, favorites=favorite_recipes)

    # Standard GET request
    return render_template('scanner.html', fridge=current_fridge, recipes=recipes, pending_ingredient=None, favorites=favorite_recipes)


@ai_bp.route('/reset_scanner')
def reset_scanner():
    if 'user_id' not in session: return redirect(url_for('auth.login'))
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM fridge_inventory WHERE patient_id = %s", (session['user_id'],))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Database Error: {e}")
    return redirect(url_for('ai.scanner'))

# --- NEW: SAVE FAVORITE RECIPE ROUTE ---
@ai_bp.route('/save_recipe', methods=['POST'])
def save_recipe():
    if 'user_id' not in session: return redirect(url_for('auth.login'))
    
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        
        # Prevent duplicate saves of the same recipe
        cursor.execute("SELECT * FROM favorite_recipes WHERE patient_id = %s AND recipe_name = %s", (session['user_id'], request.form.get('name')))
        if not cursor.fetchone():
            cursor.execute("""
                INSERT INTO favorite_recipes (patient_id, recipe_name, ingredients, steps, calories, protein) 
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                session['user_id'], 
                request.form.get('name'), 
                request.form.get('ingredients'), 
                request.form.get('steps'), 
                request.form.get('calories'), 
                request.form.get('protein')
            ))
            conn.commit()
            flash("Recipe saved to favorites!", "success")
        else:
            flash("You already saved this recipe!", "warning")
        conn.close()
    except Exception as e:
        print(e)
        flash("Error saving recipe.", "error")
        
    return redirect(url_for('ai.scanner'))