import os
import io
import time
import base64
from datetime import datetime
from flask import Flask, render_template, request, jsonify
from PIL import Image
import requests
from dotenv import load_dotenv
import urllib3.util.connection
urllib3.util.connection.HAS_IPV6 = False

from pathlib import Path

env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=env_path, override=True, encoding="utf-8-sig")

app = Flask(__name__)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
print("API KEY LOADED:", bool(GEMINI_API_KEY))

def assign_municipal_email(city: str) -> str:
    """Smart routing logic based on detected city."""
    city_name = (city or "").lower()
    routing_map = {
        "indore": "nn.indore@mpurban.gov.in",
        "burhanpur": "nn.burhanpur@mpurban.gov.in",
        "bhopal": "nn.bhopal@mpurban.gov.in",
        "gwalior": "nn.gwalior@mpurban.gov.in",
        "jabalpur": "nn.jabalpur@mpurban.gov.in",
        "ujjain": "nn.ujjain@mpurban.gov.in",
    }
    for key, email in routing_map.items():
        if key in city_name:
            return email
    return "complaints@mpurban.gov.in"


def reverse_geocode(lat: float, lng: float):
    """Converts GPS coordinates to full address and city using OpenStreetMap Nominatim."""
    try:
        url = "https://nominatim.openstreetmap.org/reverse"
        params = {"lat": lat, "lon": lng, "format": "json"}
        headers = {"User-Agent": "CivicSightWeb/1.0 (civic-issue-reporter)"}
        resp = requests.get(url, params=params, headers=headers, timeout=8)

        if resp.status_code == 200:
            data = resp.json()
            display_name = data.get("display_name", f"Lat {lat}, Lng {lng}")
            addr = data.get("address", {})
            city = (
                addr.get("city")
                or addr.get("town")
                or addr.get("state_district")
                or addr.get("county")
                or ""
            )
            return f"📍 Location: {display_name}", assign_municipal_email(city)
    except Exception:
        pass

    return f"📍 Location: Lat {lat}, Lng {lng}", "complaints@mpurban.gov.in"


def compress_image_to_base64(image_file) -> str:
    img = Image.open(image_file.stream).convert("RGB")
    img.thumbnail((640, 640))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=60)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/location", methods=["POST"])
def get_location_info():
    data = request.get_json()
    lat = data.get("lat")
    lng = data.get("lng")

    if lat is None or lng is None:
        return jsonify({"error": "Invalid coordinates"}), 400

    address, target_email = reverse_geocode(lat, lng)
    return jsonify({"address": address, "target_email": target_email})


@app.route("/api/analyze", methods=["POST"])
def analyze_pothole():
    if not GEMINI_API_KEY:
        return jsonify({"error": "GEMINI_API_KEY is missing in .env file."}), 500

    if "image" not in request.files:
        return jsonify({"error": "Please upload an image first."}), 400

    image_file = request.files["image"]
    language = request.form.get("language", "en")
    live_address = request.form.get("address", "📍 Location: Not Provided")

    try:
        base64_image = compress_image_to_base64(image_file)
    except Exception as e:
        return jsonify({"error": f"Invalid image format: {str(e)}"}), 400

    if language == "hi":
        prompt_text = (
            "You are an AI civic and sanitation inspector for an Indian municipal corporation. "
            "Analyze this image and automatically identify the civic problem—such as Pothole/Broken Road, "
            "Roadside Garbage/Open Dumping, Overflowing Dustbin, Littering, Sewage/Drainage Overflow, "
            "Waterlogging, or Damaged Public Infrastructure. "
            "If the image does NOT show any genuine civic, road, or sanitation problem, reply ONLY in pure Hindi with:\n"
            "❌ इस फोटो में कोई सड़क या स्वच्छता संबंधी समस्या नहीं मिली। कृपया गड्ढे, कचरे या अन्य नागरिक समस्या की स्पष्ट फोटो अपलोड करें।\n"
            "Otherwise, write the issue, category, priority, and a formal 2-line municipal complaint STRICTLY in pure Hindi (Devanagari script). "
            "Do NOT use English words. Format exactly like this:\n"
            "🚨 समस्या: [सटीक समस्या, जैसे - सड़क के किनारे कचरे का ढेर / गहरा गड्ढा / जलभराव]\n"
            "🏷️ श्रेणी: [सड़क मरम्मत / स्वच्छता एवं कचरा / जल निकासी / सार्वजनिक ढांचा]\n"
            "🔴 प्राथमिकता: [उच्च / मध्यम / निम्न]\n"
            "शिकायत: [यहाँ हिंदी में 2 लाइन की औपचारिक शिकायत लिखें]"
        )
        closing_msg = "धन्यवाद!"
    else:
        prompt_text = (
            "You are an AI civic and sanitation inspector for an Indian municipal corporation. "
            "Analyze this image and automatically identify the civic problem—such as Pothole/Broken Road, "
            "Roadside Garbage/Open Dumping, Overflowing Dustbin, Littering, Sewage/Drainage Overflow, "
            "Waterlogging, or Damaged Public Infrastructure. "
            "If the image does NOT show any genuine civic, road, or sanitation problem, reply ONLY with:\n"
            "❌ No civic or sanitation hazard detected in this image. Please upload a clear photo of road damage, garbage, or a public issue.\n"
            "Otherwise, assess the severity and write a formal 2-line municipal complaint in English. Format exactly like this:\n"
            "🚨 Issue: [Specific Issue, e.g., Roadside Garbage Dump / Deep Pothole / Waterlogging]\n"
            "🏷️ Category: [Road Damage / Sanitation & Garbage / Drainage / Public Infrastructure]\n"
            "🔴 Priority: [High / Medium / Low]\n"
            "Complaint: [Your formal 2-line complaint here]"
        )
        closing_msg = "Thank you!"

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt_text},
                    {"inline_data": {"mime_type": "image/jpeg", "data": base64_image}},
                ]
            }
        ]
    }

    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3-flash-preview:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY.strip(),
    }

    # 3-Attempt Retry Logic with real error logging
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=45)
            if response.status_code == 200:
                res_json = response.json()
                ai_text = res_json["candidates"][0]["content"]["parts"][0]["text"]
                current_time = datetime.now().strftime("%d %b %Y, %I:%M %p")
                final_report = f"{live_address}\n🕒 Time: {current_time}\n\n{ai_text}\n\n{closing_msg}"
                return jsonify({"report": final_report})

            elif response.status_code == 503 and attempt < max_retries:
                time.sleep(2.5)
                continue
            else:
                print("GEMINI API ERROR:", response.status_code, response.text)
                return jsonify({"error": f"AI Server Error ({response.status_code}): {response.text}"}), 502

        except requests.exceptions.RequestException as e:
            print(f"ATTEMPT {attempt} FAILED:", repr(e))
            if attempt < max_retries:
                time.sleep(2)
            else:
                return jsonify({"error": f"Connection Error: {str(e)}"}), 504

    return jsonify({"error": "AI server is busy. Please try again later."}), 503


if __name__ == "__main__":
    app.run(debug=True)
