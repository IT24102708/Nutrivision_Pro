import os
import random
import shutil
import json

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

import tensorflow as tf
from tensorflow.keras.preprocessing.image import ImageDataGenerator
from tensorflow.keras.applications import MobileNetV2
from tensorflow.keras.layers import Dense, GlobalAveragePooling2D, Dropout
from tensorflow.keras.models import Model
from tensorflow.keras.optimizers import Adam

from sklearn.metrics import (
    confusion_matrix,
    classification_report,
    precision_recall_fscore_support,
    roc_curve,
    auc,
    roc_auc_score
)
from sklearn.decomposition import PCA
from sklearn.manifold import TSNE
from sklearn.preprocessing import label_binarize


# --- CONFIGURATION ---

RAW_DATASET_DIR = r"dataset/raw_ingredients"   
SPLIT_BASE_DIR = r"dataset/split_ingredients"  
IMG_SIZE = (224, 224)
BATCH_SIZE = 32
EPOCHS = 20
SEED = 42

# Split ratios
TRAIN_RATIO = 0.7
VAL_RATIO = 0.15
TEST_RATIO = 0.15

# Output folders
OUTPUT_DIR = "pipeline_outputs"
VIS_DIR = os.path.join(OUTPUT_DIR, "visualizations")
REPORT_DIR = os.path.join(OUTPUT_DIR, "reports")
os.makedirs(VIS_DIR, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)



# REPRODUCIBILITY 

def set_seed(seed=SEED):
    random.seed(seed)
    np.random.seed(seed)
    tf.random.set_seed(seed)



# HELPER FUNCTIONS 

def is_image_file(filename):
    valid_ext = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
    return filename.lower().endswith(valid_ext)


def get_class_file_map(dataset_dir):
    class_file_map = {}
    if not os.path.exists(dataset_dir):
        raise FileNotFoundError(f"Dataset folder not found: {dataset_dir}")

    classes = sorted([
        d for d in os.listdir(dataset_dir)
        if os.path.isdir(os.path.join(dataset_dir, d))
    ])

    for cls in classes:
        cls_path = os.path.join(dataset_dir, cls)
        files = [f for f in os.listdir(cls_path) if is_image_file(f)]
        class_file_map[cls] = sorted(files)

    return class_file_map


def audit_dataset(dataset_dir):
    print("\n DATASET AUDIT")
    class_file_map = get_class_file_map(dataset_dir)
    counts = {cls: len(files) for cls, files in class_file_map.items()}

    total_images = sum(counts.values())
    num_classes = len(counts)
    min_class = min(counts, key=counts.get)
    max_class = max(counts, key=counts.get)

    print(f" Total classes: {num_classes}")
    print(f" Total images: {total_images}")
    print(f" Smallest class: {min_class} ({counts[min_class]} images)")
    print(f" Largest class: {max_class} ({counts[max_class]} images)")

    # Save audit summary
    audit_path = os.path.join(REPORT_DIR, "dataset_audit.json")
    with open(audit_path, "w") as f:
        json.dump({
            "num_classes": num_classes,
            "total_images": total_images,
            "counts_per_class": counts,
            "smallest_class": {min_class: counts[min_class]},
            "largest_class": {max_class: counts[max_class]}
        }, f, indent=4)

    return counts


def plot_class_distribution(counts, save_path):
    plt.figure(figsize=(18, 6))
    sns.barplot(x=list(counts.keys()), y=list(counts.values()))
    plt.xticks(rotation=90)
    plt.title("Class Distribution")
    plt.xlabel("Ingredient Class")
    plt.ylabel("Number of Images")
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def plot_sample_images(dataset_dir, classes, save_path, images_per_class=3, max_classes=6):
    selected_classes = classes[:max_classes]
    plt.figure(figsize=(images_per_class * 3, len(selected_classes) * 3))

    plot_idx = 1
    for r, cls in enumerate(selected_classes):
        cls_dir = os.path.join(dataset_dir, cls)
        images = [f for f in os.listdir(cls_dir) if is_image_file(f)]
        sample_images = images[:images_per_class]

        for c in range(images_per_class):
            plt.subplot(len(selected_classes), images_per_class, plot_idx)
            if c < len(sample_images):
                img_path = os.path.join(cls_dir, sample_images[c])
                img = tf.keras.preprocessing.image.load_img(img_path, target_size=IMG_SIZE)
                plt.imshow(img)
                plt.title(cls)
            plt.axis("off")
            plot_idx += 1

    plt.suptitle("Sample Images per Class", fontsize=16)
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def safe_split_counts(n, train_ratio, val_ratio, test_ratio):
    train_n = max(1, int(round(n * train_ratio)))
    val_n = max(1, int(round(n * val_ratio)))
    test_n = n - train_n - val_n

    if test_n < 1:
        test_n = 1
        if train_n > val_n:
            train_n -= 1
        else:
            val_n -= 1

    if train_n < 1:
        train_n = 1
    if val_n < 1:
        val_n = 1

    while train_n + val_n + test_n > n:
        if train_n >= val_n and train_n > 1:
            train_n -= 1
        elif val_n > 1:
            val_n -= 1
        elif test_n > 1:
            test_n -= 1

    return train_n, val_n, test_n


def create_split_dataset(raw_dir, split_base_dir, train_ratio=TRAIN_RATIO, val_ratio=VAL_RATIO, test_ratio=TEST_RATIO):
    print("\n📊 CREATING TRAIN / VAL / TEST SPLIT")
    set_seed(SEED)

    if abs((train_ratio + val_ratio + test_ratio) - 1.0) > 1e-6:
        raise ValueError("Train/Val/Test ratios must sum to 1.")

    train_dir = os.path.join(split_base_dir, "train")
    val_dir = os.path.join(split_base_dir, "val")
    test_dir = os.path.join(split_base_dir, "test")

    # Rebuild split folders fresh each run
    if os.path.exists(split_base_dir):
        shutil.rmtree(split_base_dir)

    os.makedirs(train_dir, exist_ok=True)
    os.makedirs(val_dir, exist_ok=True)
    os.makedirs(test_dir, exist_ok=True)

    class_file_map = get_class_file_map(raw_dir)
    split_summary = {}

    for cls, files in class_file_map.items():
        random.shuffle(files)
        n = len(files)

        if n < 3:
            print(f"⚠️ Skipping class '{cls}' because it has fewer than 3 images.")
            continue

        train_n, val_n, test_n = safe_split_counts(n, train_ratio, val_ratio, test_ratio)

        train_files = files[:train_n]
        val_files = files[train_n:train_n + val_n]
        test_files = files[train_n + val_n:]

        os.makedirs(os.path.join(train_dir, cls), exist_ok=True)
        os.makedirs(os.path.join(val_dir, cls), exist_ok=True)
        os.makedirs(os.path.join(test_dir, cls), exist_ok=True)

        for f in train_files:
            shutil.copy2(os.path.join(raw_dir, cls, f), os.path.join(train_dir, cls, f))
        for f in val_files:
            shutil.copy2(os.path.join(raw_dir, cls, f), os.path.join(val_dir, cls, f))
        for f in test_files:
            shutil.copy2(os.path.join(raw_dir, cls, f), os.path.join(test_dir, cls, f))

        split_summary[cls] = {
            "train": len(train_files),
            "val": len(val_files),
            "test": len(test_files)
        }

    with open(os.path.join(REPORT_DIR, "split_summary.json"), "w") as f:
        json.dump(split_summary, f, indent=4)

    print(f"✅ Split dataset created at: {split_base_dir}")
    return train_dir, val_dir, test_dir, split_summary


def plot_split_distribution(split_summary, save_path):
    classes = list(split_summary.keys())
    train_counts = [split_summary[c]["train"] for c in classes]
    val_counts = [split_summary[c]["val"] for c in classes]
    test_counts = [split_summary[c]["test"] for c in classes]

    x = np.arange(len(classes))
    width = 0.27

    plt.figure(figsize=(20, 7))
    plt.bar(x - width, train_counts, width, label="Train")
    plt.bar(x, val_counts, width, label="Validation")
    plt.bar(x + width, test_counts, width, label="Test")

    plt.xticks(x, classes, rotation=90)
    plt.xlabel("Ingredient Class")
    plt.ylabel("Number of Images")
    plt.title("Train / Validation / Test Distribution by Class")
    plt.legend()
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def preview_augmentation(train_dir, save_path):
    print("\n🔄 PREVIEWING AUGMENTATION")
    aug_datagen = ImageDataGenerator(
        rescale=1. / 255,
        rotation_range=30,
        width_shift_range=0.2,
        height_shift_range=0.2,
        shear_range=0.2,
        zoom_range=0.2,
        horizontal_flip=True,
        fill_mode='nearest'
    )

    classes = sorted([d for d in os.listdir(train_dir) if os.path.isdir(os.path.join(train_dir, d))])
    first_class = classes[0]
    class_dir = os.path.join(train_dir, first_class)
    img_files = [f for f in os.listdir(class_dir) if is_image_file(f)]
    img_path = os.path.join(class_dir, img_files[0])

    img = tf.keras.preprocessing.image.load_img(img_path, target_size=IMG_SIZE)
    img_array = tf.keras.preprocessing.image.img_to_array(img)
    img_array = np.expand_dims(img_array, axis=0)

    aug_iter = aug_datagen.flow(img_array, batch_size=1)

    plt.figure(figsize=(15, 6))

    plt.subplot(2, 4, 1)
    plt.imshow(tf.keras.preprocessing.image.array_to_img(img_array[0]))
    plt.title("Original")
    plt.axis("off")

    for i in range(7):
        aug_img = next(aug_iter)[0]
        plt.subplot(2, 4, i + 2)
        plt.imshow(aug_img)
        plt.title(f"Aug {i+1}")
        plt.axis("off")

    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def build_generators(train_dir, val_dir, test_dir):
    # Training generator with augmentation
    train_datagen = ImageDataGenerator(
        rescale=1. / 255,
        rotation_range=30,
        width_shift_range=0.2,
        height_shift_range=0.2,
        shear_range=0.2,
        zoom_range=0.2,
        horizontal_flip=True,
        fill_mode='nearest'
    )

    # Validation/Test generators only rescale
    eval_datagen = ImageDataGenerator(rescale=1. / 255)

    print("\n⏳ Loading images...")
    train_generator = train_datagen.flow_from_directory(
        train_dir,
        target_size=IMG_SIZE,
        batch_size=BATCH_SIZE,
        class_mode='categorical',
        shuffle=True,
        seed=SEED
    )

    validation_generator = eval_datagen.flow_from_directory(
        val_dir,
        target_size=IMG_SIZE,
        batch_size=BATCH_SIZE,
        class_mode='categorical',
        shuffle=False
    )

    test_generator = eval_datagen.flow_from_directory(
        test_dir,
        target_size=IMG_SIZE,
        batch_size=BATCH_SIZE,
        class_mode='categorical',
        shuffle=False
    )

    return train_generator, validation_generator, test_generator


def build_model(num_classes):
    print("\n🧠 Building the Brain...")
    base_model = MobileNetV2(
        weights='imagenet',
        include_top=False,
        input_shape=(224, 224, 3)
    )
    base_model.trainable = False  # keep same behavior

    x = base_model.output
    x = GlobalAveragePooling2D()(x)
    x = Dense(1024, activation='relu')(x)
    x = Dropout(0.2)(x)
    predictions = Dense(num_classes, activation='softmax')(x)

    model = Model(inputs=base_model.input, outputs=predictions)

    model.compile(
        optimizer=Adam(learning_rate=0.0001),
        loss='categorical_crossentropy',
        metrics=['accuracy']
    )

    return model, base_model


def plot_training_curves(history, save_path_loss, save_path_acc):
    # Loss
    plt.figure(figsize=(8, 5))
    plt.plot(history.history['loss'], label='Train Loss')
    plt.plot(history.history['val_loss'], label='Validation Loss')
    plt.title("Loss vs Epoch")
    plt.xlabel("Epoch")
    plt.ylabel("Loss")
    plt.legend()
    plt.tight_layout()
    plt.savefig(save_path_loss, dpi=300)
    plt.close()

    # Accuracy
    plt.figure(figsize=(8, 5))
    plt.plot(history.history['accuracy'], label='Train Accuracy')
    plt.plot(history.history['val_accuracy'], label='Validation Accuracy')
    plt.title("Accuracy vs Epoch")
    plt.xlabel("Epoch")
    plt.ylabel("Accuracy")
    plt.legend()
    plt.tight_layout()
    plt.savefig(save_path_acc, dpi=300)
    plt.close()

    print(f"✅ Saved: {save_path_loss}")
    print(f"✅ Saved: {save_path_acc}")


def evaluate_model(model, test_generator, class_names):
    print("\n📈 EVALUATION ON TEST SET")
    test_loss, test_acc = model.evaluate(test_generator, verbose=1)
    print(f"✅ Test Loss: {test_loss:.4f}")
    print(f"✅ Test Accuracy: {test_acc:.4f}")

    y_prob = model.predict(test_generator, verbose=1)
    y_pred = np.argmax(y_prob, axis=1)
    y_true = test_generator.classes

    # Report
    report = classification_report(
        y_true, y_pred, target_names=class_names, digits=4, zero_division=0
    )
    print("\nClassification Report:\n")
    print(report)

    with open(os.path.join(REPORT_DIR, "classification_report.txt"), "w") as f:
        f.write(report)

    precision, recall, f1, _ = precision_recall_fscore_support(
        y_true, y_pred, average='weighted', zero_division=0
    )

    summary = {
        "test_loss": float(test_loss),
        "test_accuracy": float(test_acc),
        "weighted_precision": float(precision),
        "weighted_recall": float(recall),
        "weighted_f1": float(f1)
    }

    with open(os.path.join(REPORT_DIR, "evaluation_summary.json"), "w") as f:
        json.dump(summary, f, indent=4)

    return y_true, y_pred, y_prob, summary


def plot_confusion_matrix(y_true, y_pred, class_names, save_path):
    cm = confusion_matrix(y_true, y_pred)

    plt.figure(figsize=(18, 15))
    sns.heatmap(cm, cmap="Blues")
    plt.title("Confusion Matrix")
    plt.xlabel("Predicted")
    plt.ylabel("True")
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def plot_precision_recall_f1(y_true, y_pred, class_names, save_path, top_n=20):
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=np.arange(len(class_names)), zero_division=0
    )

    # Top N classes only for readability
    idx = np.argsort(support)[::-1][:top_n]
    classes = [class_names[i] for i in idx]

    x = np.arange(len(classes))
    width = 0.25

    plt.figure(figsize=(16, 6))
    plt.bar(x - width, precision[idx], width, label='Precision')
    plt.bar(x, recall[idx], width, label='Recall')
    plt.bar(x + width, f1[idx], width, label='F1-score')

    plt.xticks(x, classes, rotation=60, ha='right')
    plt.ylim(0, 1)
    plt.title(f"Precision / Recall / F1 (Top {top_n} Classes by Support)")
    plt.legend()
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def plot_roc_auc(y_true, y_prob, class_names, save_path, max_classes_to_plot=10):
    num_classes = len(class_names)
    y_true_bin = label_binarize(y_true, classes=np.arange(num_classes))

    try:
        macro_auc = roc_auc_score(y_true_bin, y_prob, average='macro', multi_class='ovr')
        print(f"✅ Macro ROC-AUC (OvR): {macro_auc:.4f}")
    except Exception as e:
        print(f"⚠️ Could not compute macro ROC-AUC: {e}")
        return

    # Plot only first few classes for readability
    plt.figure(figsize=(10, 8))
    for i in range(min(num_classes, max_classes_to_plot)):
        fpr, tpr, _ = roc_curve(y_true_bin[:, i], y_prob[:, i])
        roc_auc = auc(fpr, tpr)
        plt.plot(fpr, tpr, label=f"{class_names[i]} (AUC={roc_auc:.2f})")

    plt.plot([0, 1], [0, 1], linestyle='--')
    plt.title(f"ROC Curves (first {min(num_classes, max_classes_to_plot)} classes)")
    plt.xlabel("False Positive Rate")
    plt.ylabel("True Positive Rate")
    plt.legend(loc="lower right", fontsize=8)
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def plot_misclassified_images(test_generator, y_true, y_pred, class_names, save_path, max_images=12):
    mismatches = np.where(y_true != y_pred)[0]
    if len(mismatches) == 0:
        print("✅ No misclassified images found.")
        return

    filepaths = np.array(test_generator.filepaths)
    selected = mismatches[:max_images]

    cols = 4
    rows = int(np.ceil(len(selected) / cols))

    plt.figure(figsize=(16, 4 * rows))
    for i, idx in enumerate(selected):
        img = tf.keras.preprocessing.image.load_img(filepaths[idx], target_size=IMG_SIZE)
        plt.subplot(rows, cols, i + 1)
        plt.imshow(img)
        plt.title(f"True: {class_names[y_true[idx]]}\nPred: {class_names[y_pred[idx]]}")
        plt.axis("off")

    plt.suptitle("Misclassified Images", fontsize=16)
    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def get_one_test_image(test_generator):
    filepath = test_generator.filepaths[0]
    img = tf.keras.preprocessing.image.load_img(filepath, target_size=IMG_SIZE)
    img_array = tf.keras.preprocessing.image.img_to_array(img) / 255.0
    img_array = np.expand_dims(img_array, axis=0)
    return filepath, img_array


def visualize_feature_maps(base_model, img_array, save_path, layer_names=None, max_maps=8):
    if layer_names is None:
        layer_names = []

        # pick a few Conv-related layers from MobileNetV2
        for layer in base_model.layers:
            if "Conv1" in layer.name or "expanded_conv" in layer.name:
                layer_names.append(layer.name)
            if len(layer_names) >= 3:
                break

    outputs = [base_model.get_layer(name).output for name in layer_names]
    activation_model = tf.keras.models.Model(inputs=base_model.input, outputs=outputs)
    activations = activation_model.predict(img_array, verbose=0)

    for layer_name, activation in zip(layer_names, activations):
        num_features = min(max_maps, activation.shape[-1])

        plt.figure(figsize=(16, 4))
        for i in range(num_features):
            plt.subplot(2, int(np.ceil(num_features / 2)), i + 1)
            plt.imshow(activation[0, :, :, i], cmap='viridis')
            plt.title(f"{layer_name}\nMap {i+1}")
            plt.axis('off')

        plt.tight_layout()
        layer_save_path = save_path.replace(".png", f"_{layer_name}.png")
        plt.savefig(layer_save_path, dpi=300)
        plt.close()
        print(f"✅ Saved: {layer_save_path}")


def make_gradcam_heatmap(img_array, model, last_conv_layer_name, pred_index=None):
    grad_model = tf.keras.models.Model(
        [model.inputs],
        [model.get_layer(last_conv_layer_name).output, model.output]
    )

    with tf.GradientTape() as tape:
        conv_outputs, preds = grad_model(img_array)
        if pred_index is None:
            pred_index = tf.argmax(preds[0])
        class_channel = preds[:, pred_index]

    grads = tape.gradient(class_channel, conv_outputs)
    pooled_grads = tf.reduce_mean(grads, axis=(0, 1, 2))
    conv_outputs = conv_outputs[0]

    heatmap = conv_outputs @ pooled_grads[..., tf.newaxis]
    heatmap = tf.squeeze(heatmap)

    heatmap = tf.maximum(heatmap, 0) / tf.math.reduce_max(heatmap)
    return heatmap.numpy()


def save_gradcam_overlay(img_path, heatmap, save_path, alpha=0.4):
    img = tf.keras.preprocessing.image.load_img(img_path, target_size=IMG_SIZE)
    img = tf.keras.preprocessing.image.img_to_array(img)

    heatmap = np.uint8(255 * heatmap)
    heatmap = np.stack([heatmap] * 3, axis=-1)
    heatmap = tf.image.resize(heatmap, IMG_SIZE).numpy()

    superimposed_img = heatmap * alpha + img
    superimposed_img = np.clip(superimposed_img / np.max(superimposed_img), 0, 1)

    plt.figure(figsize=(10, 4))

    plt.subplot(1, 3, 1)
    plt.imshow(img.astype("uint8"))
    plt.title("Original")
    plt.axis("off")

    plt.subplot(1, 3, 2)
    plt.imshow(heatmap.astype("uint8"))
    plt.title("Grad-CAM Heatmap")
    plt.axis("off")

    plt.subplot(1, 3, 3)
    plt.imshow(superimposed_img)
    plt.title("Overlay")
    plt.axis("off")

    plt.tight_layout()
    plt.savefig(save_path, dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path}")


def visualize_embeddings(model, test_generator, class_names, save_path_prefix, max_samples=500):
    feature_model = tf.keras.models.Model(
        inputs=model.input,
        outputs=model.layers[-3].output  # Dense(1024) features before dropout/output
    )

    y_true = test_generator.classes
    filepaths = test_generator.filepaths

    # Collect test images
    xs = []
    ys = []
    count = 0

    for i in range(len(filepaths)):
        img = tf.keras.preprocessing.image.load_img(filepaths[i], target_size=IMG_SIZE)
        img = tf.keras.preprocessing.image.img_to_array(img) / 255.0
        xs.append(img)
        ys.append(y_true[i])
        count += 1
        if count >= max_samples:
            break

    xs = np.array(xs)
    ys = np.array(ys)

    features = feature_model.predict(xs, verbose=0)

    # PCA
    pca = PCA(n_components=2, random_state=SEED)
    pca_features = pca.fit_transform(features)

    plt.figure(figsize=(10, 8))
    scatter = plt.scatter(pca_features[:, 0], pca_features[:, 1], c=ys, cmap='tab20', s=20)
    plt.title("PCA of Learned Features")
    plt.xlabel("PC1")
    plt.ylabel("PC2")
    plt.tight_layout()
    plt.savefig(save_path_prefix + "_pca.png", dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path_prefix + '_pca.png'}")

    # t-SNE
    tsne = TSNE(n_components=2, random_state=SEED, perplexity=30, init='pca')
    tsne_features = tsne.fit_transform(features)

    plt.figure(figsize=(10, 8))
    plt.scatter(tsne_features[:, 0], tsne_features[:, 1], c=ys, cmap='tab20', s=20)
    plt.title("t-SNE of Learned Features")
    plt.xlabel("Dim 1")
    plt.ylabel("Dim 2")
    plt.tight_layout()
    plt.savefig(save_path_prefix + "_tsne.png", dpi=300)
    plt.close()
    print(f"✅ Saved: {save_path_prefix + '_tsne.png'}")


# =========================
# --- MAIN TRAIN FUNCTION ---
# =========================
def train_scanner():
    set_seed(SEED)

    # 1. GPU Check
    print("🚀 Checking GPU...")
    gpus = tf.config.list_physical_devices('GPU')
    if gpus:
        print(f"✅ GPU Detected: {gpus}")
    else:
        print("⚠️ No GPU detected. Training might be slower.")

    # 2. Check dataset
    if not os.path.exists(RAW_DATASET_DIR):
        print(f"❌ Error: Folder not found at {RAW_DATASET_DIR}")
        return

    # 3. Dataset audit
    counts = audit_dataset(RAW_DATASET_DIR)
    classes = sorted(counts.keys())
    num_classes = len(classes)
    print(f"📂 Found {num_classes} Ingredients: {classes}")

    plot_class_distribution(
        counts,
        os.path.join(VIS_DIR, "01_class_distribution.png")
    )

    plot_sample_images(
        RAW_DATASET_DIR,
        classes,
        os.path.join(VIS_DIR, "02_sample_images.png"),
        images_per_class=3,
        max_classes=min(6, len(classes))
    )

    # 4. Explicit split (NEW full pipeline evidence)
    train_dir, val_dir, test_dir, split_summary = create_split_dataset(
        RAW_DATASET_DIR,
        SPLIT_BASE_DIR,
        TRAIN_RATIO,
        VAL_RATIO,
        TEST_RATIO
    )

    plot_split_distribution(
        split_summary,
        os.path.join(VIS_DIR, "03_split_distribution.png")
    )

    # 5. Augmentation preview
    preview_augmentation(
        train_dir,
        os.path.join(VIS_DIR, "04_augmentation_preview.png")
    )

    # 6. Generators
    train_generator, validation_generator, test_generator = build_generators(
        train_dir, val_dir, test_dir
    )

    # 7. Build model (same architecture/behavior)
    model, base_model = build_model(num_classes)

    # 8. Train
    print(f"\n🔥 Starting Training for {EPOCHS} Epochs...")
    history = model.fit(
        train_generator,
        steps_per_epoch=max(1, train_generator.samples // BATCH_SIZE),
        validation_data=validation_generator,
        validation_steps=max(1, validation_generator.samples // BATCH_SIZE),
        epochs=EPOCHS
    )

    # 9. Save model
    model.save("ingredient_model.h5")
    print("🎉 SUCCESS! Saved as 'ingredient_model.h5'")

    # 10. Save classes (same behavior)
    with open("ingredient_classes.py", "w") as f:
        f.write(f"INGREDIENT_CLASSES = {sorted(classes)}")
    print("✅ Created 'ingredient_classes.py'")

    # 11. Training curves
    plot_training_curves(
        history,
        os.path.join(VIS_DIR, "05_loss_curve.png"),
        os.path.join(VIS_DIR, "06_accuracy_curve.png")
    )

    # 12. Evaluate on held-out TEST set
    y_true, y_pred, y_prob, eval_summary = evaluate_model(
        model, test_generator, classes
    )

    # 13. Confusion matrix
    plot_confusion_matrix(
        y_true,
        y_pred,
        classes,
        os.path.join(VIS_DIR, "07_confusion_matrix.png")
    )

    # 14. Precision / Recall / F1
    plot_precision_recall_f1(
        y_true,
        y_pred,
        classes,
        os.path.join(VIS_DIR, "08_precision_recall_f1.png"),
        top_n=min(20, len(classes))
    )

    # 15. ROC / AUC
    plot_roc_auc(
        y_true,
        y_prob,
        classes,
        os.path.join(VIS_DIR, "09_roc_auc.png"),
        max_classes_to_plot=min(10, len(classes))
    )

    # 16. Misclassified images
    plot_misclassified_images(
        test_generator,
        y_true,
        y_pred,
        classes,
        os.path.join(VIS_DIR, "10_misclassified_images.png"),
        max_images=12
    )

    # 17. Feature maps
    img_path, img_array = get_one_test_image(test_generator)
    visualize_feature_maps(
        base_model,
        img_array,
        os.path.join(VIS_DIR, "11_feature_maps.png"),
        max_maps=8
    )

    # 18. Grad-CAM
    last_conv_layer_name = None
    for layer in reversed(model.layers):
        output_shape = getattr(layer.output, "shape", None)
        if output_shape is not None and len(output_shape) == 4:
            last_conv_layer_name = layer.name
            break

    if last_conv_layer_name:
        heatmap = make_gradcam_heatmap(img_array, model, last_conv_layer_name)
        save_gradcam_overlay(
            img_path,
            heatmap,
            os.path.join(VIS_DIR, "12_gradcam.png")
        )
    else:
        print("⚠️ Could not find a convolution layer for Grad-CAM.")

    # 19. Embedding visualization
    visualize_embeddings(
        model,
        test_generator,
        classes,
        os.path.join(VIS_DIR, "13_embeddings"),
        max_samples=min(500, test_generator.samples)
    )

    print("\n✅ FULL CNN PIPELINE COMPLETED")
    print(f"📁 Visualizations saved in: {VIS_DIR}")
    print(f"📁 Reports saved in: {REPORT_DIR}")


if __name__ == "__main__":
    train_scanner()