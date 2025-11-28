#!/usr/bin/env python3
"""Process TPB data: Detect entity/person, extract root name, query Salesforce, evaluate with AI"""

import sqlite3
import requests
import re
import os
import json
import time
import logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

DB_PATH = "tpb_records.db"
TABLE_NAME = "practitioners"
SALESFORCE_API_URL = "https://api-middle-man.duo.tax/api/Salesforce/query"
SALESFORCE_API_KEY = os.getenv('SALESFORCE_API_KEY', "8f2a1d7e-b9c4-3p6r-5t2q-7m8n-9k1j-2h3g-4f5d")
OPENAI_API_KEY = os.getenv('OPENAI_KEY')

# Setup logging
LOG_DIR = "logs"
if not os.path.exists(LOG_DIR):
    os.makedirs(LOG_DIR)

LOG_FILE = os.path.join(LOG_DIR, f"tpb_ai_processing_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

def detect_name_type(agent_name):
    """Detect if agent_name is a real person name or entity name using OpenAI"""
    if not OPENAI_API_KEY:
        logger.warning("No OpenAI API key - assuming person name")
        return "person", agent_name, "No OpenAI API key available"
    
    if not agent_name or not agent_name.strip():
        return "person", agent_name, "Empty name"
    
    prompt = f"""Analyze this name and determine if it's a REAL PERSON NAME or an ENTITY/BUSINESS NAME.

Name: "{agent_name}"

Rules:
- REAL PERSON NAMES: First name + Last name (e.g., "John Smith", "Mary Johnson", "David Lee")
- ENTITY/BUSINESS NAMES: Company names, business names, legal entities (e.g., "ABC Pty Ltd", "Smith & Associates", "XYZ Corporation", "Johnson Family Trust")

Return ONLY valid JSON in this exact format:
{{
  "is_entity": true or false,
  "name_type": "person" or "entity",
  "reasoning": "Brief explanation"
}}

If it's clearly a person name (first + last name pattern), set is_entity to false.
If it contains business indicators (Pty Ltd, Inc, Corp, Trust, & Associates, etc.) or is clearly a business/entity name, set is_entity to true.
"""
    
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    
    data = {
        "model": "gpt-4o",
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "max_tokens": 200,
        "temperature": 0.2
    }
    
    try:
        logger.info(f"Detecting name type for: {agent_name}")
        response = requests.post(url, headers=headers, json=data, timeout=30)
        
        if response.status_code == 200:
            result = response.json()
            ai_response = result['choices'][0]['message']['content'].strip()
            
            # Remove markdown code blocks if present
            ai_response = re.sub(r'```json\s*', '', ai_response)
            ai_response = re.sub(r'```\s*', '', ai_response).strip()
            
            detection = json.loads(ai_response)
            is_entity = detection.get('is_entity', False)
            name_type = "entity" if is_entity else "person"
            reasoning = detection.get('reasoning', '')
            
            logger.info(f"Detection result: {name_type} - {reasoning}")
            return name_type, agent_name, reasoning
        else:
            logger.error(f"OpenAI API error: {response.status_code} - {response.text}")
            return "person", agent_name, f"API error: {response.status_code}"
            
    except Exception as e:
        logger.error(f"Name type detection failed: {e}", exc_info=True)
        return "person", agent_name, f"Detection failed: {e}"

def extract_root_name(entity_name):
    """Extract the root/person name from an entity name using OpenAI"""
    if not OPENAI_API_KEY:
        logger.warning("No OpenAI API key - using entity name as-is")
        return entity_name, "No OpenAI API key available"
    
    if not entity_name or not entity_name.strip():
        return entity_name, "Empty name"
    
    prompt = f"""Extract the ROOT NAME (person name OR core business identifier) from this entity/business name.

Entity Name: "{entity_name}"

PRIORITY RULES (in order):

1. PERSON/FAMILY NAMES (if present):
   - Extract person's name (first name + last name) from the entity
   - Examples: "John Smith Pty Ltd" → "John Smith", "Smith & Associates" → "Smith", "Johnson Family Trust" → "Johnson"

2. CORE BUSINESS IDENTIFIER (if no person name):
   - Extract the meaningful business identifier/acronym before generic business terms
   - Remove generic business suffixes: "TAX & ACCOUNTING SERVICES", "ADVISORY", "DOC'S", "DOCS", "CORPORATION", "CORP", "INC", "PTY LTD", "LIMITED", "LTD", "TRUST", "& ASSOCIATES", "INVESTMENTS", "SERVICES", "GROUP", "SOLUTIONS", "AND TAXATION", "ACCOUNTANTS", "AUSTRALIA", "PERTH", etc.
   - Keep the core identifier/acronym (the meaningful part)
   - **CRITICAL RULE**: If extracting the root name would make it too broad/generic (single common words), return the WHOLE NAME instead
   - Examples of GOOD extractions:
     * "EXCEED TAX & ACCOUNTING SERVICES" → "Exceed"
     * "SUCCESSPATH ADVISORY" → "Successpath"
     * "EAGLE ESTATE DOC'S" → "Eagle Estate"
     * "EJLJ Investments" → "EJLJ"
     * "WA TAX ACCOUNTANTS" → "WA TAX"
     * "JAR ACCOUNTING AND TAXATION" → "JAR ACCOUNTING"
     * "RILAKRIS INVESTMENTS" → "RILAKRIS"
     * "CSA BUSINESS SOLUTIONS" → "CSA BUSINESS"
     * "MY BOOKKEEPER PERTH" → "MY BOOKKEEPER"
   - Examples of TOO BROAD (return whole name instead):
     * "PHARMACY BRANDS AUSTRALIA" → "PHARMACY BRANDS AUSTRALIA" (NOT just "PHARMACY" - too generic)
     * "PRO ACCOUNTAX" → "PRO ACCOUNTAX" (NOT just "PRO" - too generic/broad)
   - Generic words to avoid as single-word roots: "PHARMACY", "PRO", "TAX", "ACCOUNTING", "BUSINESS", "SOLUTIONS", "SERVICES", "GROUP", etc.

3. FORMAT:
   - Preserve capitalization of the core identifier (e.g., "Exceed", "Successpath", "EJLJ", "WA TAX")
   - For person names, use "First Last" format
   - Remove business prefixes: "The", "A", etc.

Return ONLY valid JSON in this exact format:
{{
  "root_name": "Extracted root name (person or business identifier, or whole name if extraction too broad)",
  "reasoning": "Brief explanation of extraction"
}}

IMPORTANT: If the extracted root would be a single generic word (like "PHARMACY", "PRO", "TAX"), return the WHOLE entity name instead to avoid being too broad.
"""
    
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    
    data = {
        "model": "gpt-4o",
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "max_tokens": 200,
        "temperature": 0.2
    }
    
    try:
        logger.info(f"Extracting root name from entity: {entity_name}")
        response = requests.post(url, headers=headers, json=data, timeout=30)
        
        if response.status_code == 200:
            result = response.json()
            ai_response = result['choices'][0]['message']['content'].strip()
            
            # Remove markdown code blocks if present
            ai_response = re.sub(r'```json\s*', '', ai_response)
            ai_response = re.sub(r'```\s*', '', ai_response).strip()
            
            extraction = json.loads(ai_response)
            root_name = extraction.get('root_name', entity_name)
            reasoning = extraction.get('reasoning', '')
            
            logger.info(f"Root name extracted: {root_name} - {reasoning}")
            return root_name, reasoning
        else:
            logger.error(f"OpenAI API error: {response.status_code} - {response.text}")
            return entity_name, f"API error: {response.status_code}"
            
    except Exception as e:
        logger.error(f"Root name extraction failed: {e}", exc_info=True)
        return entity_name, f"Extraction failed: {e}"

def search_salesforce(name, max_retries=3):
    """Search Salesforce using name with retry logic for rate limits"""
    headers = {
        "Content-Type": "application/json",
        "X-API-KEY": SALESFORCE_API_KEY
    }
    
    # Escape special characters in name
    safe_name = re.sub(r'[|()\-&\'\\+]|\s{2,}', 
                     lambda m: '\\' + m.group(0) if m.group(0) in '|()-&\'\\+' else ' ', 
                     name) if name else ""
    
    if not safe_name:
        logger.warning("No safe name to search with")
        return None
    
    # Build query - search for name in Accounts and Contacts
    query = f'FIND {{"{safe_name}"}} IN ALL FIELDS RETURNING Account(Id, Name, Office_Number__c, primaryEmail__c), Contact(Id, Name, Email, Mobile__c)'
    
    payload = {"query": query}
    
    logger.info(f"Salesforce Query: {query}")
    
    # Retry logic for rate limits
    for attempt in range(max_retries):
        try:
            response = requests.post(SALESFORCE_API_URL, headers=headers, json=payload, timeout=30)
            
            # Check for rate limit errors
            if response.status_code == 429:
                retry_after = int(response.headers.get('Retry-After', 60))
                wait_time = min(retry_after, 120)
                
                if attempt < max_retries - 1:
                    logger.warning(f"Salesforce rate limit hit (429). Waiting {wait_time} seconds before retry {attempt + 2}/{max_retries}")
                    print(f"⏳ Rate limit hit. Waiting {wait_time} seconds before retry...")
                    time.sleep(wait_time)
                    continue
                else:
                    logger.error(f"Salesforce rate limit hit (429) after {max_retries} attempts")
                    return None
            
            elif response.status_code == 503:
                wait_time = (attempt + 1) * 10
                
                if attempt < max_retries - 1:
                    logger.warning(f"Salesforce service unavailable (503). Waiting {wait_time} seconds before retry {attempt + 2}/{max_retries}")
                    print(f"⏳ Service unavailable. Waiting {wait_time} seconds before retry...")
                    time.sleep(wait_time)
                    continue
                else:
                    logger.error(f"Salesforce service unavailable (503) after {max_retries} attempts")
                    return None
            
            elif response.status_code != 200:
                logger.error(f"Salesforce API Error: {response.status_code} - {response.text}")
                return None
            
            # Success
            result = response.json()
            logger.info(f"Salesforce API Response Status: {response.status_code}")
            if attempt > 0:
                logger.info(f"Salesforce query succeeded on retry attempt {attempt + 1}")
            return result
            
        except requests.exceptions.Timeout:
            if attempt < max_retries - 1:
                wait_time = (attempt + 1) * 5
                logger.warning(f"Salesforce request timeout. Waiting {wait_time} seconds before retry {attempt + 2}/{max_retries}")
                time.sleep(wait_time)
                continue
            else:
                logger.error(f"Salesforce request timeout after {max_retries} attempts")
                return None
        
        except Exception as e:
            if attempt < max_retries - 1:
                wait_time = (attempt + 1) * 5
                logger.warning(f"Salesforce search error: {e}. Waiting {wait_time} seconds before retry {attempt + 2}/{max_retries}")
                time.sleep(wait_time)
                continue
            else:
                logger.error(f"Salesforce search failed after {max_retries} attempts: {e}", exc_info=True)
                return None
    
    return None

def evaluate_with_ai(tpb_data, salesforce_results):
    """Send data to OpenAI for match evaluation"""
    if not OPENAI_API_KEY:
        return None, "No OpenAI API key available"
    
    # Format TPB data
    agent_name = tpb_data.get('agent_name', '') or 'N/A'
    root_name = tpb_data.get('root_name', '') or agent_name
    is_entity = tpb_data.get('is_entity', False)
    trading_name = tpb_data.get('trading_name', '') or 'not provided'
    business_address = tpb_data.get('business_address', '') or 'not provided'
    state = tpb_data.get('state', '') or 'not provided'
    city = tpb_data.get('city', '') or 'not provided'
    
    # Build prompt
    prompt = f"""You are evaluating whether Salesforce records match a TPB (Tax Practitioners Board) practitioner.

TPB Practitioner Data:
- Agent Name (Original): {agent_name}
- Root Name (for searching): {root_name}
- Is Entity: {is_entity}
- Trading Name: {trading_name}
- Business Address: {business_address}
- State: {state}
- City: {city}

Salesforce Results:
{json.dumps(salesforce_results, indent=2, ensure_ascii=False)}

CRITICAL MATCHING RULES - FOLLOW STRICTLY:

1. NAME MATCHING (CRITICAL - Calculate similarity properly):
   - Calculate similarity between TPB root name and Salesforce name (0.0 to 1.0)
   - **EXACT MATCH**: Root name exactly matches Salesforce name = 1.0
   - **PREFIX MATCH**: Root name appears at the START of Salesforce name = 0.85-0.95
     * Example: "Exceed" matches "Exceed Building & Design" = 0.90 similarity
     * Example: "Successpath" matches "Successpath Advisory" = 0.90 similarity
     * Example: "Eagle Estate" matches "Eagle Estate Docs" = 0.95 similarity
   - **CONTAINED MATCH**: Root name is contained in Salesforce name = 0.75-0.85
     * Example: "EJLJ" matches "EJLJ Investments" = 0.85 similarity
   - **CLOSE VARIATION**: Similar but not exact = 0.6-0.8
   - **DIFFERENT**: No meaningful match = <0.6
   - If TPB agent_name is an entity, compare root_name with Salesforce names
   - Consider trading_name as additional context
   - **IMPORTANT**: When root name is a business identifier (like "Exceed", "Successpath"), and Salesforce has records starting with that identifier, calculate HIGH similarity (0.85-0.95), NOT 0.0

2. PHONE/MOBILE MATCHING:
   - TPB data has no phone numbers, so phone_match MUST be false
   - You CANNOT say phone matches if TPB has no phone data to verify

3. EMAIL MATCHING:
   - TPB data has no email addresses, so email_match MUST be false
   - You CANNOT say email matches if TPB has no email data to verify

4. CONFIDENCE CALCULATION:
   - Base confidence on name_similarity (0.0 to 1.0)
   - Since TPB has no phone/email: reduce confidence by -0.20 (cannot verify identity)
   - Consider trading_name and address as supporting context (small boost if they align)
   - **For prefix/contained matches**: Don't reduce confidence as much since the name match is strong
   - Final confidence should be between 0.0 and 1.0

5. MATCH GRADE:
   - "exact": 0.95-1.0 confidence (name matches exactly, strong supporting context)
   - "high": 0.75-0.94 confidence (name matches well - prefix/contained matches qualify here)
   - "medium": 0.50-0.74 confidence (name matches, but limited verification possible)
   - "low": 0.25-0.49 confidence (weak name similarity, no verification)
   - "none": 0.0-0.24 confidence (no meaningful match)

6. HAS_MATCH DECISION:
   - Set has_match to true ONLY if match_grade is "exact", "high", or "medium"
   - Set has_match to false if match_grade is "low" or "none"
   - **For prefix matches** (root name at start of Salesforce name): has_match should typically be TRUE with "high" grade

EXAMPLE SCENARIOS:

Scenario 1: TPB root name "Exceed", Salesforce has "Exceed Building & Design", "Exceed Property Group", "Exceed Capital"
- Name similarity: 0.90 (prefix match - "Exceed" is at start of Salesforce names)
- Phone match: false (TPB has no phone)
- Email match: false (TPB has no email)
- Confidence: 0.90 (name) - 0.20 (missing verification) = 0.70
- Grade: "high" (strong name match despite missing verification)
- Has match: true
- Reasoning: "Root name 'Exceed' matches multiple Salesforce records as prefix. Strong name similarity indicates likely match."

Scenario 2: TPB root name "John Smith", Salesforce has "John Smith"
- Name similarity: 1.0 (exact match)
- Phone match: false (TPB has no phone)
- Email match: false (TPB has no email)
- Confidence: 1.0 (name) - 0.20 (missing verification) = 0.80
- Grade: "high"
- Has match: true

Return ONLY valid JSON in this exact format:
{{
  "has_match": true,
  "match_confidence": 0.85,
  "match_grade": "high",
  "best_match_record": {{
    "type": "Contact",
    "id": "003...",
    "name": "John Smith"
  }},
  "reasoning": "Detailed explanation of why this is/isn't a match, including which fields matched and which couldn't be verified",
  "match_factors": {{
    "name_similarity": 0.95,
    "phone_match": false,
    "email_match": false
  }}
}}

If no Salesforce results, return:
{{
  "has_match": false,
  "match_confidence": 0.0,
  "match_grade": "none",
  "best_match_record": null,
  "reasoning": "No Salesforce records found",
  "match_factors": {{
    "name_similarity": 0.0,
    "phone_match": false,
    "email_match": false
  }}
}}
"""
    
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    
    data = {
        "model": "gpt-4o",
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "max_tokens": 500,
        "temperature": 0.3
    }
    
    try:
        logger.info("Sending request to OpenAI API for evaluation...")
        response = requests.post(url, headers=headers, json=data, timeout=30)
        
        if response.status_code == 200:
            result = response.json()
            ai_response = result['choices'][0]['message']['content'].strip()
            logger.info(f"OpenAI API Response Status: {response.status_code}")
            logger.info(f"OpenAI Raw Response: {ai_response}")
            
            # Try to parse JSON response
            try:
                # Remove markdown code blocks if present
                ai_response = re.sub(r'```json\s*', '', ai_response)
                ai_response = re.sub(r'```\s*', '', ai_response).strip()
                ai_analysis = json.loads(ai_response)
                logger.info("Successfully parsed AI response as JSON")
                return ai_analysis, None
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse AI response as JSON: {e}")
                logger.error(f"Raw AI Response: {ai_response}")
                return None, f"Failed to parse AI response as JSON: {e}\nResponse: {ai_response}"
        else:
            logger.error(f"OpenAI API error: {response.status_code} - {response.text}")
            return None, f"OpenAI API error: {response.status_code} - {response.text}"
            
    except Exception as e:
        logger.error(f"OpenAI request failed: {e}", exc_info=True)
        return None, f"OpenAI request failed: {e}"

def prepare_update_data(record_id, tpb_data, salesforce_results, ai_analysis):
    """Prepare update data for a record (doesn't save to DB)"""
    # Prepare AI analysis data
    has_match = ai_analysis.get('has_match', False) if ai_analysis else False
    match_confidence = ai_analysis.get('match_confidence', 0.0) if ai_analysis else 0.0
    match_grade = ai_analysis.get('match_grade', 'none') if ai_analysis else 'none'
    best_match = ai_analysis.get('best_match_record') if ai_analysis else None
    reasoning = ai_analysis.get('reasoning', '') if ai_analysis else ''
    match_factors = ai_analysis.get('match_factors', {}) if ai_analysis else {}
    
    # Store best match as JSON string
    best_match_json = json.dumps(best_match) if best_match else None
    
    # Return tuple ready for batch update
    return (
        'Yes' if has_match else 'No',
        match_confidence,
        match_grade,
        best_match_json,
        reasoning,
        match_factors.get('name_similarity', 0.0),
        str(match_factors.get('phone_match', False)),
        str(match_factors.get('email_match', False)),
        tpb_data.get('root_name', ''),
        'Yes' if tpb_data.get('is_entity', False) else 'No',
        datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        record_id
    )

def update_database_batch(update_data_list):
    """Update multiple records in a single batch transaction"""
    if not update_data_list:
        return 0
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    update_sql = f"""
        UPDATE {TABLE_NAME} 
        SET AI_Has_Match = ?,
            AI_Match_Confidence = ?,
            AI_Match_Grade = ?,
            AI_Best_Match_Record = ?,
            AI_Reasoning = ?,
            AI_Name_Similarity = ?,
            AI_Phone_Match = ?,
            AI_Email_Match = ?,
            AI_Root_Name = ?,
            AI_Is_Entity = ?,
            AI_Last_Check = ?
        WHERE id = ?
    """
    
    try:
        cursor.executemany(update_sql, update_data_list)
        conn.commit()
        logger.info(f"Batch updated {len(update_data_list)} records in single transaction")
        return len(update_data_list)
    except Exception as e:
        conn.rollback()
        logger.error(f"Error in batch update: {e}", exc_info=True)
        return 0
    finally:
        conn.close()

def process_record(record_id, agent_name, trading_name, business_address, state, city):
    """Process a single record: detect type, extract root name, search Salesforce, evaluate with AI. Returns update data."""
    logger.info(f"{'='*60}")
    logger.info(f"Processing Record ID: {record_id}")
    logger.info(f"  Agent Name: {agent_name}")
    logger.info(f"  Trading Name: {trading_name if trading_name else '(none)'}")
    logger.info(f"{'='*60}")
    
    print(f"\n{'='*60}")
    print(f"📋 Processing Record ID: {record_id}")
    print(f"   Agent Name: {agent_name}")
    print(f"   Trading Name: {trading_name if trading_name else '(none)'}")
    print(f"{'='*60}")
    
    # Step 1: Detect if agent_name is entity or person
    logger.info("Step 1: Detecting name type...")
    print("\n🔍 Step 1: Detecting name type...")
    name_type, original_name, detection_reasoning = detect_name_type(agent_name)
    is_entity = (name_type == "entity")
    
    print(f"   Type: {name_type}")
    print(f"   Reasoning: {detection_reasoning}")
    
    # Step 2: Extract root name if entity
    root_name = original_name
    extraction_reasoning = ""
    
    if is_entity:
        logger.info("Step 2: Extracting root name from entity...")
        print("\n🔍 Step 2: Extracting root name from entity...")
        root_name, extraction_reasoning = extract_root_name(agent_name)
        print(f"   Root Name: {root_name}")
        print(f"   Reasoning: {extraction_reasoning}")
    else:
        logger.info("Step 2: Using original name (person name detected)")
        print("\n✅ Step 2: Using original name (person name detected)")
        root_name = agent_name
    
    # Step 3: Search Salesforce using root name
    logger.info("Step 3: Searching Salesforce...")
    print(f"\n🔍 Step 3: Searching Salesforce with root name: {root_name}")
    salesforce_results = search_salesforce(root_name)
    
    if not salesforce_results:
        logger.warning("No Salesforce results or error occurred")
        print("❌ No Salesforce results or error occurred")
        # Still prepare update data with no match
        ai_analysis = {
            'has_match': False,
            'match_confidence': 0.0,
            'match_grade': 'none',
            'best_match_record': None,
            'reasoning': 'No Salesforce results found',
            'match_factors': {
                'name_similarity': 0.0,
                'phone_match': False,
                'email_match': False
            }
        }
        
        tpb_data = {
            'agent_name': agent_name,
            'root_name': root_name,
            'is_entity': is_entity,
            'trading_name': trading_name,
            'business_address': business_address,
            'state': state,
            'city': city
        }
        
        return prepare_update_data(record_id, tpb_data, None, ai_analysis)
    
    records_count = len(salesforce_results.get('searchRecords', []))
    logger.info(f"Found {records_count} Salesforce records")
    print(f"✅ Found {records_count} Salesforce records")
    
    # Log full Salesforce results
    logger.info("Salesforce Results:")
    logger.info(json.dumps(salesforce_results, indent=2, ensure_ascii=False))
    
    # Step 4: Evaluate with AI
    logger.info("Step 4: Evaluating with AI...")
    print("\n🤖 Step 4: Evaluating with AI...")
    
    tpb_data = {
        'agent_name': agent_name,
        'root_name': root_name,
        'is_entity': is_entity,
        'trading_name': trading_name,
        'business_address': business_address,
        'state': state,
        'city': city
    }
    
    logger.info(f"TPB Data sent to AI: {json.dumps(tpb_data, indent=2)}")
    ai_analysis, error = evaluate_with_ai(tpb_data, salesforce_results)
    
    if not ai_analysis:
        logger.error(f"AI evaluation failed: {error}")
        print(f"❌ AI evaluation failed: {error}")
        return None
    
    # Log full AI analysis
    logger.info("AI Analysis Result:")
    logger.info(json.dumps(ai_analysis, indent=2, ensure_ascii=False))
    
    print(f"✅ AI Evaluation:")
    print(f"   Has Match: {'Yes' if ai_analysis.get('has_match', False) else 'No'}")
    print(f"   Confidence: {ai_analysis.get('match_confidence', 0.0):.2%}")
    print(f"   Grade: {ai_analysis.get('match_grade', 'none')}")
    print(f"   Reasoning: {ai_analysis.get('reasoning', '')[:100]}...")
    
    # Return update data (don't save yet - will batch save)
    return prepare_update_data(record_id, tpb_data, salesforce_results, ai_analysis)

def main():
    logger.info("="*60)
    logger.info("Starting TPB AI Processing Script")
    logger.info(f"Log file: {LOG_FILE}")
    logger.info("="*60)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Get records that haven't been processed yet
    cursor.execute(f"""
        SELECT id, agent_name, trading_name, business_address, state, city 
        FROM {TABLE_NAME} 
        WHERE agent_name IS NOT NULL AND agent_name != ''
        AND (AI_Last_Check IS NULL OR AI_Last_Check = '')
    """)
    
    records = cursor.fetchall()
    conn.close()
    
    if not records:
        logger.info("No unprocessed records found")
        print("✅ No unprocessed records found")
        return
    
    logger.info(f"Found {len(records)} records to process")
    print(f"📋 Found {len(records)} records to process")
    print(f"⚠️  This will process ALL {len(records)} records (may take a while and use API credits)")
    print(f"📝 Logging to: {LOG_FILE}")
    response = input("Do you want to proceed? (y/N): ").strip().lower()
    
    if response != 'y':
        logger.info("Processing cancelled by user")
        print("❌ Processing cancelled")
        return
    
    print()
    logger.info("Processing started")
    
    BATCH_SIZE = 25  # Save to database every 25 records
    processed = 0
    successful = 0
    failed = 0
    batch_update_data = []  # Collect update data for batch writes
    
    for record_id, agent_name, trading_name, business_address, state, city in records:
        try:
            update_data = process_record(record_id, agent_name, trading_name, business_address, state, city)
            
            if update_data:
                batch_update_data.append(update_data)
                successful += 1
                logger.info(f"Record {record_id} processed successfully")
            else:
                failed += 1
                logger.warning(f"Record {record_id} processing failed")
        except Exception as e:
            failed += 1
            logger.error(f"Error processing record {record_id}: {e}", exc_info=True)
        
        processed += 1
        
        # Batch save every BATCH_SIZE records
        if len(batch_update_data) >= BATCH_SIZE:
            saved_count = update_database_batch(batch_update_data)
            logger.info(f"Batch saved {saved_count} records to database")
            print(f"\n💾 Batch saved {saved_count} records to database (1 disk write)")
            batch_update_data = []  # Clear batch
        
        # Progress update every 5 records
        if processed % 5 == 0:
            logger.info(f"Progress: {processed}/{len(records)} processed ({successful} successful, {failed} failed)")
            print(f"\n📊 Progress: {processed}/{len(records)} processed ({successful} successful, {failed} failed)\n")
        
        # Small delay between requests
        if processed < len(records):
            time.sleep(2)
    
    # Save any remaining records in final batch
    if batch_update_data:
        saved_count = update_database_batch(batch_update_data)
        logger.info(f"Final batch saved {saved_count} records to database")
        print(f"\n💾 Final batch saved {saved_count} records to database")
    
    logger.info("="*60)
    logger.info(f"Processing complete! Total: {processed}, Successful: {successful}, Failed: {failed}")
    logger.info("="*60)
    
    print(f"\n{'='*60}")
    print(f"✅ Processing complete!")
    print(f"   Total: {processed}")
    print(f"   Successful: {successful}")
    print(f"   Failed: {failed}")
    print(f"💾 Disk writes optimized: ~{processed // BATCH_SIZE + (1 if processed % BATCH_SIZE > 0 else 0)} writes instead of {processed} writes")
    print(f"   ({(1 - (processed // BATCH_SIZE + (1 if processed % BATCH_SIZE > 0 else 0)) / processed) * 100:.1f}% reduction in disk writes)")
    print(f"📝 Full log saved to: {LOG_FILE}")

if __name__ == "__main__":
    main()

