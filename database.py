import json
import sqlite3
from datetime import datetime

def init_database(db_path="tpb_records.db"):
    """Initialize SQLite database and create table if it doesn't exist"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS practitioners (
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
            raw_data TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Add raw_data column if it doesn't exist (for existing databases)
    try:
        cursor.execute("ALTER TABLE practitioners ADD COLUMN raw_data TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        # Column already exists, ignore
        pass
    
    conn.commit()
    print(f"Database initialized: {db_path}")
    return conn

def extract_field_value(record, field_name):
    """Extract value from record attributes by field name"""
    if not isinstance(record, dict) or "Attributes" not in record:
        return None
    
    for attr in record.get("Attributes", []):
        if attr.get("Name") == field_name or attr.get("Name", "").endswith(f".{field_name}"):
            value = attr.get("Value")
            # Handle complex value types
            if isinstance(value, dict):
                # For EntityReference, get the Name
                if "Name" in value:
                    return value["Name"]
                # For OptionSetValue, get the Value
                if "Value" in value:
                    return value["Value"]
            # For FormattedValue (display text)
            formatted = attr.get("FormattedValue")
            if formatted:
                return formatted
            return value
    
    return None

def record_exists(conn, entity_id):
    """Check if a record with this entity_id already exists"""
    if not entity_id:
        return False
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM practitioners WHERE entity_id = ?", (entity_id,))
    return cursor.fetchone() is not None

def extract_record_data(record):
    """Extract all fields from a record - returns tuple of values"""
    entity_id = record.get("Id")
    if not entity_id:
        raise ValueError("Record missing 'Id' field - cannot save without unique identifier")
    
    practitioner_id = extract_field_value(record, "datacom_practitionerid")
    registration_number = extract_field_value(record, "datacom_registrationnumber")
    
    # Trading name - check both possible field names
    trading_name = extract_field_value(record, "datacom_tradingname")
    if not trading_name:
        for attr in record.get("Attributes", []):
            if "datacom_tradingname" in attr.get("Name", ""):
                trading_name = attr.get("FormattedValue") or attr.get("Value")
                break
    
    # Agent - extract name from EntityReference
    agent_name = None
    for attr in record.get("Attributes", []):
        if attr.get("Name") == "datacom_agent" or attr.get("Name", "").endswith(".datacom_agent"):
            value = attr.get("Value")
            if isinstance(value, dict) and "Name" in value:
                agent_name = value["Name"]
            elif attr.get("FormattedValue"):
                agent_name = attr.get("FormattedValue")
            break
    
    practitioner_type = extract_field_value(record, "datacom_practitionertype")
    member_type = extract_field_value(record, "datacom_membertype")
    status = extract_field_value(record, "statecode")
    registration_status = extract_field_value(record, "statuscode")
    public_register_status = extract_field_value(record, "datacom_publicregisterstatus")
    state = extract_field_value(record, "datacom_state")
    city = extract_field_value(record, "datacom_city")
    business_address = extract_field_value(record, "datacom_businessaddress")
    
    suppress_address = extract_field_value(record, "datacom_suppressaddress")
    suppress_address_int = 1 if suppress_address else 0
    
    raw_data = json.dumps(record, indent=2)
    
    return (
        entity_id, practitioner_id, registration_number, trading_name,
        agent_name, practitioner_type, member_type, status,
        registration_status, public_register_status, state, city,
        business_address, suppress_address_int, raw_data
    )

def save_records_batch(conn, records, page_number, batch_size=25):
    """Save multiple records in a single batch transaction - much faster and reduces disk writes"""
    if not records:
        return {"saved": 0, "updated": 0, "errors": 0}
    
    cursor = conn.cursor()
    saved_count = 0
    updated_count = 0
    error_count = 0
    
    # Process in batches
    for batch_start in range(0, len(records), batch_size):
        batch = records[batch_start:batch_start + batch_size]
        batch_data = []
        
        # Extract data for all records in batch
        for record in batch:
            try:
                record_data = extract_record_data(record)
                # Add page_number to the tuple
                batch_data.append(record_data + (page_number,))
            except Exception as e:
                print(f"  ✗ Error extracting record data: {e}")
                error_count += 1
                continue
        
        if not batch_data:
            continue
        
        # Check which records are new vs existing (before insert)
        new_records = []
        for record_data in batch_data:
            entity_id = record_data[0]
            if record_exists(conn, entity_id):
                updated_count += 1
            else:
                new_records.append(entity_id)
                saved_count += 1
        
        # Single transaction for entire batch
        try:
            cursor.executemany("""
                INSERT OR REPLACE INTO practitioners (
                    entity_id, practitioner_id, registration_number, trading_name,
                    agent_name, practitioner_type, member_type, status,
                    registration_status, public_register_status, state, city,
                    business_address, suppress_address, raw_data, page_number
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, batch_data)
            
            # Single commit for entire batch (1 disk write instead of N writes)
            conn.commit()
            
        except Exception as e:
            conn.rollback()
            print(f"  ✗ Error saving batch: {e}")
            error_count += len(batch_data)
            # Adjust counts since batch failed
            saved_count -= len(new_records)
            updated_count -= (len(batch_data) - len(new_records))
    
    return {
        "saved": saved_count,
        "updated": updated_count,
        "errors": error_count,
        "total": len(records)
    }

def save_record(conn, record, page_number):
    """Legacy single record save - kept for compatibility"""
    records = [record]
    result = save_records_batch(conn, records, page_number, batch_size=1)
    entity_id = record.get("Id")
    is_duplicate = record_exists(conn, entity_id) if entity_id else False
    return {"id": None, "is_duplicate": is_duplicate, "entity_id": entity_id}

