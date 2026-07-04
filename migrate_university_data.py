import os
import requests
from bs4 import BeautifulSoup
import dotenv

# Load environment variables
dotenv.load_dotenv()

# We can import the models directly since the script is in the root directory
try:
    from app.db.mysql_db import FacultyMember, init_db, engine, SessionLocal
except ImportError:
    print("[-] Error: Could not import app modules. Please run this script from the root directory.")
    exit(1)

def migrate():
    print("[+] Fetching live data from https://anusystem.vercel.app/faculty ...")
    try:
        response = requests.get("https://anusystem.vercel.app/faculty")
        response.raise_for_status()
    except Exception as e:
        print(f"[-] Failed to fetch data: {e}")
        return

    soup = BeautifulSoup(response.text, 'html.parser')
    rows = soup.find_all('tr')
    
    print(f"[+] Found {len(rows)} table rows, parsing data...")
    
    # Ensure MySQL tables exist
    init_db()
    session = SessionLocal()
    
    inserted_count = 0
    duplicate_count = 0
    
    for row in rows:
        # In this specific Next.js app, names and departments are in <p title="...">
        p_tags = row.find_all('p', title=True)
        if not p_tags:
            continue
            
        name = p_tags[0].get('title', '').strip()
        department = p_tags[1].get('title', '').strip() if len(p_tags) > 1 else "Unknown"
        
        # Email is in a smaller text paragraph
        email_tag = row.find('p', class_=lambda c: c and 'text-xs' in c)
        email = email_tag.text.strip() if email_tag else None
        
        if not name:
            continue
            
        # Check for duplicates by name
        existing = session.query(FacultyMember).filter(FacultyMember.name == name).first()
        if existing:
            duplicate_count += 1
            continue
            
        # Create and insert new member
        # Note: Office Room and Office Hours are not displayed on the target HTML page, 
        # so they will be set to None.
        member = FacultyMember(
            name=name,
            department=department,
            email=email,
            office_room=None, 
            office_hours=None 
        )
        session.add(member)
        inserted_count += 1
        
    try:
        session.commit()
        print(f"[+] Successfully inserted {inserted_count} professors into Aiven MySQL!")
        if duplicate_count > 0:
            print(f"[+] Skipped {duplicate_count} existing duplicates.")
    except Exception as e:
        session.rollback()
        print(f"[-] Database error during insertion: {e}")
    finally:
        session.close()

if __name__ == "__main__":
    migrate()
