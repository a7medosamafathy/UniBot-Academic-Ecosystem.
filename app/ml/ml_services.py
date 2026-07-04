
import random
import os
import joblib
import pandas as pd
from sklearn.tree import DecisionTreeClassifier
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, confusion_matrix, classification_report, mean_absolute_error, r2_score

# Path to our models
RISK_MODEL_PATH = "app/ml/risk_model.joblib"
GPA_MODEL_PATH = "app/ml/gpa_model.joblib"

class AcademicMLSystem:
    def __init__(self):
        self.risk_model = None
        self.gpa_model = None
        self._ensure_models_exist()
        self._load_models()

    def _ensure_models_exist(self):
        """Train and save models if they don't exist"""
        if not os.path.exists(RISK_MODEL_PATH):
            print("Training Risk Model...")
            self.train_risk_model()
            
        if not os.path.exists(GPA_MODEL_PATH):
            print("Training GPA Model...")
            self.train_gpa_model()

    def _load_models(self):
        """Load trained models from disk"""
        if os.path.exists(RISK_MODEL_PATH):
            self.risk_model = joblib.load(RISK_MODEL_PATH)
        if os.path.exists(GPA_MODEL_PATH):
            self.gpa_model = joblib.load(GPA_MODEL_PATH)

    def load_dataset(self, dataset_path: str, required_columns: list[str]) -> pd.DataFrame:
        """Load real training data from CSV/Excel while validating the expected feature contract."""
        if not dataset_path or not os.path.exists(dataset_path):
            raise FileNotFoundError(f"Dataset not found: {dataset_path}")
        if dataset_path.lower().endswith((".xlsx", ".xls")):
            df = pd.read_excel(dataset_path)
        else:
            df = pd.read_csv(dataset_path)
        missing = [col for col in required_columns if col not in df.columns]
        if missing:
            raise ValueError(f"Dataset missing required columns: {missing}")
        return df.dropna(subset=required_columns)

    def train_risk_model(self, dataset_path: str = None):
        """
        Train a Decision Tree Classifier to predict student risk.
        Features: Current GPA, Attendance %, Failed Courses, Payment Delay (0/1)
        Target: 0 (Safe), 1 (At Risk), 2 (High Risk)
        """
        required = ['gpa', 'attendance', 'failed_courses', 'payment_delay', 'risk']
        df = self.load_dataset(dataset_path, required) if dataset_path else self._synthetic_risk_data()
        
        X = df[['gpa', 'attendance', 'failed_courses', 'payment_delay']]
        y = df['risk']
        
        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
        model = DecisionTreeClassifier(max_depth=5, random_state=42)
        model.fit(X_train, y_train)
        
        joblib.dump(model, RISK_MODEL_PATH)
        self.risk_model = model
        y_pred = model.predict(X_test)
        self.risk_evaluation = {
            "accuracy": round(accuracy_score(y_test, y_pred), 4),
            "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
            "classification_report": classification_report(y_test, y_pred, output_dict=True, zero_division=0),
            "feature_importance": dict(zip(X.columns, model.feature_importances_.round(4).tolist())),
            "trained_from": dataset_path or "synthetic_fallback",
        }
        print("Risk Model trained and saved.")

    def _synthetic_risk_data(self) -> pd.DataFrame:
        """Fallback data keeps demos working when no real institutional dataset is available."""
        data = []
        for _ in range(1000):
            gpa = round(random.uniform(0.0, 4.0), 2)
            attendance = random.randint(40, 100)
            failed_courses = random.randint(0, 5)
            payment_delay = random.choice([0, 1])
            risk = 0
            if gpa < 2.0 or failed_courses >= 2 or attendance < 50:
                risk = 2
            elif (2.0 <= gpa < 2.5) or (50 <= attendance < 75) or payment_delay == 1:
                risk = 1
            data.append([gpa, attendance, failed_courses, payment_delay, risk])
        return pd.DataFrame(data, columns=['gpa', 'attendance', 'failed_courses', 'payment_delay', 'risk'])

    def train_gpa_model(self, dataset_path: str = None):
        """
        Train a Linear Regression model to predict next semester GPA.
        Features: Current GPA, Previous Avg, Attendance Rate, Enrolled Courses
        Target: Predicted GPA
        """
        required = ['current_gpa', 'prev_avg', 'attendance', 'enrolled', 'predicted_gpa']
        df = self.load_dataset(dataset_path, required) if dataset_path else self._synthetic_gpa_data()
        
        X = df[['current_gpa', 'prev_avg', 'attendance', 'enrolled']]
        y = df['predicted_gpa']
        
        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
        model = LinearRegression()
        model.fit(X_train, y_train)
        
        joblib.dump(model, GPA_MODEL_PATH)
        self.gpa_model = model
        y_pred = model.predict(X_test)
        self.gpa_evaluation = {
            "mean_absolute_error": round(mean_absolute_error(y_test, y_pred), 4),
            "r2_score": round(r2_score(y_test, y_pred), 4),
            "feature_importance": dict(zip(X.columns, [round(v, 4) for v in model.coef_])),
            "trained_from": dataset_path or "synthetic_fallback",
        }
        print("GPA Model trained and saved.")

    def _synthetic_gpa_data(self) -> pd.DataFrame:
        """Fallback data keeps demos working when no real institutional dataset is available."""
        data = []
        for _ in range(1000):
            current_gpa = round(random.uniform(1.5, 4.0), 2)
            prev_avg = random.randint(60, 100)
            attendance = random.randint(50, 100)
            enrolled = random.randint(3, 7)
            predicted_gpa = (current_gpa * 0.7) + ((prev_avg/25.0) * 0.2) + ((attendance/100.0) * 0.15) - (enrolled * 0.02)
            predicted_gpa += random.uniform(-0.2, 0.2)
            predicted_gpa = max(0.0, min(4.0, predicted_gpa))
            data.append([current_gpa, prev_avg, attendance, enrolled, predicted_gpa])
        return pd.DataFrame(data, columns=['current_gpa', 'prev_avg', 'attendance', 'enrolled', 'predicted_gpa'])

    def get_evaluation_report(self):
        """Expose model metrics for documentation/admin inspection without changing prediction APIs."""
        return {
            "risk_model": getattr(self, "risk_evaluation", None),
            "gpa_model": getattr(self, "gpa_evaluation", None),
            "risk_features": ['gpa', 'attendance', 'failed_courses', 'payment_delay'],
            "gpa_features": ['current_gpa', 'prev_avg', 'attendance', 'enrolled'],
            "limitations": [
                "Synthetic fallback data is only for demos and must be replaced by real anonymized records.",
                "Predictions should support advisor decisions, not replace human academic review.",
            ],
        }

    def predict_risk(self, gpa, attendance, failed_courses, payment_delay):
        """
        Predicts academic risk level.
        Returns: (Label, Recommendation)
        """
        if not self.risk_model:
            self._load_models()
            
        prediction = self.risk_model.predict([[gpa, attendance, failed_courses, payment_delay]])[0]
        
        labels = {0: "Safe", 1: "At Risk", 2: "High Risk"}
        status = labels.get(prediction, "Unknown")
        
        recommendation = ""
        if status == "Safe":
            recommendation = "Keep up the good work! Maintain your GPA."
        elif status == "At Risk":
            recommendation = "Improve attendance and review recent coursework."
        elif status == "High Risk":
            recommendation = "Urgent: Contact academic advisor immediately."
            
        return status, recommendation

    def predict_gpa(self, current_gpa, prev_avg, attendance, enrolled_courses):
        """
        Predicts next semester GPA.
        Returns: Predicted GPA (float)
        """
        if not self.gpa_model:
            self._load_models()
            
        prediction = self.gpa_model.predict([[current_gpa, prev_avg, attendance, enrolled_courses]])[0]
        return round(max(0.0, min(4.0, prediction)), 2)

# Singleton instance
ml_system = AcademicMLSystem()

if __name__ == "__main__":
    # Test run
    print("Testing ML System...")
    r_status, r_rec = ml_system.predict_risk(1.8, 40, 3, 1)
    print(f"Risk Prediction (1.8 GPA, 40% Att, 3 Failed): {r_status} - {r_rec}")
    
    gpa_pred = ml_system.predict_gpa(3.5, 90, 95, 5)
    print(f"GPA Prediction (3.5 GPA, 90 Avg, 95% Att, 5 Courses): {gpa_pred}")
