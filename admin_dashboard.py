from dotenv import load_dotenv
# Load configurations at the very top
load_dotenv()

import streamlit as st
import pymongo
import os
import pandas as pd
import matplotlib.pyplot as plt
from datetime import datetime

# Read MONGO_URL with a fallback for local testing
MONGO_URL = os.environ.get("MONGO_URL") or "mongodb://localhost:27017"

st.set_page_config(
    page_title="College Assistant - Admin Dashboard",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom premium styling
st.markdown("""
    <style>
        .main {
            background-color: #f7f9fc;
        }
        .stMetric {
            background-color: #ffffff;
            border-radius: 10px;
            padding: 15px;
            box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05);
        }
        .css-1r6g72y {
            background-color: #ffffff;
            border-radius: 10px;
            padding: 20px;
            box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05);
        }
        h1, h2, h3 {
            color: #1e293b;
            font-family: 'Inter', sans-serif;
        }
    </style>
""", unsafe_allow_html=True)

# Database Connection
@st.cache_resource
def get_db():
    client = pymongo.MongoClient(MONGO_URL)
    # Explicitly connect to the correct 'college_bot' database name used by database.py
    db = client["college_bot"]
    return db

try:
    db = get_db()
    st.sidebar.success("🟢 Connected to MongoDB")
except Exception as e:
    st.sidebar.error(f"🔴 Connection failed: {e}")
    db = None

st.title("🎓 Telegram College Assistant - Administration Hub")
st.markdown("Monitor student progress, analyze AI early warning risk levels, and manage course materials.")

if db is not None:
    menu = ["📊 Student Insights", "🚨 AI Early Warning", "📚 Course Materials"]
    choice = st.sidebar.selectbox("Dashboard Navigation", menu)

    # VIEW 1: STUDENT INSIGHTS
    if choice == "📊 Student Insights":
        st.header("📊 Student Insights & Analytics")
        st.markdown("Monitor student registration, GPA distributions, and campus attendance metrics.")
        
        # Load collections
        students = list(db.students.find())
        grades = list(db.grades.find())
        attendance = list(db.attendance.find())
        gpa_history = list(db.gpa_history.find())
        
        # Safely extract/map GPA to student data
        df_stud = pd.DataFrame(students) if students else pd.DataFrame()
        if not df_stud.empty:
            if "gpa" not in df_stud.columns:
                if gpa_history:
                    df_gpa = pd.DataFrame(gpa_history)
                    df_latest_gpa = df_gpa.sort_values("semester_order", ascending=False).drop_duplicates(subset=["student_id"])
                    latest_gpa_map = dict(zip(df_latest_gpa["student_id"], df_latest_gpa["gpa"]))
                    df_stud["gpa"] = df_stud["student_id"].map(latest_gpa_map).fillna(0.0)
                else:
                    df_stud["gpa"] = 0.0
            else:
                df_stud["gpa"] = pd.to_numeric(df_stud["gpa"], errors="coerce").fillna(0.0)
        
        df_att = pd.DataFrame(attendance) if attendance else pd.DataFrame()
        
        # Render Streamlit columns and metric cards
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Total Students Registered", len(students) if students else 0)
        with col2:
            avg_gpa = df_stud["gpa"].mean() if not df_stud.empty and "gpa" in df_stud.columns else 0.0
            st.metric("Overall Average GPA", f"{avg_gpa:.2f}" if students else "N/A")
        with col3:
            if not df_att.empty and "status" in df_att.columns:
                present_pct = (df_att["status"] == "Present").mean() * 100
                st.metric("Average Campus Attendance", f"{present_pct:.1f}%")
            else:
                st.metric("Average Campus Attendance", "N/A")

        # Graceful Empty State check
        if not students:
            st.info("No student data found in the database. Run seed_db.py to populate.")

        st.subheader("📈 Overall GPA Distribution")
        fig, ax = plt.subplots(figsize=(10, 4))
        gpa_series = df_stud.get("gpa", pd.Series(dtype=float))
        if gpa_series.empty:
            gpa_series = pd.Series([0.0])
        
        gpa_series.plot(kind="hist", bins=15, color="#4f46e5", edgecolor="white", ax=ax)
        ax.set_title("Student GPA Range Distribution", fontsize=12, fontweight='bold')
        ax.set_xlabel("GPA Value")
        ax.set_ylabel("Number of Students")
        st.pyplot(fig)

        st.subheader("📚 Attendance Rates per Course")
        fig2, ax2 = plt.subplots(figsize=(10, 4))
        if not df_att.empty and "course_code" in df_att.columns and "status" in df_att.columns:
            df_att["is_present"] = df_att["status"] == "Present"
            course_att = df_att.groupby("course_code")["is_present"].mean() * 100
            course_att.plot(kind="bar", color="#06b6d4", ax=ax2)
        else:
            ax2.text(0.5, 0.5, "No attendance data available", 
                     horizontalalignment='center', verticalalignment='center', 
                     transform=ax2.transAxes, fontsize=12)
        ax2.set_title("Attendance Rate (%) per Course Code", fontsize=12, fontweight='bold')
        ax2.set_ylabel("Attendance %")
        ax2.set_xlabel("Course Code")
        plt.xticks(rotation=45)
        st.pyplot(fig2)

    # VIEW 2: AI EARLY WARNING SYSTEM
    elif choice == "🚨 AI Early Warning":
        st.header("🚨 AI Early Warning System")
        st.markdown("Real-time dynamic academic risk tracking computed using GPA, assignment deadlines, and attendance stats.")
        
        risk_history = list(db.risk_history.find().sort("timestamp", -1))
        
        if risk_history:
            df_risk = pd.DataFrame(risk_history)
            
            # Map student details for convenience
            students_dict = {s["student_id"]: s["full_name_en"] for s in db.students.find()}
            df_risk["Student Name"] = df_risk["student_id"].map(students_dict)
            
            # Filter views
            filter_level = st.multiselect("Filter Risk Category", ["High Risk", "At Risk", "Safe"], default=["High Risk", "At Risk"])
            df_filtered = df_risk[df_risk["risk_level"].isin(filter_level)]
            
            st.subheader("Flagged Student Risk Directory")
            display_cols = ["Student Name", "student_id", "risk_level", "grade_average", "attendance_pct", "submitted_assignments", "total_assignments", "timestamp"]
            st.dataframe(
                df_filtered[display_cols].rename(columns={
                    "student_id": "Student ID",
                    "risk_level": "Risk Category",
                    "grade_average": "GPA Grade Avg",
                    "attendance_pct": "Attendance %",
                    "submitted_assignments": "Submitted Assignments",
                    "total_assignments": "Total Assigned",
                    "timestamp": "Evaluated At"
                }),
                use_container_width=True
            )
            
            # Metrics count
            r_col1, r_col2 = st.columns(2)
            with r_col1:
                st.info(f"🚨 High Risk Count: {len(df_risk[df_risk['risk_level'] == 'High Risk'])}")
            with r_col2:
                st.warning(f"⚠️ At Risk Count: {len(df_risk[df_risk['risk_level'] == 'At Risk'])}")
        else:
            st.info("No AI Risk Assessment history generated yet. The background scheduler evaluates students periodically.")

    # VIEW 3: COURSE MATERIALS
    elif choice == "📚 Course Materials":
        st.header("📚 Course Material Manager")
        st.markdown("Review all uploaded academic lecture materials and reference notes indexed for RAG QA.")
        
        materials = list(db.materials.find())
        if materials:
            df_mat = pd.DataFrame(materials)
            df_mat["Uploaded At"] = pd.to_datetime(df_mat["uploaded_at"])
            
            display_mat = df_mat[["course_code", "filename", "file_id", "uploaded_by", "uploaded_at"]].rename(columns={
                "course_code": "Course Code",
                "filename": "Material File Name",
                "file_id": "Telegram File ID",
                "uploaded_by": "Uploaded By (Prof ID)",
                "uploaded_at": "Indexed Timestamp"
            })
            st.dataframe(display_mat, use_container_width=True)
        else:
            st.info("No course materials uploaded or indexed yet.")

else:
    st.error("Database unavailable. Please check the MONGO_URL configuration.")
