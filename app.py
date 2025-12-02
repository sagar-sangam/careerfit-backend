import os
import json
import time
import random
import tempfile
# import mimetypes # NOTE: Built-in mimetypes module removed due to reported "not found" error.
from flask import Flask, jsonify, request
from flask_cors import CORS
from pydantic import BaseModel, ValidationError
from dotenv import load_dotenv

# --- Gemini SDK Imports ---
from google import genai
from google.genai import types
from company_data import COMPANY_MAPPING

# --- 1. NEW SERVICE IMPORTS ---
import uuid
from flask_socketio import SocketIO # Agar use kar rahe hain toh
# Ensure services folder is correctly set up relative to app.py
from services.gemini_service import analyze_and_correct_answer
from services.stt_tts_service import generate_tts_audio
# ----------------------------------------------------
# 1. SETUP & CONFIGURATION
# ----------------------------------------------------

# Load environment variables (The actual Key NAME should be used, not the value)
load_dotenv()
INTERVIEW_SESSIONS = {}
# 🔥 FIX 1: API Key name use kiya gaya, assume karte hue ki .env mein key ka naam GEMINI_API_KEY hi hai.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") 

if not GEMINI_API_KEY:
    print("⚠️ WARNING: GEMINI_API_KEY not found in .env file. Resume analysis will use a fallback (MOCK) response.")

# Initialize Gemini Client (Will be None if API key is missing)
client = None
if GEMINI_API_KEY:
    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        print("Gemini client initialized successfully.")
    except Exception as e:
        print(f"Error initializing Gemini client: {e}")

app = Flask(__name__)
# Allow requests from React frontend (usually on port 3000)
CORS(app, resources={r"/*": {"origins": "http://localhost:5173"}})
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'my_secret_key')
socketio = SocketIO(app, cors_allowed_origins="http://localhost:5173")

# Example: socketio = SocketIO(app, cors_allowed_origins=["http://localhost:5173", "http://127.0.0.1:3000"])

# ----------------------------------------------------
# 2. DATA MODELS (Pydantic for defining expected JSON output)
# ----------------------------------------------------

class ExtractedProfile(BaseModel):
    name: str
    branch: str
    skills: list[str]
    education: str
    summary: str | None = None # Optional field

# ----------------------------------------------------
# 3. MOCK DATA & HELPER FUNCTIONS
# ----------------------------------------------------

FEATURES_DATA = [
    {"id": 1, "title": "AI Feedback", "description": "Instant, personalized feedback on your answers and communication style."},
    {"id": 2, "title": "Behavioral + Technical", "description": "Practice a balanced mix of HR and domain-specific questions."},
    {"id": 3, "title": "Record & Review", "description": "Record your sessions and review your performance later for self-improvement."},
    {"id": 4, "title": "Free Trial", "description": "Start practicing right away without any payment or sign-up commitment."},
]

DEMO_QUESTIONS = [
    "What is the difference between AC and DC current?",
    "Explain the concept of threading in Python.",
    "Describe your biggest achievement in your diploma project.",
]

def generate_mock_feedback(answer):
    """Generates simple feedback based on the length of the answer."""
    if not answer or len(answer) < 30:
        return {"feedback": "Your answer is too brief. Please elaborate on the technical details. Score: 5/10."}
    if len(answer) > 100:
        return {"feedback": "Excellent comprehensive answer! Very clear and well-structured. Score: 9/10."}
    return {"feedback": "Good attempt! Ensure you use relevant industry terms in your explanation. Score: 7/10."}

# Mock data for when Gemini is not configured
MOCK_PROFILE_DATA = {
    "name": "Mock Candidate (API Key Missing)",
    "branch": "Electrical Engineering",
    "skills": ["PLC Programming", "AutoCAD", "Circuit Analysis", "Python Scripting"],
    "education": "Diploma in Electrical Engineering, 2024",
    "summary": "This is a mock summary because the Gemini API key was not found. Please set GEMINI_API_KEY in your .env file to get real analysis.",
}

def load_json_questions():
    """Loads all questions from the data/questions.json file (Branch > Company > Questions structure)."""
    try:
        # NOTE: data folder ki zaroorat hai. data/questions.json path assume kiya gaya hai.
        file_path = os.path.join('data', 'questions.json') 
        
        # Check if file exists before trying to open
        if not os.path.exists(file_path):
             print(f"ERROR: File not found at {file_path}. Please check your project structure.")
             return {}
             
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
            
    except json.JSONDecodeError:
        print("ERROR: data/questions.json is not a valid JSON file. Check for syntax errors.")
        return {}
    except Exception as e:
        print(f"An unexpected error occurred while loading questions: {e}")
        return {}
# ----------------------------------------------------
# 4. ENDPOINTS
# ----------------------------------------------------

# GET /api/features
@app.route('/api/features', methods=['GET'])
def get_features():
    time.sleep(0.5) 
    return jsonify(FEATURES_DATA)

# GET /api/demo/question
@app.route('/api/demo/question', methods=['GET'])
def get_demo_question():
    time.sleep(0.3)
    question = random.choice(DEMO_QUESTIONS)
    return jsonify({"question": question})

# POST /api/demo/submit
@app.route('/api/demo/submit', methods=['POST'])
def submit_demo_answer():
    data = request.get_json()
    answer = data.get('answer', '')
    
    if not answer:
        return jsonify({"error": "Answer required"}), 400

    print(f"Received answer length: {len(answer)}")
    time.sleep(2) # Simulate AI processing time
    
    feedback_data = generate_mock_feedback(answer)
    return jsonify(feedback_data)


# POST /api/analyze-resume
@app.route('/api/analyze-resume', methods=['POST'])
def analyze_resume_endpoint():
    
    # ------------------ MOCK RESPONSE FALLBACK ------------------
    if not client:
        time.sleep(2) # Simulate analysis time
        return jsonify(MOCK_PROFILE_DATA)
    # -------------------------------------------------------------
        
    if 'resume' not in request.files:
        return jsonify({"error": "No resume file provided."}), 400

    file = request.files['resume'] 
    
    if not file:
        return jsonify({"error": "No resume file provided."}), 400
    
    # 1. MIME Type and Extension Validation/Determination
    
    temp_filepath = None
    uploaded_file = None
    
    # 🔥 FIX 2: MIME Type detection using file extension (to avoid 'mimetype' attribute error)
    # file_extension = os.path.splitext(file.filename)[1].lower() 
    file_extension='.pdf'
    
    detected_mime_type = None

    if file_extension == '.pdf':
        detected_mime_type = 'application/pdf'
    elif file_extension == '.docx':
        detected_mime_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    else:
        # If unsupported extension is found, exit early
        return jsonify({"error": "Unsupported file type. Please upload a PDF or DOCX file."}), 400

    print(f"Received file: {file.filename}, Detected Type: {detected_mime_type}")

    # 2. Save file temporarily and Upload to Gemini
    try:
        upload_dir = "temp_uploads"

        # Create folder if not exists
        if not os.path.exists(upload_dir):
            os.makedirs(upload_dir)

        # Create a unique file name
        unique_name = f"{int(time.time())}_{file.filename}"
        temp_filepath = os.path.join(upload_dir, unique_name)

        # Save the file to the local folder
        file.save(temp_filepath)
        print(f"File saved locally at: {temp_filepath}")

        # Upload file to Gemini
        uploaded_file = client.files.upload(
            file=temp_filepath,
            
        )
        print(f"File uploaded successfully to Gemini: {uploaded_file.name}")

    except Exception as e:
        print(f"File upload error: {e}")
        return jsonify({"error": "Failed to handle file for AI processing."}), 500
    finally:
        # Ensure the local temporary file is deleted
        if temp_filepath and os.path.exists(temp_filepath):
            os.remove(temp_filepath)
            
    # 3. Call Gemini for structured generation
    try:
        prompt = f"""
        You are an expert resume parsing AI. Analyze the provided resume file. 
        Strictly extract the following key details for a Diploma student:
        - name
        - branch
        - skills (List of key technical and soft skills)
        - education (Main education degree/diploma and year)
        - summary (A brief, one-sentence career summary)

        Return the result ONLY as a JSON object that strictly matches the following schema:
        {json.dumps(ExtractedProfile.model_json_schema(), indent=2)}
        """
        
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=[prompt, uploaded_file],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                # response_schema=ExtractedProfile, # Using response_mime_type="application/json" is generally preferred for simple structured data
            ),
        )

        # 4. Parse and Validate the JSON response
        if response.text:
            # Clean up the JSON string (Gemini sometimes wraps it in ```json ... ```)
            json_string = response.text.strip().replace("```json", "").replace("```", "").strip()
            
            extracted_data = json.loads(json_string)
            ExtractedProfile(**extracted_data) # Pydantic Validation check
            return jsonify(extracted_data)
        else:
            return jsonify({"error": "AI returned an empty profile."}), 500

    except ValidationError as e:
        print(f"Pydantic Validation Error: {e}")
        return jsonify({"error": "AI response format was incorrect. Try again."}), 500

    except json.JSONDecodeError:
        # print(f"JSON Decode Error: AI response was not valid JSON: {response.text}")
        return jsonify({"error": "AI did not return a valid JSON object."}), 500
        
    except Exception as e:
        print(f"Gemini generation error: {e}")
        return jsonify({"error": "Error during profile extraction by AI."}), 500
        
        
    # POST /api/companies (New)
@app.route('/api/companies', methods=['POST'])
def get_companies_by_branch():
    """Returns a list of core diploma companies based on the candidate's branch."""
    # Request body se branch nikalna
    data = request.get_json()
    branch = data.get('branch', '').lower().strip()
    
    if not branch:
        return jsonify({"error": "Branch information is required."}), 400

    # Branch matching logic
    # Hum candidate ki branch (e.g., 'electrical') ko COMPANY_MAPPING ki keys 
    # (e.g., 'electrical engineering') se match kar rahe hain.
    found_key = next((key for key in COMPANY_MAPPING if branch in key), None)
    
    if found_key:
        # Match mil gaya, us branch ki companies return karo
        companies = COMPANY_MAPPING[found_key]
        print(f"Companies found for: {found_key}")
        return jsonify(companies), 200
    else:
        # Match nahi mila to empty list return karo
        print(f"No specific company list found for branch: {branch}")
        return jsonify([]), 200



# POST /api/interview/start
@app.route('/api/interview/start', methods=['POST'])
def start_interview():
    print("--- API HIT: /api/interview/start (Python) ---")
    
    try:
        data = request.get_json()
        
        # 1. Data Retrieval aur Type Handling
        
        # Data ko seedhe request body se nikalna
        company_raw = data.get('company', 'Tech Company')
        branch_raw = data.get('branch', 'General')
        name = data.get('name', 'Candidate')
        
        # 🔥 FIX: Check karte hain ki company_raw aur branch_raw string hain ya objects
        
        # Company ka naam extract karna
        if isinstance(company_raw, dict):
            # Agar front-end ne pura companyData object bheja hai, toh usme se 'company' key nikalenge
            company = company_raw.get('company', 'Tech Company').upper().strip()
        elif isinstance(company_raw, str):
            company = company_raw.upper().strip()
        else:
            company = 'TECH COMPANY' # Fallback

        # Branch ka naam extract karna
        if isinstance(branch_raw, dict):
            # Agar front-end ne pura profileData object bheja hai, toh usme se 'branch' key nikalenge
            branch = branch_raw.get('branch', 'General').upper().strip()
        elif isinstance(branch_raw, str):
            branch = branch_raw.upper().strip()
        else:
            branch = 'GENERAL' # Fallback
            
        # Agar name object mein tha (jaise profileData), toh usse nikalenge
        if isinstance(name, dict):
            name = name.get('name', 'Candidate')
        
        print(f"Parsed Start Data: Name={name}, Branch={branch}, Company={company}")
        
        # Ek naya session ID generate karein
        session_id = str(uuid.uuid4())
        
        # 2. JSON se Question Select karna
        all_questions_data = load_json_questions()
        first_question_text = None
        
        try:
            # Nested dictionary access: Branch -> Company -> Question List
            branch_data = all_questions_data.get(branch)
            if branch_data is None:
                raise ValueError(f"Branch '{branch}' not found in questions data.")
            
            company_questions_list = branch_data.get(company)
            if company_questions_list is None or not company_questions_list:
                raise ValueError(f"Company '{company}' questions not found for branch '{branch}'.")
            
            selected_question = random.choice(company_questions_list)
            
            # Greeting aur Question ko jodna
            greeting_text = f"Hello {name}. Welcome to your interview for {company}. Let's start the process. "
            final_question_text = greeting_text + selected_question
            
            print(f"✅ Question selected for {company} ({branch}): {final_question_text}")
        
        except ValueError as ve:
            print(f"⚠️ Data Retrieval Error: {ve}")
            final_question_text = f"Hello {name}. Welcome to the interview. The question set for {company} is currently unavailable. Let's start with a general question: Please tell us about your profile and key technical skills."
            selected_question = final_question_text

        # 3. Session State Store karna
        global INTERVIEW_SESSIONS
        INTERVIEW_SESSIONS[session_id] = {
            'name': name,
            'branch': branch,
            'company': company,
            'round_count': 1,
            'history': [{'question': selected_question, 'answer': None, 'feedback': None}], 
        }
        
        # 4. TTS Audio Generation
        audio_file_path = generate_tts_audio(
            text=final_question_text, 
            session_id=session_id
        )
        
        
       # 5. Frontend ke liye full URL banana
        audio_url = None
        if audio_file_path:
            # Example audio_file_path: './static/audio/a1b2c3d4.mp3'
            
            # Step 1: './' prefix ko remove karein
            if audio_file_path.startswith('./'):
                relative_path = audio_file_path.replace('./', '') # -> static/audio/a1b2c3d4.mp3
            else:
                relative_path = audio_file_path
                
            # Step 2: Ensure the path only contains the relative part
            # Agar galti se 'http://localhost:3000/' phir bhi add ho gaya hai, toh usse hata dein:
            if relative_path.startswith('http://localhost:3000/'):
                relative_path = relative_path.replace('http://localhost:3000/', '')
                
            # Step 3: Final URL banao (Yahaan hum sirf base URL ek baar jodenge)
            # NOTE: Agar aapka app.py port 3000 par chala raha hai, toh 3000 use karein
            audio_url = f"http://localhost:3000/{relative_path}" 

        print(f"Generated Audio URL: {audio_url}")
        # 6. Response bhej dena
        return jsonify({
            "session_id": session_id, 
            "question": final_question_text,
            "audio_url": audio_url, 
        }), 200

    except Exception as e:
        print(f"🔥 UNEXPECTED ERROR starting interview: {e}")
        return jsonify({"error": f"Failed to start interview: {e}"}), 500

# ----------------------------------------------------
# 5. START SERVER
# ----------------------------------------------------
if __name__ == '__main__':
    # Ensure static directory exists for audio files
    if not os.path.exists('static/audio'):
        os.makedirs('static/audio')
if __name__ == '__main__':
    # Ensure static directory exists for audio files
    if not os.path.exists('static/audio'):
        os.makedirs('static/audio')
    
    # 🔥 CHANGE: Use socketio.run() instead of app.run()
    # Kyunki humne SocketIO aur Flask dono ko integrate kiya hai.
    print("\n--- Starting Flask Server ---")
    print("Backend running on http://localhost:3000")
    print("Frontend should connect to this address (http://localhost:3000).")
    print("-----------------------------\n")
    
    socketio.run(app, port=3000, debug=True)