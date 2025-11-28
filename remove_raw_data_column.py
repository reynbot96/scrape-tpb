import sqlite3
import sys
import os

def remove_raw_data_column(db_path="tpb_records.db"):
    """Remove raw_data column from practitioners table"""
    
    if not os.path.exists(db_path):
        print(f"❌ Database file not found: {db_path}")
        return False
    
    print(f"🔧 Removing raw_data column from {db_path}")
    print("=" * 50)
    
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Optimize SQLite settings to minimize writes
        cursor.execute("PRAGMA journal_mode = WAL")  # Write-Ahead Logging (faster, less writes)
        cursor.execute("PRAGMA synchronous = NORMAL")  # Balance between safety and speed
        cursor.execute("PRAGMA cache_size = -64000")  # 64MB cache to reduce disk I/O
        
        # Check if raw_data column exists
        cursor.execute("PRAGMA table_info(practitioners)")
        columns = [col[1] for col in cursor.fetchall()]
        
        if 'raw_data' not in columns:
            print("✅ raw_data column does not exist. Nothing to do.")
            conn.close()
            return True
        
        print(f"📊 Found {len(columns)} columns in practitioners table")
        print(f"   Columns: {', '.join(columns)}")
        
        # Count records and estimate size
        cursor.execute("SELECT COUNT(*) FROM practitioners")
        record_count = cursor.fetchone()[0]
        
        # Estimate database size
        cursor.execute("PRAGMA page_count")
        page_count = cursor.fetchone()[0]
        cursor.execute("PRAGMA page_size")
        page_size = cursor.fetchone()[0]
        db_size = page_count * page_size
        db_size_mb = db_size / (1024 * 1024)
        
        print(f"📝 Found {record_count:,} records to migrate")
        print(f"💾 Current database size: {db_size_mb:.2f} MB")
        
        # Estimate writes (rough: new table + data copy = ~2x current size)
        estimated_writes_mb = db_size_mb * 2
        print(f"⚠️  Estimated disk writes: ~{estimated_writes_mb:.2f} MB (one-time operation)")
        
        if record_count == 0:
            print("⚠️  No records found. Just recreating table structure...")
        
        # Create new table without raw_data
        print("\n🔨 Creating new table structure...")
        cursor.execute("""
            CREATE TABLE practitioners_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id TEXT UNIQUE,
                practitioner_id TEXT,
                registration_number TEXT,
                trading_name TEXT,
                agent_name TEXT,
                practitioner_type TEXT,
                member_type TEXT,
                status TEXT,
                registration_status TEXT,
                public_register_status TEXT,
                state TEXT,
                city TEXT,
                business_address TEXT,
                suppress_address INTEGER,
                page_number INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Copy data (excluding raw_data) - single bulk operation
        if record_count > 0:
            print("📦 Copying data to new table (bulk operation)...")
            cursor.execute("""
                INSERT INTO practitioners_new (
                    id, entity_id, practitioner_id, registration_number, trading_name,
                    agent_name, practitioner_type, member_type, status,
                    registration_status, public_register_status, state, city,
                    business_address, suppress_address, page_number, created_at
                )
                SELECT 
                    id, entity_id, practitioner_id, registration_number, trading_name,
                    agent_name, practitioner_type, member_type, status,
                    registration_status, public_register_status, state, city,
                    business_address, suppress_address, page_number, created_at
                FROM practitioners
            """)
            print(f"✅ Copied {record_count:,} records")
        
        # Drop old table
        print("🗑️  Dropping old table...")
        cursor.execute("DROP TABLE practitioners")
        
        # Rename new table
        print("🔄 Renaming new table...")
        cursor.execute("ALTER TABLE practitioners_new RENAME TO practitioners")
        
        # Commit changes (single transaction - all or nothing)
        print("💾 Committing changes (single transaction)...")
        conn.commit()
        
        # Check final size
        cursor.execute("PRAGMA page_count")
        new_page_count = cursor.fetchone()[0]
        cursor.execute("PRAGMA page_size")
        new_page_size = cursor.fetchone()[0]
        new_db_size = new_page_count * new_page_size
        new_db_size_mb = new_db_size / (1024 * 1024)
        space_saved = db_size_mb - new_db_size_mb
        
        # Verify
        cursor.execute("PRAGMA table_info(practitioners)")
        new_columns = [col[1] for col in cursor.fetchall()]
        print(f"\n✅ Migration completed!")
        print(f"📊 New table has {len(new_columns)} columns")
        print(f"   Columns: {', '.join(new_columns)}")
        print(f"💾 New database size: {new_db_size_mb:.2f} MB")
        if space_saved > 0:
            print(f"💚 Space saved: {space_saved:.2f} MB")
        
        if 'raw_data' in new_columns:
            print("❌ ERROR: raw_data column still exists!")
            conn.rollback()
            conn.close()
            return False
        
        conn.close()
        print(f"\n✅ Successfully removed raw_data column from {db_path}")
        return True
        
    except sqlite3.Error as e:
        print(f"❌ Database error: {e}")
        if conn:
            conn.rollback()
            conn.close()
        return False
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        if conn:
            conn.rollback()
            conn.close()
        return False

def main():
    import sys
    
    # Get database path from command line or use default
    db_path = sys.argv[1] if len(sys.argv) > 1 else "tpb_records.db"
    
    print("🧹 Remove raw_data Column Migration Script")
    print("=" * 50)
    
    # Check database first to show impact
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM practitioners")
            record_count = cursor.fetchone()[0]
            cursor.execute("PRAGMA page_count")
            page_count = cursor.fetchone()[0]
            cursor.execute("PRAGMA page_size")
            page_size = cursor.fetchone()[0]
            db_size = page_count * page_size
            db_size_mb = db_size / (1024 * 1024)
            conn.close()
            
            print(f"\n📊 Database Info:")
            print(f"   Records: {record_count:,}")
            print(f"   Size: {db_size_mb:.2f} MB")
            print(f"   Estimated writes: ~{db_size_mb * 2:.2f} MB (one-time)")
            print(f"\n💡 Note: Modern SSDs handle this fine. This is a one-time operation.")
        except:
            pass
    
    # Ask for confirmation
    print(f"\n⚠️  This will modify the database: {db_path}")
    print("   - Create a new table without raw_data column")
    print("   - Copy all existing data (single bulk operation)")
    print("   - Drop the old table")
    print("   - Rename the new table")
    print("   - Uses optimized SQLite settings to minimize writes")
    
    response = input("\nDo you want to proceed? (y/N): ").strip().lower()
    
    if response != 'y':
        print("❌ Migration cancelled")
        return
    
    success = remove_raw_data_column(db_path)
    
    if success:
        print("\n✅ Migration completed successfully!")
    else:
        print("\n❌ Migration failed!")
        sys.exit(1)

if __name__ == "__main__":
    main()

