import tensorflow as tf
from tensorflow.keras.preprocessing.image import ImageDataGenerator
from tensorflow.keras.applications import MobileNetV2
from tensorflow.keras.layers import Dense, GlobalAveragePooling2D, Dropout
from tensorflow.keras.models import Model
from tensorflow.keras.optimizers import Adam
import os

# --- CONFIGURATION ---
# Path to your new custom dataset
train_dir = r"dataset/raw_ingredients"

# Image Settings
IMG_SIZE = (224, 224)
BATCH_SIZE = 32
EPOCHS = 10  # We train for 10 rounds to make it smart


def train_scanner():
    # 1. Check if GPU is available (optional but good)
    print(f"🚀 Checking GPU...")
    gpus = tf.config.list_physical_devices('GPU')
    if gpus:
        print(f"✅ GPU Detected: {gpus}")
    else:
        print("⚠️ No GPU detected. Training might be slower.")

    # 2. Count Classes (How many ingredients do we have?)
    if not os.path.exists(train_dir):
        print(f"❌ Error: Folder not found at {train_dir}")
        return

    classes = os.listdir(train_dir)
    num_classes = len(classes)
    print(f"📂 Found {num_classes} Ingredients: {classes}")

    # 3. Setup Data Generators (The "Feeder")
    # We use validation_split=0.2 to use 20% of images for testing automatically
    train_datagen = ImageDataGenerator(
        rescale=1. / 255,
        rotation_range=30,
        width_shift_range=0.2,
        height_shift_range=0.2,
        shear_range=0.2,
        zoom_range=0.2,
        horizontal_flip=True,
        fill_mode='nearest',
        validation_split=0.2  # Automatically split data!
    )

    print("⏳ Loading images...")
    train_generator = train_datagen.flow_from_directory(
        train_dir,
        target_size=IMG_SIZE,
        batch_size=BATCH_SIZE,
        class_mode='categorical',
        subset='training'  # Use 80% for training
    )

    validation_generator = train_datagen.flow_from_directory(
        train_dir,
        target_size=IMG_SIZE,
        batch_size=BATCH_SIZE,
        class_mode='categorical',
        subset='validation'  # Use 20% for testing
    )

    # 4. Build the Model (MobileNetV2)
    print("🧠 Building the Brain...")
    base_model = MobileNetV2(weights='imagenet', include_top=False, input_shape=(224, 224, 3))
    base_model.trainable = False  # Freeze base layers

    x = base_model.output
    x = GlobalAveragePooling2D()(x)
    x = Dense(1024, activation='relu')(x)
    x = Dropout(0.2)(x)
    predictions = Dense(num_classes, activation='softmax')(x)

    model = Model(inputs=base_model.input, outputs=predictions)

    model.compile(optimizer=Adam(learning_rate=0.0001),
                  loss='categorical_crossentropy',
                  metrics=['accuracy'])

    # 5. Train!
    print(f"🔥 Starting Training for {EPOCHS} Epochs...")
    history = model.fit(
        train_generator,
        steps_per_epoch=train_generator.samples // BATCH_SIZE,
        validation_data=validation_generator,
        validation_steps=validation_generator.samples // BATCH_SIZE,
        epochs=EPOCHS
    )

    # 6. Save the Model
    model.save("ingredient_model.h5")
    print("🎉 SUCCESS! Saved as 'ingredient_model.h5'")

    # 7. Create the Class List File automatically
    with open("ingredient_classes.py", "w") as f:
        f.write(f"INGREDIENT_CLASSES = {sorted(classes)}")
    print("✅ Created 'ingredient_classes.py'")


if __name__ == "__main__":
    train_scanner()