import os
import csv
from pymongo import MongoClient

def get_db():
    client = MongoClient("mongodb://localhost:27017")
    return client["college_bot"]

# Mock data to write if CSVs do not exist
MOCK_CSVS = {
    "مستوى اول.csv": (
        "course_name,course_code,credit_hours,prerequisites,major/category\n"
        "مقدمة في علوم الحاسب,CS101,3,None,Computer Science\n"
        "تفاضل وتكامل 2,MATH202,4,MATH101,Mathematics\n"
        "فيزياء عامة,PHYS101,4,None,Physics\n"
        "الكتابة باللغة الانجليزية,ENG101,2,None,English\n"
    ),
    "تخصص علوم.csv": (
        "course_name,course_code,credit_hours,prerequisites,major/category\n"
        "الذكاء الاصطناعي,AI401,3,CS101,Artificial Intelligence\n"
    ),
    "اساسية.csv": (
        "course_name,course_code,credit_hours,prerequisites,major/category\n"
        "هندسة البرمجيات,SWE301,3,CS101,Software Engineering\n"
    )
}

def create_mock_csvs_if_missing():
    for filename, content in MOCK_CSVS.items():
        if not os.path.exists(filename):
            safe_name = filename.encode('ascii', errors='replace').decode('ascii')
            print(f"Creating mock CSV file: {safe_name}")
            with open(filename, "w", encoding="utf-8") as f:
                f.write(content)

def read_csv_safely(file_path):
    encodings = ['utf-8', 'cp1256', 'utf-8-sig', 'latin-1']
    for enc in encodings:
        try:
            with open(file_path, mode='r', encoding=enc) as f:
                content = f.read()
            # If successful, parse it
            reader = csv.DictReader(content.splitlines())
            return list(reader)
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"Could not decode {file_path} with any of the expected encodings.")

def seed_curriculum():
    create_mock_csvs_if_missing()
    
    db = get_db()
    catalog_col = db["courses_catalog"]
    
    print("Clearing existing courses_catalog collection...")
    catalog_col.delete_many({})
    
    csv_files = ["مستوى اول.csv", "تخصص علوم.csv", "اساسية.csv"]
    catalog_docs = []
    
    for csv_file in csv_files:
        if os.path.exists(csv_file):
            safe_file = csv_file.encode('ascii', errors='replace').decode('ascii')
            print(f"Reading curriculum file: {safe_file}")
            try:
                rows = read_csv_safely(csv_file)
                for row in rows:
                    if not row.get("course_code") or not row.get("course_name"):
                        continue
                    doc = {
                        "course_name": row["course_name"].strip(),
                        "course_code": row["course_code"].strip(),
                        "credit_hours": int(row["credit_hours"].strip()) if row.get("credit_hours") else 3,
                        "prerequisites": row.get("prerequisites", "None").strip(),
                        "major/category": row.get("major/category", "General").strip(),
                        "source_file": csv_file
                    }
                    catalog_docs.append(doc)
            except Exception as e:
                print(f"Error reading {safe_file}: {e}")
                
    if catalog_docs:
        print(f"Inserting {len(catalog_docs)} curriculum catalog entries into MongoDB...")
        catalog_col.insert_many(catalog_docs)
    else:
        print("No curriculum catalog entries found to insert.")
        
    print("--- Curriculum Seeding Complete ---")

if __name__ == "__main__":
    seed_curriculum()
