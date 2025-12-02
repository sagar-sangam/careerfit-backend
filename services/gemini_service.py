import os
import json
import google.generativeai as genai
from dotenv import load_dotenv

# Environment variables load karna
load_dotenv()

# API Key configure karna
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    print("⚠️ Warning: GEMINI_API_KEY not found in environment variables.")

genai.configure(api_key=api_key)

def analyze_and_correct_answer(question, user_answer, job_role):
    """
    User ke answer ko analyze karta hai aur structured JSON feedback return karta hai.
    """
    try:
        # Gemini Pro model use kar rahe hain
        model = genai.GenerativeModel('gemini-2.5-flash') # Ya 'gemini-pro'

        # Prompt Engineering: Gemini ko strict JSON return karne ke liye force karna
        prompt = f"""
        You are an expert technical interviewer for a {job_role} position. 
        Analyze the following answer given by a candidate.

        **Question:** {question}
        **Candidate's Answer:** {user_answer}

        **Task:**
        1. Provide the IDEAL, correct answer for the question.
        2. Rate the candidate's answer on a scale of 1-10.
        3. Give a 1-sentence summary of their performance.
        4. List 2 specific areas for improvement.

        **Output Format:**
        Return ONLY a raw JSON object (no markdown, no ```json tags) with this structure:
        {{
            "correct_answer": "The ideal answer...",
            "feedback": {{
                "score": 8,
                "summary": "Good attempt but missed X.",
                "improvement_areas": ["Mention X", "Be more specific about Y"]
            }}
        }}
        """

        response = model.generate_content(prompt)
        
        # Response cleaning (Kabhi kabhi Gemini markdown ```json add kar deta hai)
        clean_text = response.text.strip()
        if clean_text.startswith("```"):
            clean_text = clean_text.replace("```json", "").replace("```", "")
        
        return json.loads(clean_text)

    except Exception as e:
        print(f"🔥 Gemini Service Error: {e}")
        # Fallback agar AI fail ho jaye
        return {
            "correct_answer": "AI service unavailable. Please refer to standard documentation.",
            "feedback": {
                "score": 0,
                "summary": "Could not analyze answer due to technical error.",
                "improvement_areas": ["Check internet connection", "Verify API Key"]
            }
        }