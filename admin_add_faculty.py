import sys
import os

# Add the root directory to sys.path to be able to import app modules
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.db.mysql_db import SessionLocal, FacultyMember, init_db

def main():
    print("=== Admin Control: Add Faculty Member (MySQL) ===")
    
    # Ensure the table exists
    init_db()
    
    name = input("Enter Faculty Member Name (e.g., د. احمد حسن): ").strip()
    department = input("Enter Department: ").strip()
    email = input("Enter Email (optional, press Enter to skip): ").strip()
    office_room = input("Enter Office Room (optional): ").strip()
    office_hours = input("Enter Office Hours (optional): ").strip()
    
    if not name or not department:
        print("Error: Name and Department are required fields.")
        return

    session = SessionLocal()
    try:
        new_faculty = FacultyMember(
            name=name,
            department=department,
            email=email if email else None,
            office_room=office_room if office_room else None,
            office_hours=office_hours if office_hours else None
        )
        session.add(new_faculty)
        session.commit()
        print(f"\n✅ Successfully added {name} to the Faculty Directory!")
    except Exception as e:
        session.rollback()
        print(f"\n❌ Failed to add faculty member: {e}")
    finally:
        session.close()

if __name__ == "__main__":
    main()
