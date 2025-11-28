import sqlite3
import re

def clean_agent_name(name):
    """Clean agent name by removing Pty Ltd variations"""
    if not name:
        return name
    
    # Remove concatenated Ptyltd variations (Pty + Ltd/Limited without space)
    name = re.sub(r'\bPty(ltd|limited)\b', '', name, flags=re.IGNORECASE)
    
    # Remove Pty Ltd variations (case insensitive)
    name = re.sub(r'\b(Pty|Pty\.|Pty\.\s*Ltd|Pty\s+Ltd|Pty\.\s*Ltd\.|Pty\s+Limited|Pty\.\s*Limited)\b', '', name, flags=re.IGNORECASE)
    
    # Remove standalone Ltd variations
    name = re.sub(r'\b(Ltd|Ltd\.|Limited|L\.T\.D\.|L\.T\.D)\b', '', name, flags=re.IGNORECASE)
    
    # Handle | character - remove if between spaces, change to space if between letters
    name = re.sub(r'\s*\|\s*', ' ', name)
    name = re.sub(r'([a-zA-Z])\|([a-zA-Z])', r'\1 \2', name)
    
    # Remove - character
    name = re.sub(r'-', ' ', name)
    
    # Remove any trailing/leading whitespace and extra spaces
    name = re.sub(r'\s+', ' ', name).strip()
    
    # Remove any trailing commas, periods, or dashes
    name = re.sub(r'[,\-\.\s]+$', '', name)
    
    return name

def show_samples(db_path="tpb_records.db", limit=5):
    """Show sample agent names before and after cleaning"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT id, agent_name FROM practitioners 
        WHERE agent_name IS NOT NULL AND agent_name != ''
        AND (LOWER(agent_name) LIKE '%pty%' OR LOWER(agent_name) LIKE '%ltd%' OR LOWER(agent_name) LIKE '%limited%')
        LIMIT ?
    """, (limit,))
    
    samples = cursor.fetchall()
    conn.close()
    
    if samples:
        print(f"\n🔍 Sample agent names to be cleaned:")
        print("-" * 80)
        for record_id, name in samples:
            cleaned = clean_agent_name(name)
            print(f"ID {record_id}:")
            print(f"  Original: {name}")
            print(f"  Cleaned:  {cleaned}")
            print()
    else:
        print("📭 No agent names with Pty/Ltd variations found")

def clean_agent_names(db_path="tpb_records.db"):
    """Clean all agent_name values in the database"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Get all records with agent_name
    cursor.execute("SELECT id, agent_name FROM practitioners WHERE agent_name IS NOT NULL AND agent_name != ''")
    records = cursor.fetchall()
    
    if not records:
        print("📭 No agent names found to clean")
        conn.close()
        return
    
    print(f"🧹 Cleaning {len(records)} agent names...")
    
    cleaned_count = 0
    unchanged_count = 0
    
    # Process in batches
    batch_size = 50
    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        
        for record_id, original_name in batch:
            cleaned_name = clean_agent_name(original_name)
            
            if cleaned_name != original_name:
                cursor.execute("UPDATE practitioners SET agent_name = ? WHERE id = ?", (cleaned_name, record_id))
                cleaned_count += 1
            else:
                unchanged_count += 1
        
        conn.commit()
        print(f"  Processed {min(i + batch_size, len(records))}/{len(records)} records...")
    
    print(f"✅ Cleaning completed!")
    print(f"  Records cleaned: {cleaned_count}")
    print(f"  Records unchanged: {unchanged_count}")
    
    conn.close()

if __name__ == "__main__":
    import sys
    
    db_path = sys.argv[1] if len(sys.argv) > 1 else "tpb_records.db"
    
    print("🧹 Agent Name Cleaning Script")
    print("=" * 50)
    
    # Show samples
    show_samples(db_path, limit=5)
    
    # Ask for confirmation
    response = input("Do you want to proceed with cleaning? (y/N): ").strip().lower()
    
    if response != 'y':
        print("❌ Cleaning cancelled")
        sys.exit(0)
    
    clean_agent_names(db_path)

