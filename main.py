import json
import time
from playwright.sync_api import sync_playwright
from database import init_database, save_records_batch, save_record

# Global variables to store captured data
captured_id = None
captured_token = None
captured_body_template = None

def get_json_data(page, page_number=1):
    if not captured_id or not captured_token:
        print("Error: ID or token not captured yet")
        return None
    
    json_url = f"https://myprofile.tpb.gov.au/_services/entity-grid-data.json/{captured_id}"
    
    # Update the body with the new page number
    body = captured_body_template.copy()
    body["page"] = page_number
    
    headers = {
        "__requestverificationtoken": captured_token,
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "en-US,en;q=0.9",
        "content-type": "application/json; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
        "Referer": "https://myprofile.tpb.gov.au/public-register/"
    }
    
    print(f"Requesting JSON from: {json_url} (page {page_number})")
    response = page.request.post(json_url, headers=headers, data=json.dumps(body))
    print(f"Response status: {response.status}")
    
    if response.status != 200:
        print(f"Error: Status {response.status}")
        return None
    
    try:
        json_data = response.json()
        print(f"Fetched JSON data for page {page_number}")
        return json_data
    except Exception as e:
        print(f"JSON parsing error: {e}")
        return None

def analyze_structure(data, path="", max_depth=3, current_depth=0):
    """Recursively analyze JSON structure"""
    if current_depth >= max_depth:
        return
    
    if isinstance(data, dict):
        for key, value in data.items():
            current_path = f"{path}.{key}" if path else key
            value_type = type(value).__name__
            if isinstance(value, (dict, list)):
                print(f"{'  ' * current_depth}{current_path}: {value_type} (size: {len(value)})")
                analyze_structure(value, current_path, max_depth, current_depth + 1)
            else:
                print(f"{'  ' * current_depth}{current_path}: {value_type} = {str(value)[:50]}")
    elif isinstance(data, list):
        if len(data) > 0:
            print(f"{'  ' * current_depth}[{path}]: list with {len(data)} items")
            print(f"{'  ' * current_depth}First item structure:")
            analyze_structure(data[0], f"{path}[0]", max_depth, current_depth + 1)

def get_records(json_data):
    """Extract records from JSON data - tries common locations"""
    if not json_data:
        return None
    
    # Common locations for records
    possible_keys = ['data', 'results', 'records', 'items', 'entities', 'rows', 'value']
    
    for key in possible_keys:
        if key in json_data and isinstance(json_data[key], list):
            return json_data[key]
    
    # If no common key found, check if root is a list
    if isinstance(json_data, list):
        return json_data
    
    # Try to find any list in the structure
    for key, value in json_data.items():
        if isinstance(value, list) and len(value) > 0:
            return value
    
    return None

def iterate_records(json_data, conn=None, page_number=1):
    """Iterate through records one by one and save to database"""
    records = get_records(json_data)
    
    if records is None:
        print("No records found in JSON data")
        print("\nJSON Structure:")
        analyze_structure(json_data)
        return
    
    print(f"\nFound {len(records)} records\n")
    print("=" * 80)
    
    saved_count = 0
    for i, record in enumerate(records, 1):
        print(f"\n--- Record {i} of {len(records)} ---")
        if isinstance(record, dict):
            for key, value in record.items():
                print(f"  {key}: {value}")
        else:
            print(f"  {record}")
        
        # Save to database
        if conn:
            try:
                result = save_record(conn, record, page_number)
                # Display key info
                trading_name = record.get("Attributes", [{}])[0].get("Value", "N/A") if record.get("Attributes") else "N/A"
                reg_number = None
                for attr in record.get("Attributes", []):
                    if "registrationnumber" in attr.get("Name", "").lower():
                        reg_number = attr.get("Value") or attr.get("FormattedValue")
                        break
                
                entity_id = result.get("entity_id", "N/A")
                if result.get("is_duplicate"):
                    print(f"  ↻ Updated existing: {trading_name} (Reg: {reg_number}, ID: {entity_id[:8]}...)")
                else:
                    print(f"  ✓ Saved new: {trading_name} (Reg: {reg_number}, ID: {entity_id[:8]}...)")
                    saved_count += 1
            except Exception as e:
                print(f"  ✗ Error saving to database: {e}")
        
        print("-" * 80)
        time.sleep(1)  # 1 second delay between records
    
    if conn:
        print(f"\n✓ Processed {len(records)} records ({saved_count} new, {len(records) - saved_count} updated/duplicates)")
    
    return records

def go_to_next_page(page):
    next_link_xpath = "//div[@class='view-pagination']//div[@class='jquery-bootstrap-pagination']//ul[@class='pagination']//li//a[@class='entity-pager-next-link' and @data-original-title='Next page']"
    page.wait_for_selector(next_link_xpath, state="visible")
    page.click(next_link_xpath)
    page.wait_for_load_state("networkidle")
    print("Navigated to next page")

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://localhost:9222")
    context = browser.contexts[0] if browser.contexts else browser.new_context()
    page = context.new_page()
    
    # Intercept network requests to capture the JSON request
    def handle_request(request):
        global captured_id, captured_token, captured_body_template
        url = request.url
        if "/entity-grid-data.json/" in url:
            # Extract ID from URL
            captured_id = url.split("/entity-grid-data.json/")[1].split("?")[0]
            print(f"Captured ID: {captured_id}")
            
            # Get token from headers
            headers = request.headers
            if "__requestverificationtoken" in headers:
                captured_token = headers["__requestverificationtoken"]
                print(f"Captured token: {captured_token[:50]}...")
            
            # Get body if it's a POST request
            if request.method == "POST":
                try:
                    post_data = request.post_data
                    if post_data:
                        body = json.loads(post_data)
                        captured_body_template = body
                        print(f"Captured body template")
                except Exception as e:
                    print(f"Error parsing body: {e}")
    
    page.on("request", handle_request)
    
    page.goto("https://myprofile.tpb.gov.au/public-register/")
    
    # Wait for the JSON response to be captured
    try:
        page.wait_for_response(
            lambda response: "/entity-grid-data.json/" in response.url,
            timeout=10000
        )
    except:
        pass
    
    page.wait_for_load_state("networkidle")
    print("page loaded")
    
    # Initialize database
    db_conn = init_database()
    
    # Configuration
    START_SAVING_AT_PAGE = 836  # Only start saving from this page onwards
    BATCH_SIZE = 25  # Number of records per batch (1 page worth)
    
    # Loop through all pages
    page_number = 1
    total_saved = 0
    total_updated = 0
    total_processed = 0
    
    print("\n" + "=" * 80)
    print("STARTING SCRAPE - ALL PAGES")
    print(f"⚠️  Will SKIP saving pages 1-{START_SAVING_AT_PAGE - 1}")
    print(f"✓  Will START saving from page {START_SAVING_AT_PAGE} onwards")
    print("=" * 80)
    
    while True:
        print(f"\n{'=' * 80}")
        print(f"PAGE {page_number}")
        print(f"{'=' * 80}")
        
        # Get page data
        json_data = get_json_data(page, page_number=page_number)
        
        if not json_data:
            print(f"No data returned for page {page_number}. Stopping.")
            break
        
        # Get records from this page
        records = get_records(json_data)
        
        if not records or len(records) == 0:
            print(f"No records found on page {page_number}. Reached end of data.")
            break
        
        # Check if we should save this page
        should_save = page_number >= START_SAVING_AT_PAGE
        
        if should_save:
            print(f"📦 Processing {len(records)} records (BATCH MODE - 1 disk write per page)")
            
            # Save entire page as a batch (single transaction, single commit)
            try:
                result = save_records_batch(db_conn, records, page_number, batch_size=BATCH_SIZE)
                
                saved_count = result["saved"]
                updated_count = result["updated"]
                error_count = result["errors"]
                
                total_saved += saved_count
                total_updated += updated_count
                total_processed += len(records)
                
                print(f"✓ Batch saved: {saved_count} new, {updated_count} updated, {error_count} errors")
                
                # Show sample of records
                if len(records) > 0:
                    sample_record = records[0]
                    trading_name = None
                    reg_number = None
                    for attr in sample_record.get("Attributes", []):
                        if "tradingname" in attr.get("Name", "").lower():
                            trading_name = attr.get("FormattedValue") or attr.get("Value")
                        if "registrationnumber" in attr.get("Name", "").lower():
                            reg_number = attr.get("Value") or attr.get("FormattedValue")
                    print(f"  Sample: {trading_name or 'N/A'} (Reg: {reg_number or 'N/A'})")
                
            except Exception as e:
                print(f"✗ Error saving batch: {e}")
        else:
            print(f"⏭️  Skipping save (page {page_number} < {START_SAVING_AT_PAGE})")
            print(f"   Fetched {len(records)} records (not saving to database)")
        
        # Check if we should continue
        if len(records) < 25:
            print(f"Received {len(records)} records (less than typical page size). Checking next page...")
        
        # Move to next page
        page_number += 1
        time.sleep(1)  # Small delay between pages (reduced since we're batching)
    
    print(f"\n{'=' * 80}")
    print(f"SCRAPING COMPLETE")
    print(f"{'=' * 80}")
    print(f"Total pages processed: {page_number - 1}")
    print(f"Total records processed: {total_processed}")
    print(f"Total new records saved: {total_saved}")
    print(f"Total records updated: {total_updated}")
    print(f"\n💾 Disk writes optimized: ~{total_processed // BATCH_SIZE} writes instead of {total_processed} writes")
    print(f"   ({(1 - (total_processed // BATCH_SIZE) / total_processed) * 100:.1f}% reduction in disk writes)")
    
    db_conn.close()
    input("\nPress Enter to close...")

