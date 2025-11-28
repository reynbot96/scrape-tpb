#!/usr/bin/env python3
"""Add AI evaluation columns to practitioners table in tpb_records.db"""

import sqlite3

DB_PATH = "tpb_records.db"
TABLE_NAME = "practitioners"

def main():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    columns_to_add = [
        ('AI_Has_Match', 'TEXT'),
        ('AI_Match_Confidence', 'REAL'),
        ('AI_Match_Grade', 'TEXT'),
        ('AI_Best_Match_Record', 'TEXT'),
        ('AI_Reasoning', 'TEXT'),
        ('AI_Name_Similarity', 'REAL'),
        ('AI_Phone_Match', 'TEXT'),
        ('AI_Email_Match', 'TEXT'),
        ('AI_Last_Check', 'TEXT'),
        ('AI_Root_Name', 'TEXT'),  # Store the root name extracted from entity
        ('AI_Is_Entity', 'TEXT')   # Store whether it was detected as entity or person
    ]
    
    cursor.execute(f'PRAGMA table_info({TABLE_NAME})')
    existing = [col[1].lower() for col in cursor.fetchall()]
    
    print(f"📊 Adding AI columns to {DB_PATH} (table: {TABLE_NAME})\n")
    
    added = 0
    for col_name, col_type in columns_to_add:
        if col_name.lower() not in existing:
            try:
                cursor.execute(f'ALTER TABLE {TABLE_NAME} ADD COLUMN {col_name} {col_type}')
                print(f"  ✅ Added: {col_name} ({col_type})")
                added += 1
            except sqlite3.OperationalError as e:
                print(f"  ❌ Error adding {col_name}: {e}")
        else:
            print(f"  ℹ️  Exists: {col_name}")
    
    conn.commit()
    conn.close()
    print(f"\n✅ Done! Added {added} new columns.")

if __name__ == "__main__":
    main()

