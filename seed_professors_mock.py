#!/usr/bin/env python3
"""
One-off seeder: inject mock office locations, hours, and availability for demo.

Updates MongoDB `professors` and MySQL `faculty_members` (Faculty Directory source).
Run from project root: python seed_professors_mock.py
"""
from __future__ import annotations

import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MOCK_OFFICES = [
    "غرفة 205، الدور الثاني، المبنى الرئيسي",
    "غرفة 310، مبنى الأقسام",
    "غرفة 102، الدور الأول",
    "غرفة 415، مبنى الهندسة",
    "غرفة 208، الدور الثاني، مبنى العلوم",
    "غرفة 110، مبنى الإدارة",
]

MOCK_OFFICE_HOURS = [
    "الأحد والثلاثاء: 10:00 ص - 12:00 م",
    "الإثنين والأربعاء: 12:00 م - 02:00 م",
    "الثلاثاء والخميس: 09:00 ص - 11:00 ص",
    "الأحد والأربعاء: 01:00 م - 03:00 م",
    "الإثنين والخميس: 11:00 ص - 01:00 م",
    "الثلاثاء: 10:00 ص - 12:00 م",
]


def _seed_mongo_professors() -> int:
    from app.db.database import db_instance

    professors = list(db_instance.professors.find({}))
    role_filtered = list(db_instance.professors.find({"role": "professor"}))
    if role_filtered:
        professors = role_filtered

    if not professors:
        print("[!] No professor documents found in MongoDB.")
        return 0

    updated = 0
    for i, prof in enumerate(professors):
        db_instance.professors.update_one(
            {"_id": prof["_id"]},
            {
                "$set": {
                    "office": MOCK_OFFICES[i % len(MOCK_OFFICES)],
                    "office_hours": MOCK_OFFICE_HOURS[i % len(MOCK_OFFICE_HOURS)],
                    "is_available": random.choice([True, False]),
                }
            },
        )
        updated += 1
    return updated


def _seed_mysql_faculty() -> int:
    """Faculty Directory UI reads from MySQL faculty_members."""
    try:
        from app.db.mysql_db import FacultyMember, SessionLocal
    except Exception as exc:
        print(f"[!] Skipping MySQL faculty update: {exc}")
        return 0

    session = SessionLocal()
    try:
        members = session.query(FacultyMember).all()
        if not members:
            print("[!] No faculty_members rows found in MySQL.")
            return 0

        for i, member in enumerate(members):
            member.office_room = MOCK_OFFICES[i % len(MOCK_OFFICES)]
            member.office_hours = MOCK_OFFICE_HOURS[i % len(MOCK_OFFICE_HOURS)]

        session.commit()
        return len(members)
    except Exception as exc:
        session.rollback()
        raise exc
    finally:
        session.close()


async def main() -> None:
    print("[+] Seeding mock office data for professors...")
    mongo_count = await asyncio.to_thread(_seed_mongo_professors)
    mysql_count = await asyncio.to_thread(_seed_mysql_faculty)
    print(f"[+] Updated {mongo_count} MongoDB professor document(s).")
    print(f"[+] Updated {mysql_count} MySQL faculty member row(s).")
    print("[+] Done.")


if __name__ == "__main__":
    asyncio.run(main())
