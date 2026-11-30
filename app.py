import os
import re
import json
import uuid
import random
import base64
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timedelta
from flask import Flask, request, redirect, url_for, session, render_template_string, flash, jsonify, send_file
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from pathlib import Path

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "bluelite-v8-liberia-2026")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=3650)
app.config["SESSION_REFRESH_EACH_REQUEST"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
db_url = os.environ.get("DATABASE_URL", "sqlite:///bluelite_v8.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

UPLOAD_DIR = os.path.join(app.root_path, "static", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

db = SQLAlchemy(app)

def ensure_chat_delete_columns():
    try:
        from sqlalchemy import inspect, text
        insp = inspect(db.engine)
        if "chat_message" not in insp.get_table_names():
            return
        existing = {c["name"] for c in insp.get_columns("chat_message")}
        alter_stmts = []
        if "deleted_for_sender" not in existing:
            alter_stmts.append("ALTER TABLE chat_message ADD COLUMN deleted_for_sender BOOLEAN DEFAULT FALSE")
        if "deleted_for_receiver" not in existing:
            alter_stmts.append("ALTER TABLE chat_message ADD COLUMN deleted_for_receiver BOOLEAN DEFAULT FALSE")
        if "deleted_for_everyone" not in existing:
            alter_stmts.append("ALTER TABLE chat_message ADD COLUMN deleted_for_everyone BOOLEAN DEFAULT FALSE")
        if alter_stmts:
            with db.engine.begin() as conn:
                for stmt in alter_stmts:
                    conn.execute(text(stmt))
    except Exception as e:
        print(f"[schema check] {e}")
LRD_RATE = 190.0

# Embedded key from your Google AI Studio screenshot (replace with full copied key if needed)
ENV_FILE = os.path.expanduser("~/.bluelite.env")
if os.path.exists(ENV_FILE):
    with open(ENV_FILE, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# ==================== DATABASE MODELS ====================
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(100), nullable=False)
    username = db.Column(db.String(50), unique=True, nullable=False)
    phone = db.Column(db.String(30), unique=True, nullable=True)
    birthday = db.Column(db.String(20), default="2004-05-15")
    gender = db.Column(db.String(20), default="Not specified")
    city = db.Column(db.String(80), default="Monrovia, Liberia")
    bio = db.Column(db.String(200), default="Connected on Blue Lite")
    password_hash = db.Column(db.String(255), nullable=False)
    avatar_color = db.Column(db.String(20), default="#1877f2")
    avatar_data = db.Column(db.Text, nullable=True)
    avatar_url = db.Column(db.String(400), nullable=True)
    is_verified = db.Column(db.Boolean, default=False)
    blue_points = db.Column(db.Integer, default=30)
    default_privacy = db.Column(db.String(20), default="Public")
    friend_req_privacy = db.Column(db.String(30), default="Everyone")
    show_active_status = db.Column(db.Boolean, default=True)
    language = db.Column(db.String(30), default="English")
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class CustomAI(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    persona = db.Column(db.Text, nullable=False)
    avatar_data = db.Column(db.Text, nullable=True)
    avatar_color = db.Column(db.String(20), default="#7c3aed")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    owner = db.relationship("User", backref="custom_ais")

class AIChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    ai_bot_id = db.Column(db.Integer, db.ForeignKey("custom_ai.id"), nullable=True)
    sender = db.Column(db.String(20), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Friendship(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    requester_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    status = db.Column(db.String(20), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    requester = db.relationship("User", foreign_keys=[requester_id])
    receiver = db.relationship("User", foreign_keys=[receiver_id])

class BlockedUser(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    blocker_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    blocked_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

class Page(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50), default="Video Creator")
    about = db.Column(db.String(250), nullable=False)
    badge_color = db.Column(db.String(20), default="#1877f2")
    is_verified = db.Column(db.Boolean, default=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    followers = db.relationship("PageFollow", backref="page", cascade="all, delete-orphan")

class PageFollow(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    page_id = db.Column(db.Integer, db.ForeignKey("page.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

class Story(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    caption = db.Column(db.String(180), nullable=False)
    bg_color = db.Column(db.String(20), default="#1877f2")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="stories")

class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    page_id = db.Column(db.Integer, db.ForeignKey("page.id"), nullable=True)
    location = db.Column(db.String(80), default="Monrovia, Liberia")
    privacy = db.Column(db.String(20), default="Public")
    content = db.Column(db.Text, nullable=False)
    tags = db.Column(db.String(150), default="liberia, community")
    image_data = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.String(400), nullable=True)
    video_data = db.Column(db.Text, nullable=True)
    video_url = db.Column(db.String(400), nullable=True)
    views = db.Column(db.Integer, default=1)
    shares = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="posts")
    page = db.relationship("Page", backref="posts")
    reactions = db.relationship("PostReaction", backref="post", cascade="all, delete-orphan")
    comments = db.relationship("PostComment", backref="post", cascade="all, delete-orphan")

class SavedPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False)
    post = db.relationship("Post")

class PostReaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    emoji = db.Column(db.String(10), default="👍")

class PostComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    body = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User")

class MarketItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    currency = db.Column(db.String(10), default="USD")
    price = db.Column(db.Float, nullable=False)
    area = db.Column(db.String(80), default="Sinkor, Monrovia")
    category = db.Column(db.String(40), default="Phones & Tech")
    description = db.Column(db.String(300), nullable=False)
    image_data = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.String(400), nullable=True)
    is_featured = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    seller = db.relationship("User", backref="market_items")

class StudyNote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    subject = db.Column(db.String(60), nullable=False)
    title = db.Column(db.String(140), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class SharedChatPref(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    low_id = db.Column(db.Integer, nullable=False)
    high_id = db.Column(db.Integer, nullable=False)
    wallpaper = db.Column(db.String(40), default="default")
    custom_wallpaper_data = db.Column(db.Text, nullable=True)
    disappear_seconds = db.Column(db.Integer, default=0)

class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    body = db.Column(db.Text, nullable=True)
    image_data = db.Column(db.Text, nullable=True)
    video_data = db.Column(db.Text, nullable=True)
    audio_data = db.Column(db.Text, nullable=True)
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_for_sender = db.Column(db.Boolean, default=False)
    deleted_for_receiver = db.Column(db.Boolean, default=False)
    deleted_for_everyone = db.Column(db.Boolean, default=False)
    expires_at = db.Column(db.DateTime, nullable=True)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    sender = db.relationship("User", foreign_keys=[sender_id])
    receiver = db.relationship("User", foreign_keys=[receiver_id])

class WebRTCSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    caller_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    callee_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    call_type = db.Column(db.String(20), default="audio")
    status = db.Column(db.String(20), default="ringing")
    offer_sdp = db.Column(db.Text, nullable=True)
    answer_sdp = db.Column(db.Text, nullable=True)
    caller_ice = db.Column(db.Text, default="[]")
    callee_ice = db.Column(db.Text, default="[]")
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    text = db.Column(db.String(220), nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# ==================== WASSCE QUESTION BANK ====================
WASSCE_MCQ_BANK = [
    {"subject": "Physics", "q": "What is the SI unit of Force?", "a": "Joule", "b": "Newton", "c": "Watt", "d": "Pascal", "ans": "B"},
    {"subject": "Physics", "q": "Which of the following is a vector quantity?", "a": "Speed", "b": "Mass", "c": "Velocity", "d": "Temperature", "ans": "C"},
    {"subject": "Physics", "q": "The rate of change of displacement with time is called:", "a": "Acceleration", "b": "Velocity", "c": "Momentum", "d": "Impulse", "ans": "B"},
    {"subject": "Physics", "q": "Which instrument is used to measure electric current?", "a": "Voltmeter", "b": "Ohmmeter", "c": "Ammeter", "d": "Barometer", "ans": "C"},
    {"subject": "Biology", "q": "Which organelle is known as the powerhouse of the cell?", "a": "Nucleus", "b": "Ribosome", "c": "Mitochondria", "d": "Golgi body", "ans": "C"},
    {"subject": "Biology", "q": "Photosynthesis takes place mainly in which part of a green leaf?", "a": "Chloroplast", "b": "Xylem", "c": "Phloem", "d": "Cuticle", "ans": "A"},
    {"subject": "Biology", "q": "Which blood cells are responsible for fighting infections?", "a": "Red blood cells", "b": "White blood cells", "c": "Platelets", "d": "Plasma", "ans": "B"},
    {"subject": "Chemistry", "q": "What is the chemical symbol for Sodium?", "a": "So", "b": "Sd", "c": "Na", "d": "Sn", "ans": "C"},
    {"subject": "Chemistry", "q": "A solution with a pH value of 2 is strongly:", "a": "Alkaline", "b": "Neutral", "c": "Acidic", "d": "Saturated", "ans": "C"},
    {"subject": "Economics", "q": "Which institution regulates monetary policy in Liberia?", "a": "Central Bank of Liberia (CBL)", "b": "Ecobank Liberia", "c": "LBDI", "d": "Ministry of Finance", "ans": "A"},
    {"subject": "Economics", "q": "When demand exceeds supply at the current price, there is:", "a": "Surplus", "b": "Equilibrium", "c": "Scarcity / Shortage", "d": "Deflation", "ans": "C"},
    {"subject": "Mathematics", "q": "Solve for x: 3x - 7 = 14", "a": "5", "b": "7", "c": "21", "d": "3", "ans": "B"},
    {"subject": "Mathematics", "q": "What is the value of 2^4 + 3^2?", "a": "14", "b": "25", "c": "17", "d": "32", "ans": "B"},
    {"subject": "English", "q": "Choose the word nearest in meaning to 'DILIGENT':", "a": "Lazy", "b": "Hardworking", "c": "Careless", "d": "Proud", "ans": "B"},
    {"subject": "Government", "q": "In which year did Liberia declare its independence?", "a": "1822", "b": "1847", "c": "1944", "d": "1980", "ans": "B"},
]

WASSCE_ESSAY_BANK = [
    {
        "subject": "Economics",
        "prompt": "Define Inflation and explain THREE (3) causes of inflation in a developing economy like Liberia.",
        "marks": 15,
        "keywords": ["price", "rise", "money", "supply", "demand", "import", "cost"]
    },
    {
        "subject": "Biology",
        "prompt": "State THREE (3) differences between a plant cell and an animal cell, and explain the function of the chloroplast.",
        "marks": 15,
        "keywords": ["cell wall", "chloroplast", "vacuole", "photosynthesis", "chlorophyll", "sunlight"]
    },
    {
        "subject": "Physics",
        "prompt": "State Newton's Three Laws of Motion and give ONE (1) practical everyday example of the First Law.",
        "marks": 15,
        "keywords": ["rest", "motion", "force", "mass", "acceleration", "action", "reaction", "inertia"]
    },
    {
        "subject": "Government / Civic",
        "prompt": "Explain FOUR (4) duties and responsibilities of a good citizen in promoting peace and national development.",
        "marks": 15,
        "keywords": ["tax", "law", "vote", "peace", "community", "protect", "rights"]
    },
    {
        "subject": "English Language",
        "prompt": "Write a formal letter (at least 4 sentences) to your Principal suggesting TWO ways to improve science and computer learning in your school.",
        "marks": 15,
        "keywords": ["principal", "laboratory", "computer", "students", "improve", "sincerely"]
    },
]

# ==================== AI ENGINE (GEMINI + SMART LOCAL FALLBACK) ====================
def _local_smart_reply(prompt_text, bot_name="Blue AI", persona=None):
    cleaned = prompt_text.strip()
    low = cleaned.lower()
    is_custom = bool(persona and bot_name != "Blue AI")
    persona_note = f" ({persona.strip()})" if is_custom else ""

    math_match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([\+\-\*\/])\s*([0-9]+(?:\.[0-9]+)?)\s*", cleaned)
    if math_match:
        a_val = float(math_match.group(1))
        op = math_match.group(2)
        b_val = float(math_match.group(3))
        if op == "+":
            res = a_val + b_val
        elif op == "-":
            res = a_val - b_val
        elif op == "*":
            res = a_val * b_val
        else:
            res = a_val / b_val if b_val != 0 else "undefined (cannot divide by zero)"
        if isinstance(res, float) and res.is_integer():
            res = int(res)
        return f"{cleaned} = {res}"

    if low in {"hi", "hey", "hello", "yo", "sup", "wassup"}:
        if is_custom:
            return f"Hey! {bot_name} here{persona_note}. What are we working on?"
        return "Hey! I'm Blue AI. Ask me anything—creative ideas, study help, quick math, or general chat."

    if any(low.startswith(g) for g in ["good morning", "good afternoon", "good evening"]):
        return f"{cleaned.title()}! I'm {bot_name}. How can I help you?"

    if low in {"yeah", "yes", "yep", "ok", "okay", "sure", "cool", "bet"}:
        if is_custom:
            return f"Got it — {bot_name} is ready{persona_note}. What question or topic do you want to tackle?"
        return "Got it. Tell me what topic, question, or idea you want to work on."

    if "let's talk" in low or "lets talk" in low or "talk to me" in low:
        return "I'm here. What do you want to talk about—coding, WASSCE subjects, ideas, or something else?"

    if is_custom:
        return f"{bot_name}{persona_note}: On '{cleaned}', here is a direct answer—what specific detail or example do you want next?"

    return f"On '{cleaned}': let's break it down clearly. What specific angle or answer do you need?"
    # Strip raw asterisks if generated
def ask_ai_engine(prompt_text, bot_name="Blue AI", persona=None, image_path=None, image_mime=None):
    clean_prompt = (prompt_text or "").strip()
    if not clean_prompt and not image_path:
        return f"{bot_name} here—type a message or share a picture and I'll reply."
    if not clean_prompt and image_path:
        clean_prompt = "Please look at this picture and help me with what is in it."

    system_instruction = persona or (
        f"You are {bot_name}, a fast, helpful assistant inside Blue Lite. "
        "Keep answers clear, direct, and concise unless asked for a long explanation."
    )

    if not GEMINI_API_KEY:
        return _local_smart_reply(clean_prompt, bot_name=bot_name, persona=persona)

    parts = [{"text": clean_prompt}]
    if image_path and os.path.exists(image_path):
        try:
            with open(image_path, "rb") as _img_f:
                img_b64 = base64.b64encode(_img_f.read()).decode("ascii")
            mime = image_mime or "image/jpeg"
            parts.append({"inline_data": {"mime_type": mime, "data": img_b64}})
        except Exception as _img_err:
            print(f"[BlueAI] image read warning: {_img_err}", flush=True)

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    ]
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 420}
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY
    }

    import time
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    candidates = data.get("candidates") or []
                    if candidates:
                        c_parts = (candidates[0].get("content") or {}).get("parts") or []
                        text_out = "".join(pt.get("text", "") for pt in c_parts).strip()
                        if text_out:
                            print(f"[BlueAI] reply via {model} ({len(text_out)} chars)", flush=True)
                            return text_out
                    print(f"[BlueAI] empty candidates from {model}: {str(data)[:250]}", flush=True)
                    break
            except urllib.error.HTTPError as e:
                err_body = ""
                try:
                    err_body = e.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                print(f"[BlueAI] HTTPError {e.code} on {model} (try {attempt + 1}): {err_body}", flush=True)
                if e.code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(0.6)
                    continue
                break
            except Exception as exc:
                print(f"[BlueAI] error on {model} (try {attempt + 1}): {type(exc).__name__}: {exc}", flush=True)
                if attempt == 0:
                    time.sleep(0.6)
                    continue
                break

    print("[BlueAI] falling back to local reply", flush=True)
    return _local_smart_reply(clean_prompt, bot_name=bot_name, persona=persona)

# ==================== FILE & MEDIA HELPERS ====================
def _persist_in_db():
    return bool(os.environ.get("DATABASE_URL"))

def _guess_mime(filename_hint="", default_ext=".bin", provided_mime=None):
    if provided_mime and "/" in provided_mime:
        return provided_mime.split(";")[0].strip().lower()
    ext = os.path.splitext(secure_filename(filename_hint or ""))[1].lower() or (default_ext or ".bin").lower()
    mime_map = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".gif": "image/gif",
        ".webm": "audio/webm", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
        ".mp3": "audio/mpeg", ".wav": "audio/wav",
        ".mp4": "video/mp4", ".mov": "video/quicktime",
    }
    return mime_map.get(ext, "application/octet-stream")

def _save_bytes_to_upload(raw_bytes, filename_hint="", default_ext=".bin", provided_mime=None):
    if not raw_bytes:
        return None
    mime = _guess_mime(filename_hint, default_ext, provided_mime)
    # Persist images and audio clips in PostgreSQL when DATABASE_URL is set so they survive Render restarts.
    if _persist_in_db() and (mime.startswith("image/") or mime.startswith("audio/")) and len(raw_bytes) <= 2_500_000:
        return f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    safe_name = secure_filename(filename_hint or "")
    _, ext = os.path.splitext(safe_name)
    if not ext:
        ext = default_ext
    fname = f"{uuid.uuid4().hex}{ext.lower()}"
    full_path = os.path.join(UPLOAD_DIR, fname)
    with open(full_path, "wb") as f:
        f.write(raw_bytes)
    return f"/static/uploads/{fname}"

def save_uploaded_file(file_storage, default_ext=".bin"):
    if not file_storage or not file_storage.filename:
        return None
    raw = file_storage.read()
    if not raw:
        return None
    return _save_bytes_to_upload(
        raw,
        file_storage.filename,
        default_ext=default_ext,
        provided_mime=getattr(file_storage, "mimetype", None),
    )

def save_data_url_media(data_url):
    if not data_url:
        return None
    if not data_url.startswith("data:"):
        return data_url
    try:
        header, b64_part = data_url.split(",", 1)
        mime = header.split(";")[0].replace("data:", "").strip().lower()
        ext_map = {
            "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
            "image/webp": ".webp", "image/gif": ".gif", "video/mp4": ".mp4",
            "video/webm": ".webm", "video/quicktime": ".mov", "audio/webm": ".webm",
            "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/mpeg": ".mp3",
        }
        ext = ext_map.get(mime, ".bin")
        raw = base64.b64decode(b64_part)
        if _persist_in_db() and (mime.startswith("image/") or mime.startswith("audio/")) and len(raw) <= 2_500_000:
            return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        return _save_bytes_to_upload(raw, f"media{ext}", default_ext=ext, provided_mime=mime)
    except Exception:
        return None

def time_ago(dt):
    secs = int((datetime.utcnow() - dt).total_seconds())
    if secs < 60:
        return "Just now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"

def dual_price(currency, price):
    if currency == "USD":
        return f"${price:,.2f} USD (≈ L${price * LRD_RATE:,.0f})"
    return f"L${price:,.0f} LRD (≈ ${price / LRD_RATE:,.2f})"

def is_online(u):
    if not u.show_active_status or not u.last_seen:
        return False
    return (datetime.utcnow() - u.last_seen).total_seconds() < 600

app.jinja_env.globals.update(time_ago=time_ago, dual_price=dual_price, is_online=is_online)

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    u = db.session.get(User, uid)
    if u:
        u.last_seen = datetime.utcnow()
        db.session.commit()
    return u

def notify(user_id, text):
    if not user_id or not text:
        return
    clean_text = " ".join(str(text).split())[:220]
    db.session.add(Notification(user_id=user_id, text=clean_text))

def friend_ids_for(user_id):
    rows = Friendship.query.filter(
        ((Friendship.requester_id == user_id) | (Friendship.receiver_id == user_id)) &
        (Friendship.status == "accepted")
    ).all()
    return {r.receiver_id if r.requester_id == user_id else r.requester_id for r in rows}

def purge_expired_messages():
    # Messages are permanent: clear any legacy expires_at timestamps without deleting messages.
    ChatMessage.query.filter(ChatMessage.expires_at.isnot(None)).update({"expires_at": None}, synchronize_session=False)
    db.session.commit()

def get_or_create_shared_pref(u1_id, u2_id):
    low_id, high_id = min(u1_id, u2_id), max(u1_id, u2_id)
    pref = SharedChatPref.query.filter_by(low_id=low_id, high_id=high_id).first()
    if not pref:
        pref = SharedChatPref(low_id=low_id, high_id=high_id, wallpaper="default", disappear_seconds=0)
        db.session.add(pref)
        db.session.commit()
    return pref

def seed_data():
    # Remove legacy demo accounts and their seeded sample content if present
    demo_usernames = ["icee", "martha", "kwame", "sarah"]
    demo_users = User.query.filter(User.username.in_(demo_usernames)).all()
    if demo_users:
        demo_ids = [u.id for u in demo_users]
        demo_pages = Page.query.filter(Page.owner_id.in_(demo_ids)).all()
        demo_page_ids = [pg.id for pg in demo_pages]
        Post.query.filter(Post.user_id.in_(demo_ids)).delete(synchronize_session=False)
        if demo_page_ids:
            Post.query.filter(Post.page_id.in_(demo_page_ids)).delete(synchronize_session=False)
            Page.query.filter(Page.id.in_(demo_page_ids)).delete(synchronize_session=False)
        Story.query.filter(Story.user_id.in_(demo_ids)).delete(synchronize_session=False)
        MarketItem.query.filter(MarketItem.seller_id.in_(demo_ids)).delete(synchronize_session=False)
        StudyNote.query.filter(StudyNote.author_id.in_(demo_ids)).delete(synchronize_session=False)
        AIChatMessage.query.filter(AIChatMessage.user_id.in_(demo_ids)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(demo_ids)).delete(synchronize_session=False)
        db.session.commit()
    return

# ==================== PWA MANIFEST & SERVICE WORKER ====================
@app.route("/manifest.json")
def manifest():
    return jsonify({
        "name": "Blue Lite",
        "short_name": "Blue Lite",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#1877f2",
        "icons": [{"src": "https://cdn-icons-png.flaticon.com/512/5968/5968764.png", "sizes": "512x512", "type": "image/png"}]
    })

@app.route("/sw.js")
def service_worker():
    js = """
    self.addEventListener('install', e => { self.skipWaiting(); });
    self.addEventListener('activate', e => { clients.claim(); });
    self.addEventListener('fetch', e => { e.respondWith(fetch(e.request).catch(() => caches.match(e.request))); });
    """
    return app.response_class(js, mimetype="application/javascript")

# ==================== BASE LAYOUT ====================
LAYOUT = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <meta name="theme-color" content="#1877f2" />
  <link rel="manifest" href="/manifest.json" />
  <title>Blue Lite</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet" />
  <link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css" rel="stylesheet" />
  <style>
    :root { --blue: #1877f2; --bg: #f0f2f5; --card: #ffffff; --text: #0f172a; --muted: #64748b; --border: #e5e7eb; }
    body.dark-mode { --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; --border: #334155; }
    body { background: #dbeafe; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; color: var(--text); }
    body.dark-mode { background: #020617; }
    .app-shell {
      max-width: 480px; min-height: 100vh; margin: 0 auto; background: var(--bg);
      position: relative; padding-bottom: 82px; box-shadow: 0 0 30px rgba(15, 23, 42, 0.16);
    }
    .app-shell .bg-white { background-color: var(--card) !important; color: var(--text); }
    .app-shell .text-muted { color: var(--muted) !important; }
    .app-shell .border-bottom, .app-shell .border-top { border-color: var(--border) !important; }
    .top-bar {
      position: sticky; top: 0; z-index: 1020; background: var(--card); padding: 9px 12px;
      border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between;
    }
    .brand-logo {
      font-weight: 800; font-size: 1.38rem; color: var(--blue); letter-spacing: -0.5px;
      text-decoration: none; display: flex; align-items: center; gap: 6px;
    }
    .brand-bolt {
      background: var(--blue); color: #fff; font-size: 0.72rem; width: 22px; height: 22px;
      border-radius: 7px; display: inline-flex; align-items: center; justify-content: center;
    }
    .avatar-circle {
      width: 36px; height: 36px; border-radius: 50%; color: #fff; font-weight: 700;
      display: inline-flex; align-items: center; justify-content: center; font-size: 0.9rem;
      text-decoration: none; flex-shrink: 0; overflow: hidden; position: relative;
    }
    .avatar-circle img { width: 100%; height: 100%; object-fit: cover; }
    .online-dot {
      position: absolute; bottom: 0; right: 0; width: 10px; height: 10px;
      background: #22c55e; border: 2px solid var(--card); border-radius: 50%;
    }
    .icon-btn {
      width: 34px; height: 34px; border-radius: 50%; background: rgba(100,116,139,0.12); border: none;
      color: var(--text); display: inline-flex; align-items: center; justify-content: center; position: relative;
    }
    .stories-row {
      background: var(--card); padding: 10px; display: flex; gap: 11px; overflow-x: auto;
      border-bottom: 1px solid var(--border); scrollbar-width: none;
    }
    .stories-row::-webkit-scrollbar { display: none; }
    .story-item { text-align: center; min-width: 64px; cursor: pointer; }
    .story-ring {
      width: 56px; height: 56px; border-radius: 50%; padding: 2.5px; border: 2.5px solid var(--blue);
      margin: 0 auto 4px; position: relative; display: flex; align-items: center; justify-content: center;
    }
    .story-inner {
      width: 100%; height: 100%; border-radius: 50%; color: #fff; font-weight: 700;
      display: flex; align-items: center; justify-content: center; font-size: 1rem; overflow: hidden;
    }
    .story-inner img { width: 100%; height: 100%; object-fit: cover; }
    .story-plus {
      position: absolute; bottom: -2px; right: -2px; width: 19px; height: 19px; border-radius: 50%;
      background: var(--blue); color: #fff; border: 2px solid var(--card); font-size: 0.68rem;
      display: flex; align-items: center; justify-content: center;
    }
    .feed-card {
      background: var(--card); border-radius: 14px; margin: 10px 10px 0; padding: 13px;
      box-shadow: 0 1px 3px rgba(0,0,0,0.06);
    }
    .post-media { width: 100%; max-height: 310px; object-fit: cover; border-radius: 10px; margin-top: 8px; background: #000; cursor: pointer; }
    .react-pill {
      border: 1px solid var(--border); background: rgba(100,116,139,0.08); border-radius: 20px; padding: 3px 8px;
      font-size: 0.82rem; text-decoration: none; color: var(--text);
    }
    .react-pill.active { background: #dbeafe; border-color: var(--blue); color: #0f172a; font-weight: 700; }
    .fab-ai {
      position: fixed; bottom: 80px; right: calc(50% - 222px); width: 54px; height: 54px;
      border-radius: 50%; background: linear-gradient(135deg, #1877f2, #7c3aed); color: #fff; border: 2px solid #fff;
      box-shadow: 0 6px 18px rgba(124, 58, 237, 0.45); font-size: 1.2rem; z-index: 1030;
      display: flex; align-items: center; justify-content: center; text-decoration: none;
    }
    @media (max-width: 480px) { .fab-ai { right: 16px; } }
    .bottom-nav {
      position: fixed; bottom: 0; left: 50%; transform: translateX(-50%); width: 100%; max-width: 480px;
      background: var(--card); border-top: 1px solid var(--border); display: flex; justify-content: space-around;
      padding: 7px 0 9px; z-index: 1025;
    }
    .nav-tab {
      text-decoration: none; color: var(--muted); font-size: 0.72rem; font-weight: 600;
      display: flex; flex-direction: column; align-items: center; gap: 2px; position: relative;
    }
    .nav-tab i { font-size: 1.15rem; }
    .nav-tab.active { color: var(--blue); }
    .badge-dot {
      position: absolute; top: -3px; right: -2px; background: #ef4444; color: #fff;
      font-size: 0.6rem; padding: 1px 5px; border-radius: 10px;
    }
  </style>
</head>
<body class="{{ 'dark-mode' if dark_mode else '' }}">
<div class="app-shell">
  {% if user and not hide_chrome %}
  <div class="top-bar">
    <a href="{{ url_for('home') }}" class="brand-logo">
      Blue Lite <span class="brand-bolt"><i class="fas fa-bolt"></i></span>
    </a>
    <div class="d-flex align-items-center gap-1">
      <a href="{{ url_for('toggle_data_saver') }}" class="btn btn-sm {{ 'btn-warning' if data_saver else 'btn-light' }} rounded-pill px-2 py-1" style="font-size:0.68rem;">
        <i class="fas fa-wifi"></i> {{ 'Saver ON' if data_saver else 'Lite' }}
      </a>
      <button class="icon-btn" data-bs-toggle="modal" data-bs-target="#searchModal" title="Search">
        <i class="fas fa-search"></i>
      </button>
      <a href="{{ url_for('friends_page') }}" class="icon-btn text-decoration-none" title="Friends & Global People">
        <i class="fas fa-user-friends"></i>
        {% if req_count > 0 %}<span class="badge-dot">{{ req_count }}</span>{% endif %}
      </a>
      <a href="{{ url_for('notifications') }}" class="icon-btn text-decoration-none" title="Notifications">
        <i class="fas fa-bell"></i>
        {% if notif_count > 0 %}<span class="badge-dot">{{ notif_count }}</span>{% endif %}
      </a>
      <a href="{{ url_for('menu_page') }}" class="icon-btn text-decoration-none" title="Menu & Settings">
        <i class="fas fa-bars"></i>
      </a>
    </div>
  </div>
  {% endif %}

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      <div class="px-2 pt-2">
        {% for msg in messages %}
          <div class="alert alert-primary py-2 px-3 small mb-1 rounded-3">{{ msg }}</div>
        {% endfor %}
      </div>
    {% endif %}
  {% endwith %}

  {{ body|safe }}

  <div class="modal fade" id="photoViewerModal" tabindex="-1">
    <div class="modal-dialog modal-dialog-centered modal-lg">
      <div class="modal-content rounded-4 bg-dark text-white border-0">
        <div class="modal-header border-secondary py-2">
          <span class="small fw-semibold">Photo Preview</span>
          <div class="d-flex align-items-center gap-2">
            <a id="viewerDownloadBtn" href="#" download="bluelite-photo.jpg" class="btn btn-sm btn-primary rounded-pill">
              <i class="fas fa-download me-1"></i> Download
            </a>
            <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button>
          </div>
        </div>
        <div class="modal-body text-center p-2">
          <img id="viewerImg" src="" class="img-fluid rounded-3" style="max-height: 75vh; object-fit: contain;" alt="Full preview" />
        </div>
      </div>
    </div>
  </div>

  {% if user and not hide_chrome %}
  <a href="{{ url_for('ai_chat', bot_id=0) }}" class="fab-ai" title="Ask Blue AI">
    <i class="fas fa-wand-magic-sparkles"></i>
  </a>

  <nav class="bottom-nav">
    <a href="{{ url_for('home') }}" class="nav-tab {{ 'active' if tab == 'home' else '' }}">
      <i class="fas fa-home"></i><span>Home</span>
    </a>
    <a href="{{ url_for('chat_list') }}" class="nav-tab {{ 'active' if tab == 'chat' else '' }}">
      <i class="fas fa-comment-alt"></i><span>Chat</span>
      {% if distinct_chat_senders > 0 %}<span class="badge-dot">{{ distinct_chat_senders }}</span>{% endif %}
    </a>
    <a href="{{ url_for('market') }}" class="nav-tab {{ 'active' if tab == 'market' else '' }}">
      <i class="fas fa-store"></i><span>Market</span>
    </a>
    <a href="{{ url_for('learn') }}" class="nav-tab {{ 'active' if tab == 'learn' else '' }}">
      <i class="fas fa-book-open"></i><span>Learn</span>
    </a>
    <a href="{{ url_for('menu_page') }}" class="nav-tab {{ 'active' if tab == 'menu' else '' }}">
      <i class="fas fa-bars"></i><span>Menu</span>
    </a>
  </nav>

  <div class="modal fade" id="searchModal" tabindex="-1">
    <div class="modal-dialog modal-dialog-centered">
      <div class="modal-content rounded-4">
        <div class="modal-header border-0 pb-0">
          <h6 class="modal-title fw-bold">Search Blue Lite</h6>
          <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
        </div>
        <div class="modal-body">
          <form action="{{ url_for('search') }}" method="get">
            <div class="input-group">
              <input type="text" name="q" class="form-control" placeholder="Search people, videos, channels, market..." required />
              <button class="btn btn-primary" type="submit"><i class="fas fa-search"></i></button>
            </div>
          </form>
        </div>
      </div>
    </div>
  </div>
  {% endif %}
</div>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script>
  if ('serviceWorker' in navigator) { navigator.serviceWorker.register('/sw.js').catch(()=>{}); }
  function openPhotoViewer(src, filename) {
    if (!src) return;
    const img = document.getElementById('viewerImg');
    const dl = document.getElementById('viewerDownloadBtn');
    img.src = src;
    dl.href = src;
    dl.download = filename || 'bluelite-photo.jpg';
    new bootstrap.Modal(document.getElementById('photoViewerModal')).show();
  }

  (function() {
    function updateChatBadge(count) {
      const chatLink = document.querySelector('a.nav-tab[href*="/chat"]');
      if (!chatLink) return;
      let dot = chatLink.querySelector('.badge-dot');
      if (count > 0) {
        if (!dot) {
          dot = document.createElement('span');
          dot.className = 'badge-dot';
          chatLink.appendChild(dot);
        }
        dot.textContent = String(count);
      } else if (dot) {
        dot.remove();
      }
    }

    let ringTimer = null;
    let ringAudioCtx = null;
    let activeIncomingSessionId = null;

    function playRingTonePulse() {
      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        if (!ringAudioCtx) ringAudioCtx = new AudioCtx();
        if (ringAudioCtx.state === 'suspended') ringAudioCtx.resume().catch(()=>{});
        const now = ringAudioCtx.currentTime;
        [0, 0.25].forEach((offset) => {
          const osc = ringAudioCtx.createOscillator();
          const gain = ringAudioCtx.createGain();
          osc.type = 'sine';
          osc.frequency.setValueAtTime(880, now + offset);
          osc.frequency.setValueAtTime(1046.5, now + offset + 0.1);
          gain.gain.setValueAtTime(0.08, now + offset);
          gain.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.2);
          osc.connect(gain);
          gain.connect(ringAudioCtx.destination);
          osc.start(now + offset);
          osc.stop(now + offset + 0.21);
        });
      } catch (e) {}
    }

    function startRingingLoop() {
      if (ringTimer) return;
      playRingTonePulse();
      ringTimer = setInterval(playRingTonePulse, 1800);
    }

    function stopRingingLoop() {
      if (ringTimer) {
        clearInterval(ringTimer);
        ringTimer = null;
      }
      const banner = document.getElementById('globalIncomingCallBanner');
      if (banner) banner.remove();
      activeIncomingSessionId = null;
    }

    function showIncomingCallBanner(inc) {
      if (!inc || !inc.session_id) return;
      if (document.getElementById('rtcCallModal')) return;
      if (activeIncomingSessionId === inc.session_id && document.getElementById('globalIncomingCallBanner')) return;
      activeIncomingSessionId = inc.session_id;
      let banner = document.getElementById('globalIncomingCallBanner');
      if (!banner) {
        banner = document.createElement('div');
        banner.id = 'globalIncomingCallBanner';
        banner.style.cssText = 'position:fixed;top:12px;left:12px;right:12px;z-index:2000;background:#0f172a;color:#fff;padding:12px 14px;border-radius:14px;box-shadow:0 8px 24px rgba(0,0,0,0.35);display:flex;align-items:center;justify-content:space-between;gap:10px;';
        document.body.appendChild(banner);
      }
      const labelType = inc.call_type === 'video' ? 'Incoming Video Call' : 'Incoming Voice Call';
      banner.innerHTML = `
        <div>
          <div style="font-weight:700;font-size:0.95rem;">📞 ${inc.caller_name}</div>
          <div style="font-size:0.8rem;opacity:0.85;">${labelType}</div>
        </div>
        <div style="display:flex;gap:8px;">
          <button type="button" id="acceptIncomingRingBtn" class="btn btn-sm btn-success fw-bold px-3">Answer</button>
          <button type="button" id="declineIncomingRingBtn" class="btn btn-sm btn-danger fw-bold px-2">Decline</button>
        </div>
      `;
      document.getElementById('acceptIncomingRingBtn').onclick = () => {
        const sid = inc.session_id;
        const cid = inc.caller_id;
        stopRingingLoop();
        window.location.href = `/chat/${cid}?answer_session=${sid}`;
      };
      document.getElementById('declineIncomingRingBtn').onclick = async () => {
        const sid = inc.session_id;
        stopRingingLoop();
        await fetch(`/api/webrtc/${sid}/end`, {method: 'POST'}).catch(()=>{});
      };
      startRingingLoop();
    }

    async function pollIncomingCalls() {
      try {
        const res = await fetch('/api/webrtc/incoming', { credentials: 'same-origin', cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        if (data && data.incoming) {
          showIncomingCallBanner(data.incoming);
        } else {
          stopRingingLoop();
        }
      } catch (e) {}
    }

    async function pollUnread() {
      try {
        const res = await fetch('/api/chat-unread', { credentials: 'same-origin', cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        if (data && data.ok) {
          updateChatBadge(Number(data.unread_senders || 0));
        }
      } catch (e) {}
      pollIncomingCalls();
    }

    pollIncomingCalls();

    setInterval(pollUnread, 3500);
    document.addEventListener('visibilitychange', function() {
      if (!document.hidden) pollUnread();
    });
  })();
</script>
</body>
</html>
"""

@app.route("/api/chat-unread")
def api_chat_unread():
    purge_expired_messages()
    u = current_user()
    if not u:
        return jsonify({"ok": False, "unread_senders": 0, "unread_messages": 0}), 401
    unread_rows = db.session.query(ChatMessage.sender_id).filter_by(
        receiver_id=u.id, is_read=False
    ).distinct().all()
    unread_msgs = ChatMessage.query.filter_by(receiver_id=u.id, is_read=False).count()
    return jsonify({
        "ok": True,
        "unread_senders": len(unread_rows),
        "unread_messages": unread_msgs
    })

@app.route("/download/blue-lite.apk")
def download_blue_lite_apk():
    apk_path = Path(app.root_path) / "static" / "downloads" / "blue-lite.apk"
    if apk_path.exists() and apk_path.stat().st_size > 0:
        return send_file(str(apk_path), as_attachment=True, download_name="blue-lite.apk", mimetype="application/vnd.android.package-archive")
    return redirect(url_for("apk_page"))

@app.route("/apk")
def apk_page():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    apk_path = Path(app.root_path) / "static" / "downloads" / "blue-lite.apk"
    apk_ready = apk_path.exists() and apk_path.stat().st_size > 0
    body = render_template_string("""
    <div class="p-3">
      <div class="bg-white rounded-4 p-3 shadow-sm mb-3">
        <h5 class="fw-bold mb-1"><i class="fab fa-android text-success me-1"></i> Blue Lite Android App (.APK)</h5>
        <p class="small text-secondary mb-3">
          Install Blue Lite as a Progressive Web App right from your mobile browser, or download the compiled Android <code>.apk</code> package once built on your server.
        </p>
        <div class="mb-3">
          <label class="form-label small fw-bold mb-1">Direct APK Link</label>
          <div class="input-group input-group-sm">
            <input type="text" id="apkLinkInput" class="form-control" readonly value="{{ apk_url }}" />
            <button type="button" class="btn btn-outline-primary" onclick="copyApkLink()">Copy Link</button>
          </div>
        </div>
        {% if apk_ready %}
          <a href="{{ url_for('download_blue_lite_apk') }}" class="btn btn-success rounded-pill px-4 mb-2">
            <i class="fas fa-download me-1"></i> Download blue-lite.apk
          </a>
        {% else %}
          <div class="alert alert-info small rounded-3 mb-2">
            <strong>APK not compiled yet:</strong> Run <code>./build_apk.sh</code> in <code>~/blue-lite</code> once Android SDK tools (<code>aapt2</code>, <code>d8</code>, <code>apksigner</code>, and <code>android.jar</code>) are installed on your Kali machine. Meanwhile, use <strong>Add to Home Screen / Install App</strong> in your browser for full app mode.
          </div>
        {% endif %}
        <div class="small text-muted mt-2">
          Android source wrapper prepared at <code>~/blue-lite/android_app</code>.
        </div>
      </div>
    </div>
    """, apk_ready=apk_ready)
    return render_page(body, tab="menu")

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

def _session_signer():
    return URLSafeTimedSerializer(app.secret_key, salt="bluelite-ota-session")

def make_restore_token(user_id):
    return _session_signer().dumps({"uid": int(user_id)})

def verify_restore_token(token, max_age_seconds=3650 * 86400):
    try:
        data = _session_signer().loads(token, max_age=max_age_seconds)
        uid = data.get("uid")
        return int(uid) if uid is not None else None
    except (BadSignature, SignatureExpired, Exception):
        return None

def render_page(body_html, tab="home", hide_chrome=False):
    purge_expired_messages()
    u = current_user()
    distinct_chat_senders = 0
    notif_count = 0
    req_count = 0
    users = []
    if u:
        unread_rows = db.session.query(ChatMessage.sender_id).filter_by(receiver_id=u.id, is_read=False).distinct().all()
        distinct_chat_senders = len(unread_rows)
        notif_count = Notification.query.filter_by(user_id=u.id, is_read=False).count()
        req_count = Friendship.query.filter_by(receiver_id=u.id, status="pending").count()
        users = User.query.order_by(User.full_name).all()
    ds = session.get("data_saver", False)
    dm = session.get("dark_mode", False)
    rendered_body = render_template_string(body_html, user=u, all_users=users, data_saver=ds, dark_mode=dm)
    rendered_body = rendered_body + '\n    <script>\n    (function() {\n      const KEY = "bluelite_session_token";\n      const setTok = (v) => { try { if (v) localStorage.setItem(KEY, v); else localStorage.removeItem(KEY); } catch (e) {} };\n      const params = new URLSearchParams(window.location.search);\n      if (params.get("_bl_clear") === "1") {\n        setTok(null);\n        params.delete("_bl_clear");\n        const clean = window.location.pathname + (params.toString() ? "?" + params.toString() : "");\n        window.history.replaceState({}, "", clean);\n      }\n      const fresh = params.get("_bl_tok");\n      if (fresh) {\n        setTok(fresh);\n        params.delete("_bl_tok");\n        const clean = window.location.pathname + (params.toString() ? "?" + params.toString() : "");\n        window.history.replaceState({}, "", clean);\n      }\n      if (window.location.pathname === "/login" && !window.__blRestoring) {\n        try {\n          const saved = localStorage.getItem(KEY);\n          if (saved) {\n            window.__blRestoring = true;\n            fetch("/api/restore-session", {\n              method: "POST",\n              headers: {"Content-Type": "application/json"},\n              body: JSON.stringify({token: saved})\n            })\n            .then(r => r.ok ? r.json() : r.json().catch(() => null))\n            .then(d => {\n              if (d && d.ok) window.location.replace("/");\n              else if (d && d.clear) setTok(null);\n            })\n            .catch(() => {});\n          }\n        } catch (e) {}\n      }\n    })();\n    </script>\n'
    rendered_body = rendered_body + '\n    <script>\n    (function() {\n      const STORAGE_KEY = "bluelite_saved_creds_v1";\n\n      function loadSaved() {\n        try {\n          const raw = localStorage.getItem(STORAGE_KEY);\n          const list = raw ? JSON.parse(raw) : [];\n          return Array.isArray(list) ? list : [];\n        } catch (e) {\n          return [];\n        }\n      }\n\n      function saveCred(identifier, password) {\n        if (!identifier || !password) return;\n        const cleanId = identifier.trim();\n        let list = loadSaved().filter(item => (item.identifier || "").toLowerCase() !== cleanId.toLowerCase());\n        list.unshift({ identifier: cleanId, password: password });\n        list = list.slice(0, 8);\n        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(list)); } catch (e) {}\n      }\n\n      function removeCred(identifier) {\n        const list = loadSaved().filter(item => (item.identifier || "").toLowerCase() !== (identifier || "").toLowerCase());\n        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(list)); } catch (e) {}\n        renderSavedBox();\n      }\n\n      function renderSavedBox() {\n        const container = document.getElementById("bl-saved-accounts-box");\n        if (!container) return;\n        const list = loadSaved();\n        if (!list.length) {\n          container.innerHTML = "";\n          return;\n        }\n        let html = "<div class=\'mt-3 pt-3 border-top\'><div class=\'small fw-semibold text-muted mb-2\'><i class=\'fas fa-key me-1 text-primary\'></i>Remembered Accounts on This Device</div><div class=\'d-flex flex-column gap-2\'>";\n        list.forEach((item, idx) => {\n          const safeId = String(item.identifier || "").replace(/</g, "<").replace(/>/g, ">");\n          html += `<div class="d-flex align-items-center justify-content-between bg-light rounded-3 px-3 py-2 border">\n            <button type="button" class="btn btn-link p-0 text-start text-decoration-none fw-semibold text-dark flex-grow-1 bl-fill-cred" data-idx="${idx}">${safeId}</button>\n            <button type="button" class="btn btn-sm text-danger p-0 ms-2 bl-del-cred" data-idx="${idx}" title="Forget"><i class="fas fa-times"></i></button>\n          </div>`;\n        });\n        html += "</div></div>";\n        container.innerHTML = html;\n\n        container.querySelectorAll(".bl-fill-cred").forEach(btn => {\n          btn.addEventListener("click", () => {\n            const idx = parseInt(btn.getAttribute("data-idx"), 10);\n            const entry = loadSaved()[idx];\n            if (!entry) return;\n            const form = container.closest("form") || document.querySelector("form");\n            if (!form) return;\n            const idInput = form.querySelector("input[name=\'identifier\'], input[name=\'username\'], input[name=\'phone\'], input[type=\'text\']");\n            const pwInput = form.querySelector("input[name=\'password\'], input[type=\'password\']");\n            if (idInput) idInput.value = entry.identifier;\n            if (pwInput) pwInput.value = entry.password;\n            if (idInput && pwInput) {\n              form.submit();\n            }\n          });\n        });\n\n        container.querySelectorAll(".bl-del-cred").forEach(btn => {\n          btn.addEventListener("click", () => {\n            const idx = parseInt(btn.getAttribute("data-idx"), 10);\n            const entry = loadSaved()[idx];\n            if (entry) removeCred(entry.identifier);\n          });\n        });\n      }\n\n      document.addEventListener("DOMContentLoaded", function() {\n        const path = window.location.pathname || "";\n        if (path.includes("/login") || path.includes("/add-account")) {\n          const form = document.querySelector("form");\n          if (form && !document.getElementById("bl-saved-accounts-box")) {\n            const box = document.createElement("div");\n            box.id = "bl-saved-accounts-box";\n            const submitBtn = form.querySelector("button[type=\'submit\']");\n            if (submitBtn && submitBtn.parentNode) {\n              submitBtn.parentNode.insertBefore(box, submitBtn.nextSibling);\n            } else {\n              form.appendChild(box);\n            }\n            renderSavedBox();\n          }\n          if (form) {\n            form.addEventListener("submit", function() {\n              const idInput = form.querySelector("input[name=\'identifier\'], input[name=\'username\'], input[name=\'phone\'], input[type=\'text\']");\n              const pwInput = form.querySelector("input[name=\'password\'], input[type=\'password\']");\n              if (idInput && pwInput && idInput.value.trim() && pwInput.value) {\n                saveCred(idInput.value.trim(), pwInput.value);\n              }\n            });\n          }\n        }\n      });\n    })();\n    </script>\n'
    return render_template_string(LAYOUT, body=rendered_body, user=u, tab=tab,
                                  distinct_chat_senders=distinct_chat_senders, notif_count=notif_count,
                                  req_count=req_count, all_users=users, data_saver=ds,
                                  dark_mode=dm, hide_chrome=hide_chrome)

# ==================== AUTH & ACCOUNT SWITCHING ====================
@app.route("/toggle-dark")
def toggle_dark():
    session["dark_mode"] = not session.get("dark_mode", False)
    return redirect(request.referrer or url_for("menu_page"))

@app.route("/data-saver")
def toggle_data_saver():
    session["data_saver"] = not session.get("data_saver", False)
    return redirect(request.referrer or url_for("home"))

@app.route("/switch-account/<int:uid>")
def switch_account(uid):
    target = db.session.get(User, uid)
    if target:
        session.permanent = True
        session["user_id"] = target.id
        flash(f"Switched account to {target.full_name}.")
        return redirect(url_for("home", _bl_tok=make_restore_token(target.id)))
    return redirect(url_for("home"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "register":
            first = request.form.get("first_name", "").strip()
            last = request.form.get("last_name", "").strip()
            full_name = f"{first} {last}".strip()
            phone = request.form.get("phone", "").strip()
            username = request.form.get("username", "").strip().lower() or first.lower() + str(int(datetime.utcnow().timestamp()))[-3:]
            birthday = request.form.get("birthday", "2004-05-15")
            gender = request.form.get("gender", "Not specified")
            city = request.form.get("city", "Monrovia, Liberia").strip()
            password = request.form.get("password", "")
            avatar = save_uploaded_file(request.files.get("avatar_photo"), default_ext=".jpg")

            if User.query.filter((User.username == username) | ((User.phone == phone) & (phone != ""))).first():
                flash("That mobile number or username is already registered.")
            else:
                new_u = User(full_name=full_name, username=username, phone=phone or None,
                             birthday=birthday, gender=gender, city=city,
                             password_hash=generate_password_hash(password),
                             avatar_data=avatar, blue_points=30)
                db.session.add(new_u)
                db.session.commit()
                session.permanent = True
                session["user_id"] = new_u.id
                flash(f"Welcome to Blue Lite, {first}! (+30 Free Blue Points)")
                return redirect(url_for("home"))
        else:
            identifier = request.form.get("identifier", "").strip().lower()
            password = request.form.get("password", "")
            u = User.query.filter((User.username == identifier) | (User.phone == identifier)).first()
            if u and check_password_hash(u.password_hash, password):
                session.permanent = True
                session["user_id"] = u.id
                return redirect(url_for("home", _bl_tok=make_restore_token(u.id)))
            flash("Incorrect mobile number/username or password.")

    body = """
    <div class="p-3 pt-4">
      <div class="text-center mb-4">
        <h1 class="fw-bolder text-primary mb-1" style="font-size:2.3rem; letter-spacing:-1px;">
          Blue Lite <i class="fas fa-bolt"></i>
        </h1>
        <p class="text-dark px-2">Connect globally, chat live, use Blue AI, watch videos, buy & sell, and prepare for WASSCE.</p>
      </div>
      <div class="bg-white rounded-4 shadow-sm p-3 mb-3">
        <form method="post">
          <input type="hidden" name="action" value="login" />
          <input type="text" name="identifier" class="form-control form-control-lg mb-2 fs-6" placeholder="Mobile number or username" required />
          <input type="password" name="password" class="form-control form-control-lg mb-3 fs-6" placeholder="Password" required />
          <button class="btn btn-primary btn-lg w-100 fw-bold fs-6 mb-2">Log In</button>
        </form>
        <div class="text-center">
          <button class="btn btn-success fw-bold px-4 py-2 rounded-3" data-bs-toggle="modal" data-bs-target="#signupModal">Create New Account</button>
        </div>
      </div>
    </div>

    <div class="modal fade" id="signupModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header pb-2">
            <div><h5 class="modal-title fw-bold mb-0">Sign Up</h5><small class="text-muted">Quick & easy • +30 Free Blue Points</small></div>
            <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
          </div>
          <div class="modal-body">
            <form method="post" enctype="multipart/form-data">
              <input type="hidden" name="action" value="register" />
              <div class="row g-2 mb-2">
                <div class="col-6"><input type="text" name="first_name" class="form-control" placeholder="First name" required /></div>
                <div class="col-6"><input type="text" name="last_name" class="form-control" placeholder="Surname" required /></div>
              </div>
              <input type="text" name="phone" class="form-control mb-2" placeholder="Mobile number (+231...)" required />
              <input type="text" name="username" class="form-control mb-2" placeholder="Choose username" required />
              <input type="password" name="password" class="form-control mb-2" placeholder="New password" required />
              <input type="text" name="city" class="form-control mb-2" value="Monrovia, Liberia" required />
              <label class="small text-muted fw-semibold">Date of birth</label>
              <input type="date" name="birthday" class="form-control mb-2" value="2004-05-15" required />
              <label class="small text-muted fw-semibold">Gender</label>
              <div class="row g-2 mb-2">
                <div class="col-4"><label class="border rounded p-2 w-100 small"><input type="radio" name="gender" value="Female" required> Female</label></div>
                <div class="col-4"><label class="border rounded p-2 w-100 small"><input type="radio" name="gender" value="Male"> Male</label></div>
                <div class="col-4"><label class="border rounded p-2 w-100 small"><input type="radio" name="gender" value="Custom"> Custom</label></div>
              </div>
              <label class="small text-muted fw-semibold">Profile Picture (Optional)</label>
              <input type="file" name="avatar_photo" accept="image/*" class="form-control form-control-sm mb-3" />
              <button class="btn btn-success w-100 fw-bold py-2">Sign Up</button>
            </form>
          </div>
        </div>
      </div>
    </div>
    """
    return render_page(body)


@app.route("/add-account", methods=["GET", "POST"])
def add_account():
    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip().lower()
        password = request.form.get("password") or ""
        u = User.query.filter((User.username == identifier) | (User.phone == identifier)).first()
        if u and check_password_hash(u.password_hash, password):
            session.permanent = True
            session["user_id"] = u.id
            flash(f"Signed in as {u.full_name}.")
            return redirect(url_for("home", _bl_tok=make_restore_token(u.id)))
        flash("Incorrect mobile number/username or password.")
    body = """
    <div class="p-3 pt-4">
      <div class="bg-white rounded-4 p-4 shadow-sm border">
        <h5 class="fw-bold mb-1"><i class="fas fa-user-plus text-primary me-2"></i>Add Another Account</h5>
        <p class="text-muted small mb-3">Sign in with your account credentials on this device. When finished, tap Log Out so the device returns to the sign-in screen.</p>
        <form method="POST">
          <div class="mb-3">
            <label class="form-label small fw-semibold">Mobile Number or Username</label>
            <input type="text" name="identifier" class="form-control rounded-3" required placeholder="Mobile number or @username">
          </div>
          <div class="mb-3">
            <label class="form-label small fw-semibold">Password</label>
            <input type="password" name="password" class="form-control rounded-3" required placeholder="Password">
          </div>
          <button type="submit" class="btn btn-primary w-100 rounded-pill fw-semibold">Sign In</button>
          <a href="{{ url_for('menu_page') }}" class="btn btn-light w-100 rounded-pill mt-2">Back to Menu</a>
        </form>
      </div>
    </div>
    """
    return render_page(body, tab="menu")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login", _bl_clear="1"))

# ==================== 1. HOME FEED & VIDEO WATCH ====================
@app.route("/", methods=["GET", "POST"])
def home():
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    if request.method == "POST":
        content = request.form.get("content", "").strip()
        location = request.form.get("location", u.city).strip()
        privacy = request.form.get("privacy", u.default_privacy)
        pid = request.form.get("page_id")
        tags = request.form.get("tags", "liberia, video, community").strip()
        img = save_uploaded_file(request.files.get("photo"), default_ext=".jpg")
        vid = save_uploaded_file(request.files.get("video_file"), default_ext=".mp4")
        vid_url = request.form.get("video_url", "").strip() or None

        if content:
            post = Post(
                user_id=u.id, page_id=int(pid) if pid else None,
                location=location, privacy=privacy, content=content, tags=tags,
                image_data=img, video_data=vid, video_url=vid_url
            )
            u.blue_points += 5
            db.session.add(post)
            for conn_id in friend_ids_for(u.id):
                if conn_id != u.id:
                    notify(conn_id, f"{u.full_name} shared a new post.")
            db.session.commit()
            flash("Posted! (+5 Blue Points)")
        return redirect(url_for("home"))

    feed_filter = request.args.get("filter", "all")
    vq = request.args.get("vq", "").strip()
    cutoff = datetime.utcnow() - timedelta(hours=24)
    stories = Story.query.filter(Story.created_at >= cutoff).order_by(Story.created_at.desc()).all()
    pages = Page.query.all()
    my_pages = Page.query.filter_by(owner_id=u.id).all()
    followed_page_ids = {f.page_id for f in PageFollow.query.filter_by(user_id=u.id).all()}
    blocked_ids = {b.blocked_id for b in BlockedUser.query.filter_by(blocker_id=u.id).all()}
    my_friends = friend_ids_for(u.id)
    saved_ids = {s.post_id for s in SavedPost.query.filter_by(user_id=u.id).all()}

    q = Post.query
    if feed_filter == "videos":
        q = q.filter((Post.video_data.isnot(None)) | (Post.video_url.isnot(None)))
        if vq:
            q = q.filter((Post.content.ilike(f"%{vq}%")) | (Post.tags.ilike(f"%{vq}%")) | (Post.location.ilike(f"%{vq}%")))
    elif feed_filter == "nearby":
        city_key = u.city.split(",")[0].strip()
        q = q.filter(Post.location.ilike(f"%{city_key}%"))

    raw_posts = q.order_by(Post.created_at.desc()).all()
    posts = []
    for p in raw_posts:
        if p.user_id in blocked_ids:
            continue
        if p.privacy == "Only Me" and p.user_id != u.id:
            continue
        if p.privacy == "Friends" and p.user_id != u.id and p.user_id not in my_friends:
            continue
        if p.video_data or p.video_url:
            p.views += 1
        posts.append(p)
    db.session.commit()

    my_reactions = {r.post_id: r.emoji for r in PostReaction.query.filter_by(user_id=u.id).all()}

    body = render_template_string("""
    <div class="px-3 pt-2 bg-white small fw-bold text-muted d-flex justify-content-between">
      <span>Stories</span>
      <span class="text-primary">{{ user.blue_points }} pts • {{ user.language }}</span>
    </div>
    <div class="stories-row">
      <div class="story-item" data-bs-toggle="modal" data-bs-target="#addStoryModal">
        <div class="story-ring" style="border-color: #cbd5e1;">
          <div class="story-inner" style="background: {{ user.avatar_color }};">
            {% if user.avatar_data %}<img src="{{ user.avatar_data }}" />{% elif user.avatar_url %}<img src="{{ user.avatar_url }}" />{% else %}{{ user.full_name[0]|upper }}{% endif %}
          </div>
          <span class="story-plus"><i class="fas fa-plus"></i></span>
        </div>
        <div class="small fw-semibold text-truncate" style="max-width:64px;">Your Story</div>
      </div>
      {% for s in stories %}
      <div class="story-item" onclick="alert('{{ s.user.full_name }}: {{ s.caption|e }}')">
        <div class="story-ring">
          <div class="story-inner" style="background: {{ s.bg_color }};">
            {% if s.user.avatar_data %}<img src="{{ s.user.avatar_data }}" />{% elif s.user.avatar_url %}<img src="{{ s.user.avatar_url }}" />{% else %}{{ s.user.full_name[0]|upper }}{% endif %}
          </div>
        </div>
        <div class="small text-truncate" style="max-width:64px;">{{ s.user.full_name.split()[0] }}</div>
      </div>
      {% endfor %}
    </div>

    <div class="bg-white px-2 py-2 border-bottom d-flex gap-1 overflow-auto">
      <a href="{{ url_for('home', filter='all') }}" class="btn btn-sm rounded-pill {{ 'btn-primary' if feed_filter == 'all' else 'btn-light' }}">Feeds</a>
      <a href="{{ url_for('home', filter='videos') }}" class="btn btn-sm rounded-pill {{ 'btn-primary' if feed_filter == 'videos' else 'btn-light' }}">
        <i class="fas fa-play-circle"></i> Watch & Search Videos
      </a>
      <a href="{{ url_for('pages_hub') }}" class="btn btn-sm btn-light rounded-pill">
        <i class="fas fa-tv text-danger"></i> Pages ({{ pages|length }})
      </a>
      <a href="{{ url_for('home', filter='nearby') }}" class="btn btn-sm rounded-pill {{ 'btn-primary' if feed_filter == 'nearby' else 'btn-light' }}">Nearby</a>
    </div>

    {% if feed_filter == 'videos' %}
    <div class="bg-white p-2 border-bottom">
      <form method="get" class="d-flex gap-1">
        <input type="hidden" name="filter" value="videos" />
        <input type="text" name="vq" value="{{ vq }}" class="form-control form-control-sm rounded-pill" placeholder="Search any video topic (comedy, tech, liberia, music)..." />
        <button class="btn btn-sm btn-primary rounded-pill px-3">Search</button>
      </form>
      <div class="d-flex gap-1 overflow-auto pt-2">
        {% for tag in ['liberia', 'comedy', 'tech', 'music', 'africa'] %}
          <a href="{{ url_for('home', filter='videos', vq=tag) }}" class="badge bg-light text-dark border text-decoration-none">#{{ tag }}</a>
        {% endfor %}
      </div>
    </div>
    {% endif %}

    <div class="feed-card">
      <form method="post" enctype="multipart/form-data">
        <div class="d-flex gap-2 mb-2">
          <div class="avatar-circle" style="background: {{ user.avatar_color }};">
            {% if user.avatar_data %}<img src="{{ user.avatar_data }}" />{% elif user.avatar_url %}<img src="{{ user.avatar_url }}" />{% else %}{{ user.full_name[0]|upper }}{% endif %}
          </div>
          <textarea name="content" rows="2" class="form-control border-0 bg-light rounded-3" placeholder="What's on your mind, {{ user.full_name.split()[0] }}?" required></textarea>
        </div>
        <div class="d-flex flex-wrap gap-1 mb-2">
          <select name="privacy" class="form-select form-select-sm" style="max-width:110px;">
            <option value="Public">🌎 Public</option>
            <option value="Friends">👥 Friends</option>
            <option value="Only Me">🔒 Only Me</option>
          </select>
          {% if my_pages %}
          <select name="page_id" class="form-select form-select-sm" style="max-width:150px;">
            <option value="">Post as Myself</option>
            {% for mp in my_pages %}<option value="{{ mp.id }}">📺 {{ mp.name }}</option>{% endfor %}
          </select>
          {% endif %}
          <input type="text" name="video_url" class="form-control form-control-sm" placeholder="Or paste MP4 video link..." />
        </div>
        <div class="d-flex justify-content-between align-items-center pt-1 border-top">
          <div class="d-flex flex-wrap align-items-center gap-1">
            <input type="file" id="postPhotoInput" name="photo" accept="image/*" style="position:absolute;left:-9999px;opacity:0;" onchange="updatePostMediaLabel('photo', this)" />
            <input type="file" id="postVideoInput" name="video_file" accept="video/*" style="position:absolute;left:-9999px;opacity:0;" onchange="updatePostMediaLabel('video', this)" />
            <button type="button" class="btn btn-sm btn-light text-success fw-semibold mb-0" onclick="document.getElementById('postPhotoInput').click()">
              <i class="fas fa-image"></i> Photo
            </button>
            <button type="button" class="btn btn-sm btn-light text-danger fw-semibold mb-0" onclick="document.getElementById('postVideoInput').click()">
              <i class="fas fa-video"></i> Video
            </button>
            <small id="postMediaStatus" class="text-muted ms-1" style="font-size:0.75rem;"></small>
          </div>
          <script>
            function updatePostMediaLabel(kind, input) {
              const el = document.getElementById('postMediaStatus');
              if (!el) return;
              if (input.files && input.files.length > 0) {
                el.textContent = (kind === 'photo' ? '📷 ' : '🎬 ') + input.files[0].name;
              } else {
                el.textContent = '';
              }
            }
          </script>
          <button type="submit" class="btn btn-sm btn-primary px-3 fw-bold rounded-pill">Post</button>
        </div>
      </form>
    </div>

    {% for p in posts %}
    <div class="feed-card">
      <div class="d-flex align-items-center justify-content-between mb-2">
        <div class="d-flex align-items-center gap-2">
          {% if p.page %}
            <div class="avatar-circle" style="background: {{ p.page.badge_color }};"><i class="fas fa-tv"></i></div>
            <div>
              <div class="fw-bold lh-1">
                {{ p.page.name }} <i class="fas fa-check-circle text-primary small"></i>
                {% if p.page.id not in followed_page_ids %}
                  <a href="{{ url_for('follow_page', page_id=p.page.id) }}" class="text-primary text-decoration-none small ms-1">• Follow</a>
                {% endif %}
              </div>
              <small class="text-muted">{{ p.page.category }} • {{ time_ago(p.created_at) }} • {{ p.views }} views</small>
            </div>
          {% else %}
            <div class="avatar-circle" style="background: {{ p.user.avatar_color }};">
              {% if p.user.avatar_data %}<img src="{{ p.user.avatar_data }}" />{% elif p.user.avatar_url %}<img src="{{ p.user.avatar_url }}" />{% else %}{{ p.user.full_name[0]|upper }}{% endif %}
              {% if is_online(p.user) %}<span class="online-dot"></span>{% endif %}
            </div>
            <div>
              <div class="fw-bold lh-1">
                {{ p.user.full_name }} {% if p.user.is_verified %}<i class="fas fa-check-circle text-primary small"></i>{% endif %}
              </div>
              <small class="text-muted">{{ p.location }} • {{ time_ago(p.created_at) }}</small>
            </div>
          {% endif %}
        </div>
        <div class="d-flex gap-1">
          <a href="{{ url_for('toggle_save_post', post_id=p.id) }}" class="btn btn-sm btn-light rounded-pill" title="Save Post">
            <i class="{{ 'fas text-primary' if p.id in saved_ids else 'far' }} fa-bookmark"></i>
          </a>
          {% if p.user_id != user.id %}
            <a href="{{ url_for('chat_thread', other_id=p.user_id) }}" class="btn btn-sm btn-light rounded-pill text-primary fw-semibold">
              <i class="fas fa-comment"></i> DM
            </a>
          {% endif %}
        </div>
      </div>

      <div style="white-space: pre-line;">{{ p.content }}</div>

      {% if (p.video_data or p.video_url) and not data_saver %}
        {% set vsrc = p.video_data if p.video_data else p.video_url %}
        <div class="bl-video-card" id="video-{{ p.id }}">
          <video controls playsinline preload="metadata" class="post-media bl-auto-video">
            <source src="{{ vsrc }}" type="video/mp4">
          </video>
          <div class="d-flex flex-wrap gap-2 mt-2">
            <a href="{{ url_for('creator_videos', uid=p.user_id) }}" class="btn btn-sm btn-light border rounded-pill">
              <i class="fas fa-film text-primary me-1"></i>All Videos by {{ (p.user.full_name.split()[0] if p.user and p.user.full_name else 'Creator') }}
            </a>
            <a href="{{ vsrc }}" download="bluelite_video_{{ p.id }}.mp4" class="btn btn-sm btn-outline-secondary rounded-pill">
              <i class="fas fa-download me-1"></i>Download
            </a>
            <button type="button" class="btn btn-sm btn-outline-primary rounded-pill bl-copy-link-btn" data-share-url="{{ request.url_root.rstrip('/') }}{{ url_for('creator_videos', uid=p.user_id) }}#video-{{ p.id }}">
              <i class="fas fa-link me-1"></i>Copy Link
            </button>
          </div>
        </div>
      {% elif (p.video_data or p.video_url) and data_saver %}
        <div class="small text-dark bg-warning bg-opacity-25 p-2 rounded mt-2"><i class="fas fa-video"></i> Video paused (Data Saver ON)</div>
      {% endif %}

      {% if (p.image_data or p.image_url) and not data_saver %}
        {% set p_img = p.image_data if p.image_data else p.image_url %}
        <img src="{{ p_img }}" class="post-media" alt="Post photo" onclick="openPhotoViewer(this.src, 'post-{{ p.id }}.jpg')" />
        <div class="d-flex justify-content-between align-items-center mt-1">
          <small class="text-muted" style="font-size:0.72rem;">Tap photo to view full screen</small>
          <a href="{{ p_img }}" download="post-{{ p.id }}.jpg" class="btn btn-sm btn-light border rounded-pill py-0 px-2" style="font-size:0.72rem;">
            <i class="fas fa-download"></i> Download
          </a>
        </div>
      {% endif %}

      <div class="d-flex flex-wrap gap-1 mt-2 pt-2 border-top">
        {% for em in ['👍', '❤️', '😂', '😮', '🔥'] %}
          <a href="{{ url_for('react_post', post_id=p.id, emoji=em) }}" class="react-pill {{ 'active' if my_reactions.get(p.id) == em else '' }}">{{ em }}</a>
        {% endfor %}
        <span class="small text-muted ms-auto align-self-center">{{ p.reactions|length }} • {{ p.comments|length }} comments</span>
      </div>

      <div class="d-flex justify-content-around border-top mt-2 pt-2">
        <button class="btn btn-sm text-muted fw-semibold" data-bs-toggle="collapse" data-bs-target="#c-{{ p.id }}"><i class="far fa-comment"></i> Comment</button>
        <a href="{{ url_for('share_post', post_id=p.id) }}" class="btn btn-sm text-muted fw-semibold text-decoration-none"><i class="fas fa-share"></i> Share ({{ p.shares }})</a>
      </div>

      <div class="collapse mt-2 pt-2 border-top" id="c-{{ p.id }}">
        {% for c in p.comments %}
          <div class="small bg-light rounded-3 p-2 mb-1"><strong>{{ c.user.full_name }}:</strong> {{ c.body }}</div>
        {% endfor %}
        <form action="{{ url_for('comment_post', post_id=p.id) }}" method="post" class="d-flex gap-1 mt-1">
          <input type="text" name="body" class="form-control form-control-sm" placeholder="Write a comment..." required />
          <button class="btn btn-sm btn-primary">Send</button>
        </form>
      </div>
    </div>
    {% endfor %}

    <div class="modal fade" id="addStoryModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header border-0 pb-0"><h6 class="modal-title fw-bold">Add 24-Hour Story</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            <form action="{{ url_for('add_story') }}" method="post">
              <textarea name="caption" rows="3" class="form-control mb-2" placeholder="Share an update..." required></textarea>
              <button class="btn btn-primary w-100 fw-bold">Publish Story</button>
            </form>
          </div>
        </div>
      </div>
    </div>
    """, user=u, stories=stories, posts=posts, pages=pages, my_pages=my_pages,
       feed_filter=feed_filter, vq=vq, my_reactions=my_reactions,
       followed_page_ids=followed_page_ids, saved_ids=saved_ids)
    return render_page(body, tab="home")

@app.route("/post/<int:post_id>/save")
def toggle_save_post(post_id):
    u = current_user()
    if u:
        ex = SavedPost.query.filter_by(user_id=u.id, post_id=post_id).first()
        if ex:
            db.session.delete(ex)
            flash("Removed from Saved.")
        else:
            db.session.add(SavedPost(user_id=u.id, post_id=post_id))
            flash("Post saved to Menu > Saved.")
        db.session.commit()
    return redirect(request.referrer or url_for("home"))

@app.route("/story/add", methods=["POST"])
def add_story():
    u = current_user()
    if u and request.form.get("caption"):
        db.session.add(Story(user_id=u.id, caption=request.form["caption"].strip(), bg_color=u.avatar_color))
        u.blue_points += 3
        db.session.commit()
    return redirect(url_for("home"))

@app.route("/post/<int:post_id>/react")
def react_post(post_id):
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    post_obj = db.session.get(Post, post_id)
    emoji = request.args.get("emoji", "👍")
    existing = PostReaction.query.filter_by(post_id=post_id, user_id=u.id).first()
    should_notify = False
    if existing:
        if existing.emoji == emoji:
            db.session.delete(existing)
        else:
            existing.emoji = emoji
            should_notify = True
    else:
        db.session.add(PostReaction(post_id=post_id, user_id=u.id, emoji=emoji))
        should_notify = True
    if should_notify and post_obj and post_obj.user_id != u.id:
        notify(post_obj.user_id, f"{u.full_name} reacted {emoji} to your post.")
    db.session.commit()
    return redirect(request.referrer or url_for("home"))

@app.route("/post/<int:post_id>/comment", methods=["POST"])
def comment_post(post_id):
    u = current_user()
    body_txt = (request.form.get("body") or "").strip()
    if u and body_txt:
        db.session.add(PostComment(post_id=post_id, user_id=u.id, body=body_txt))
        post_obj = db.session.get(Post, post_id)
        if post_obj and post_obj.user_id != u.id:
            preview = body_txt[:60] + ("..." if len(body_txt) > 60 else "")
            notify(post_obj.user_id, f"{u.full_name} commented: '{preview}'")
        db.session.commit()
    return redirect(request.referrer or url_for("home"))

@app.route("/post/<int:post_id>/share")
def share_post(post_id):
    p = db.session.get(Post, post_id)
    if p:
        p.shares += 1
        db.session.commit()
        flash("Shared!")
    return redirect(request.referrer or url_for("home"))

@app.route("/pages", methods=["GET", "POST"])
def pages_hub():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cat = request.form.get("category", "Video Creator")
        about = request.form.get("about", "").strip()
        if name and about:
            pg = Page(name=name, category=cat, about=about, owner_id=u.id, is_verified=False)
            db.session.add(pg)
            db.session.commit()
            flash(f"Page '{name}' created!")
        return redirect(url_for("pages_hub"))
    pages = Page.query.all()
    followed_ids = {f.page_id for f in PageFollow.query.filter_by(user_id=u.id).all()}
    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h5 class="fw-bold mb-0">Pages & Channels</h5>
        <button class="btn btn-primary btn-sm rounded-pill fw-bold" data-bs-toggle="modal" data-bs-target="#newPageModal">+ Create Page</button>
      </div>
      {% for pg in pages %}
      <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex justify-content-between align-items-center">
        <div>
          <div class="fw-bold">{{ pg.name }} {% if pg.is_verified %}<i class="fas fa-check-circle text-primary small"></i>{% endif %}</div>
          <div class="small text-muted">{{ pg.category }} • {{ pg.followers|length }} followers</div>
          <div class="small">{{ pg.about }}</div>
        </div>
        <a href="{{ url_for('follow_page', page_id=pg.id) }}" class="btn btn-sm {{ 'btn-secondary' if pg.id in followed_ids else 'btn-primary' }} rounded-pill">
          {{ 'Following' if pg.id in followed_ids else 'Follow' }}
        </a>
      </div>
      {% endfor %}
    </div>
    <div class="modal fade" id="newPageModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header border-0 pb-0"><h6 class="fw-bold">Create Page</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            <form method="post">
              <input type="text" name="name" class="form-control mb-2" placeholder="Page Name" required />
              <select name="category" class="form-select mb-2"><option>Video Creator</option><option>Entertainment</option><option>Education</option></select>
              <textarea name="about" rows="2" class="form-control mb-3" placeholder="About your page..." required></textarea>
              <button class="btn btn-primary w-100 fw-bold">Create</button>
            </form>
          </div>
        </div>
      </div>
    </div>
    """, pages=pages, followed_ids=followed_ids)
    return render_page(body, tab="home")

@app.route("/pages/<int:page_id>/follow")
def follow_page(page_id):
    u = current_user()
    if u:
        ex = PageFollow.query.filter_by(page_id=page_id, user_id=u.id).first()
        if ex:
            db.session.delete(ex)
        else:
            db.session.add(PageFollow(page_id=page_id, user_id=u.id))
        db.session.commit()
    return redirect(request.referrer or url_for("pages_hub"))

# ==================== 2. CHAT INBOX, BLUE AI + CUSTOM AI BOTS ====================
@app.route("/chat")
def chat_list():
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    last_blue_ai = AIChatMessage.query.filter_by(user_id=u.id, ai_bot_id=None).order_by(AIChatMessage.created_at.desc()).first()
    custom_ais = CustomAI.query.filter_by(owner_id=u.id).order_by(CustomAI.created_at.desc()).all()
    ai_entries = []
    for bot in custom_ais:
        last_bmsg = AIChatMessage.query.filter_by(user_id=u.id, ai_bot_id=bot.id).order_by(AIChatMessage.created_at.desc()).first()
        ai_entries.append((bot, last_bmsg))

    others = User.query.filter(User.id != u.id).all()
    threads = []
    for person in others:
        last_msg = ChatMessage.query.filter(
            ((ChatMessage.sender_id == u.id) & (ChatMessage.receiver_id == person.id)) |
            ((ChatMessage.sender_id == person.id) & (ChatMessage.receiver_id == u.id))
        ).order_by(ChatMessage.created_at.desc()).first()
        unread = ChatMessage.query.filter_by(sender_id=person.id, receiver_id=u.id, is_read=False).count()
        sort_ts = last_msg.created_at if last_msg else datetime(2000, 1, 1)
        threads.append((sort_ts, person, last_msg, unread))

    threads.sort(key=lambda item: item[0], reverse=True)

    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h5 class="fw-bold mb-0">Messages</h5>
        <a href="{{ url_for('create_ai_page') }}" class="btn btn-sm btn-outline-primary rounded-pill fw-semibold">
          <i class="fas fa-robot"></i> + Create AI
        </a>
      </div>

      <a href="{{ url_for('ai_chat', bot_id=0) }}" class="text-decoration-none text-dark">
        <div class="bg-white rounded-4 p-3 mb-2 shadow-sm border border-primary border-opacity-25 d-flex align-items-center justify-content-between">
          <div class="d-flex align-items-center gap-2">
            <div class="avatar-circle" style="background: linear-gradient(135deg, #1877f2, #7c3aed);">
              <i class="fas fa-wand-magic-sparkles"></i>
            </div>
            <div>
              <div class="fw-bold">Blue AI <span class="badge bg-primary bg-opacity-10 text-primary" style="font-size:0.65rem;">Official AI</span></div>
              <div class="small text-muted text-truncate" style="max-width: 230px;">
                {{ last_blue_ai.body if last_blue_ai else 'Ask creative ideas, study help & smart answers...' }}
              </div>
            </div>
          </div>
          <i class="fas fa-chevron-right text-muted small"></i>
        </div>
      </a>

      {% for bot, last_bmsg in ai_entries %}
      <a href="{{ url_for('ai_chat', bot_id=bot.id) }}" class="text-decoration-none text-dark">
        <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex align-items-center justify-content-between">
          <div class="d-flex align-items-center gap-2">
            <div class="avatar-circle" style="background: {{ bot.avatar_color }};">
              {% if bot.avatar_data %}<img src="{{ bot.avatar_data }}" />{% else %}{{ bot.name[0]|upper }}{% endif %}
            </div>
            <div>
              <div class="fw-bold">{{ bot.name }} <span class="badge bg-secondary bg-opacity-10 text-secondary" style="font-size:0.65rem;">Custom AI</span></div>
              <div class="small text-muted text-truncate" style="max-width: 230px;">
                {{ last_bmsg.body if last_bmsg else bot.persona[:60] }}
              </div>
            </div>
          </div>
          <span class="badge bg-light text-primary border">AI</span>
        </div>
      </a>
      {% endfor %}

      <div class="small fw-bold text-muted mt-3 mb-2 px-1">People (Latest messages on top)</div>
      {% for _, person, last_msg, unread in threads %}
      <a href="{{ url_for('chat_thread', other_id=person.id) }}" class="text-decoration-none text-dark">
        <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex align-items-center justify-content-between">
          <div class="d-flex align-items-center gap-2">
            <div class="avatar-circle" style="background: {{ person.avatar_color }};">
              {% if person.avatar_data %}<img src="{{ person.avatar_data }}" />{% elif person.avatar_url %}<img src="{{ person.avatar_url }}" />{% else %}{{ person.full_name[0]|upper }}{% endif %}
              {% if is_online(person) %}<span class="online-dot"></span>{% endif %}
            </div>
            <div>
              <div class="fw-bold">{{ person.full_name }}</div>
              <div class="small text-muted text-truncate" style="max-width: 220px;">
                {% if last_msg %}
                  {{ 'Message deleted' if last_msg.is_deleted else (last_msg.body or ('🎤 Voice note' if last_msg.audio_data else ('🎬 Video' if last_msg.video_data else '📷 Photo'))) }}
                {% else %}Tap to start live chat...{% endif %}
              </div>
            </div>
          </div>
          {% if unread > 0 %}<span class="badge bg-primary rounded-pill">{{ unread }}</span>{% endif %}
        </div>
      </a>
      {% endfor %}
    </div>
    """, last_blue_ai=last_blue_ai, ai_entries=ai_entries, threads=threads)
    return render_page(body, tab="chat")

@app.route("/ai/<int:bot_id>", methods=["GET", "POST"])
def ai_chat(bot_id):
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    custom_bot = None
    if bot_id > 0:
        custom_bot = db.session.get(CustomAI, bot_id)
        if not custom_bot or custom_bot.owner_id != u.id:
            return redirect(url_for("chat_list"))

    bot_name = custom_bot.name if custom_bot else "Blue AI"
    bot_persona = custom_bot.persona if custom_bot else None
    bot_avatar_data = custom_bot.avatar_data if custom_bot else None
    bot_color = custom_bot.avatar_color if custom_bot else "#1877f2"

    if request.method == "POST":
        prompt_text = (request.form.get("prompt") or "").strip()
        regen_prompt = (request.form.get("regen_prompt") or "").strip()
        upload_file = request.files.get("photo") or request.files.get("camera_photo")

        saved_rel_url = None
        saved_abs_path = None
        detected_mime = None

        if upload_file and upload_file.filename:
            ext = os.path.splitext(upload_file.filename)[1].lower()
            if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                ext = ".jpg"
            detected_mime = upload_file.mimetype or mimetypes.guess_type("x" + ext)[0] or "image/jpeg"
            upload_dir = os.path.join(app.root_path, "static", "uploads", "ai")
            os.makedirs(upload_dir, exist_ok=True)
            fname = f"ai_{u.id}_{uuid.uuid4().hex[:10]}{ext}"
            saved_abs_path = os.path.join(upload_dir, fname)
            upload_file.save(saved_abs_path)
            saved_rel_url = f"/static/uploads/ai/{fname}"

        if regen_prompt and not saved_rel_url:
            reply = ask_ai_engine(regen_prompt, bot_name=bot_name, persona=bot_persona)
            db.session.add(AIChatMessage(
                user_id=u.id,
                ai_bot_id=custom_bot.id if custom_bot else None,
                sender="ai",
                body=reply
            ))
            db.session.commit()
        elif prompt_text or saved_rel_url:
            stored_user_body = prompt_text or "Sent a picture"
            if saved_rel_url:
                stored_user_body = f"{stored_user_body}\n[IMG:{saved_rel_url}]"
            db.session.add(AIChatMessage(
                user_id=u.id,
                ai_bot_id=custom_bot.id if custom_bot else None,
                sender="user",
                body=stored_user_body
            ))
            reply = ask_ai_engine(
                prompt_text,
                bot_name=bot_name,
                persona=bot_persona,
                image_path=saved_abs_path,
                image_mime=detected_mime
            )
            db.session.add(AIChatMessage(
                user_id=u.id,
                ai_bot_id=custom_bot.id if custom_bot else None,
                sender="ai",
                body=reply
            ))
            db.session.commit()

        return redirect(url_for("ai_chat", bot_id=bot_id))

    history = AIChatMessage.query.filter_by(
        user_id=u.id, ai_bot_id=custom_bot.id if custom_bot else None
    ).order_by(AIChatMessage.created_at.asc()).all()

    items = []
    last_user_text = ""
    for m in history:
        raw = m.body or ""
        img_match = re.search(r"\[IMG:([^\]]+)\]", raw)
        img_url = img_match.group(1) if img_match else None
        clean_text = re.sub(r"\s*\[IMG:[^\]]+\]\s*", "", raw).strip()
        if m.sender == "user" and clean_text:
            last_user_text = clean_text
        items.append({
            "id": m.id,
            "sender": m.sender,
            "text": clean_text,
            "img_url": img_url,
            "created_at": m.created_at,
            "prev_user_prompt": last_user_text if m.sender == "ai" else ""
        })

    body = render_template_string("""
    <style>
      .ai-action-bar { display: flex; align-items: center; gap: 12px; margin-top: 5px; padding-left: 4px; color: #64748b; }
      .ai-act-btn { background: none; border: none; padding: 2px 4px; color: #64748b; font-size: 0.85rem; cursor: pointer; border-radius: 6px; position: relative; }
      .ai-act-btn:hover, .ai-act-btn.active { color: #1877f2; background: rgba(24, 119, 242, 0.08); }
      .ai-more-menu { display: none; position: absolute; left: 0; top: 100%; background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; box-shadow: 0 6px 18px rgba(0,0,0,0.12); min-width: 145px; z-index: 40; padding: 4px 0; }
      .ai-more-menu.open { display: block; }
      .ai-more-item { display: block; width: 100%; text-align: left; background: none; border: none; padding: 7px 12px; font-size: 0.82rem; color: #1e293b; cursor: pointer; }
      .ai-more-item:hover { background: #f1f5f9; }
      .ai-preview-strip { display: none; align-items: center; gap: 8px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 6px 10px; margin-bottom: 6px; }
      .ai-preview-strip.show { display: flex; }
      .ai-preview-strip img { width: 44px; height: 44px; object-fit: cover; border-radius: 8px; }
    </style>

    <div style="min-height: 100vh; display: flex; flex-direction: column;">
      <div class="bg-white p-2 px-3 border-bottom d-flex align-items-center justify-content-between sticky-top">
        <div class="d-flex align-items-center gap-2">
          <a href="{{ url_for('chat_list') }}" class="btn btn-sm btn-light"><i class="fas fa-arrow-left"></i></a>
          <div class="avatar-circle" style="background: {{ bot_color }};">
            {% if bot_avatar_data %}<img src="{{ bot_avatar_data }}" />
            {% elif custom_bot %}{{ bot_name[0]|upper }}
            {% else %}<i class="fas fa-wand-magic-sparkles"></i>{% endif %}
          </div>
          <div>
            <div class="fw-bold lh-1">{{ bot_name }}</div>
            <small class="text-primary" style="font-size:0.72rem;">{{ 'Custom AI Assistant' if custom_bot else 'Official Creative & Smart AI' }}</small>
          </div>
        </div>
        {% if custom_bot %}
          <a href="{{ url_for('create_ai_page') }}" class="btn btn-sm btn-light rounded-pill">Edit / New AI</a>
        {% endif %}
      </div>

      <div id="aiChatScroll" class="p-3 flex-grow-1" style="padding-bottom: 125px !important; overflow-y: auto;">
        {% for m in items %}
          {% set is_me = (m.sender == 'user') %}
          <div class="d-flex flex-column {{ 'align-items-end' if is_me else 'align-items-start' }} mb-3">
            {% if m.img_url %}
              <div class="mb-1" style="max-width: 72%;">
                <img src="{{ m.img_url }}" alt="Shared image" style="max-width: 100%; max-height: 240px; border-radius: 14px; object-fit: cover; border: 1px solid #e2e8f0;" />
              </div>
            {% endif %}
            {% if m.text %}
              <div class="px-3 py-2 rounded-4 ai-reply-text {{ 'bg-primary text-white' if is_me else 'bg-white text-dark shadow-sm' }}"
                   style="max-width:85%; white-space: pre-line;">{{ m.text }}</div>
            {% endif %}

            {% if not is_me %}
              <div class="ai-action-bar" data-prompt="{{ m.prev_user_prompt|e }}">
                <button type="button" class="ai-act-btn" title="Helpful" onclick="aiReact(this, 'up')"><i class="far fa-thumbs-up"></i></button>
                <button type="button" class="ai-act-btn" title="Not helpful" onclick="aiReact(this, 'down')"><i class="far fa-thumbs-down"></i></button>
                <button type="button" class="ai-act-btn" title="Regenerate" onclick="aiRegen(this)"><i class="fas fa-rotate-right"></i></button>
                <button type="button" class="ai-act-btn" title="Copy reply" onclick="aiCopy(this)"><i class="far fa-copy"></i></button>
                <div style="position: relative; display: inline-block;">
                  <button type="button" class="ai-act-btn" title="More options" onclick="aiToggleMore(this)"><i class="fas fa-ellipsis"></i></button>
                  <div class="ai-more-menu">
                    <button type="button" class="ai-more-item" onclick="aiSpeak(this)"><i class="fas fa-volume-up me-1"></i> Read aloud</button>
                    <button type="button" class="ai-more-item" onclick="aiFocusInput()"><i class="fas fa-reply me-1"></i> Ask follow-up</button>
                  </div>
                </div>
                <span class="ai-status-note" style="font-size: 0.72rem; color: #1877f2;"></span>
              </div>
            {% endif %}

            <small class="text-muted mt-1" style="font-size:0.68rem;">{{ time_ago(m.created_at) }}</small>
          </div>
        {% endfor %}
      </div>

      <form id="aiRegenForm" method="post" style="display:none;">
        <input type="hidden" name="regen_prompt" id="aiRegenPromptInput" />
      </form>

      <div class="bg-white p-2 border-top fixed-bottom mx-auto" style="max-width:480px;">
        <div id="aiImgPreview" class="ai-preview-strip">
          <img id="aiImgThumb" src="" alt="Preview" />
          <span id="aiImgLabel" class="small text-secondary flex-grow-1 text-truncate">Image attached</span>
          <button type="button" class="btn btn-sm btn-light rounded-circle" onclick="clearAiPhoto()" title="Remove image"><i class="fas fa-times"></i></button>
        </div>
        <form id="aiChatForm" method="post" enctype="multipart/form-data" class="d-flex align-items-center gap-1">
          <input type="file" id="aiGalleryInput" name="photo" accept="image/*" style="display:none;" onchange="handleAiPhotoSelect(this, 'Gallery')" />
          <input type="file" id="aiCameraInput" name="camera_photo" accept="image/*" capture="environment" style="display:none;" onchange="handleAiPhotoSelect(this, 'Camera')" />
          <button type="button" class="btn btn-light rounded-circle" onclick="document.getElementById('aiGalleryInput').click()" title="Upload picture"><i class="fas fa-image text-primary"></i></button>
          <button type="button" class="btn btn-light rounded-circle" onclick="document.getElementById('aiCameraInput').click()" title="Take picture"><i class="fas fa-camera text-primary"></i></button>
          <input type="text" id="aiPromptInput" name="prompt" class="form-control rounded-pill" placeholder="Ask {{ bot_name }} anything..." autocomplete="off" />
          <button type="submit" class="btn btn-primary rounded-pill px-3"><i class="fas fa-paper-plane"></i></button>
        </form>
      </div>
    </div>


    <div class="modal fade" id="mediaPermModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4 p-3">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <h6 class="fw-bold mb-0"><i class="fas fa-shield-halved text-primary me-1"></i> Mic & Camera Access</h6>
            <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
          </div>
          <p id="mediaPermReason" class="small text-secondary mb-2">
            Browsers cannot open system permission settings directly, so follow these steps:
          </p>
          <ol class="small mb-3 ps-3">
            <li>Tap the <strong>lock / tune / info icon</strong> in the browser address bar and set <strong>Microphone</strong> and <strong>Camera</strong> to <strong>Allow</strong>.</li>
            <li>On Android, also check <strong>Settings &rarr; Apps &rarr; Browser &rarr; Permissions</strong> and allow Microphone &amp; Camera.</li>
            <li>If opening over a local/LAN <code>http://</code> IP instead of <code>https://</code> or <code>localhost</code>, browsers block live mic/camera—use <code>http://localhost:5000</code> or an HTTPS tunnel.</li>
          </ol>
          <div class="d-flex flex-wrap gap-2">
            <button type="button" class="btn btn-sm btn-outline-primary rounded-pill" onclick="document.getElementById('voiceFallbackInput').click()">
              <i class="fas fa-file-audio me-1"></i> Pick Audio File Instead
            </button>
            <button type="button" class="btn btn-sm btn-primary rounded-pill" data-bs-dismiss="modal">Got It</button>
          </div>
        </div>
      </div>
    </div>

        <script>
      document.addEventListener('click', function(e) {
        if (!e.target.closest('.ai-action-bar')) {
          document.querySelectorAll('.ai-more-menu.open').forEach(m => m.classList.remove('open'));
        }
      });

      function handleAiPhotoSelect(input, sourceLabel) {
        if (!input.files || !input.files[0]) return;
        const file = input.files[0];
        const otherId = (input.id === 'aiGalleryInput') ? 'aiCameraInput' : 'aiGalleryInput';
        const otherInput = document.getElementById(otherId);
        if (otherInput) otherInput.value = '';
        const reader = new FileReader();
        reader.onload = function(ev) {
          document.getElementById('aiImgThumb').src = ev.target.result;
          document.getElementById('aiImgLabel').textContent = sourceLabel + ': ' + file.name;
          document.getElementById('aiImgPreview').classList.add('show');
        };
        reader.readAsDataURL(file);
      }

      function clearAiPhoto() {
        const g = document.getElementById('aiGalleryInput');
        const c = document.getElementById('aiCameraInput');
        if (g) g.value = '';
        if (c) c.value = '';
        document.getElementById('aiImgPreview').classList.remove('show');
      }

      function getReplyTextFromBtn(btn) {
        const row = btn.closest('.d-flex.flex-column');
        const bubble = row ? row.querySelector('.ai-reply-text') : null;
        return bubble ? bubble.innerText.trim() : '';
      }

      function setStatusNote(btn, text) {
        const bar = btn.closest('.ai-action-bar');
        const note = bar ? bar.querySelector('.ai-status-note') : null;
        if (note) {
          note.textContent = text;
          setTimeout(() => { if (note.textContent === text) note.textContent = ''; }, 1800);
        }
      }

      function aiReact(btn, dir) {
        const bar = btn.closest('.ai-action-bar');
        const btns = bar.querySelectorAll('.ai-act-btn');
        const wasActive = btn.classList.contains('active');
        btns[0].classList.remove('active');
        btns[1].classList.remove('active');
        if (!wasActive) {
          btn.classList.add('active');
          setStatusNote(btn, dir === 'up' ? 'Marked helpful' : 'Noted');
        }
      }

      function aiRegen(btn) {
        const bar = btn.closest('.ai-action-bar');
        const prompt = (bar && bar.dataset.prompt) ? bar.dataset.prompt.trim() : '';
        if (!prompt) {
          setStatusNote(btn, 'No previous prompt');
          return;
        }
        setStatusNote(btn, 'Regenerating...');
        document.getElementById('aiRegenPromptInput').value = prompt;
        document.getElementById('aiRegenForm').submit();
      }

      function aiCopy(btn) {
        const txt = getReplyTextFromBtn(btn);
        if (!txt) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(() => setStatusNote(btn, 'Copied')).catch(() => fallbackCopy(txt, btn));
        } else {
          fallbackCopy(txt, btn);
        }
      }

      function fallbackCopy(txt, btn) {
        const ta = document.createElement('textarea');
        ta.value = txt;
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); setStatusNote(btn, 'Copied'); } catch (e) {}
        document.body.removeChild(ta);
      }

      function aiToggleMore(btn) {
        const menu = btn.nextElementSibling;
        const alreadyOpen = menu.classList.contains('open');
        document.querySelectorAll('.ai-more-menu.open').forEach(m => m.classList.remove('open'));
        if (!alreadyOpen && menu) menu.classList.add('open');
      }

      function aiSpeak(btn) {
        const txt = getReplyTextFromBtn(btn);
        btn.closest('.ai-more-menu').classList.remove('open');
        if (!txt || !('speechSynthesis' in window)) {
          setStatusNote(btn, 'Voice unavailable');
          return;
        }
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(txt);
        window.speechSynthesis.speak(utter);
        setStatusNote(btn, 'Speaking...');
      }

      function aiFocusInput() {
        document.querySelectorAll('.ai-more-menu.open').forEach(m => m.classList.remove('open'));
        const inp = document.getElementById('aiPromptInput');
        if (inp) inp.focus();
      }

  function scrollAiToBottom() {
    const box = document.getElementById('aiChatScroll');
    if (box) {
      box.scrollTop = box.scrollHeight;
    }
    window.scrollTo({ top: document.body.scrollHeight, behavior: 'instant' });
  }

  window.addEventListener('load', function() {
    scrollAiToBottom();
    setTimeout(scrollAiToBottom, 120);
  });

  document.getElementById('aiChatForm')?.addEventListener('submit', function() {
    setTimeout(scrollAiToBottom, 50);
  });
</script>
    """, bot_id=bot_id, custom_bot=custom_bot, bot_name=bot_name,
       bot_avatar_data=bot_avatar_data, bot_color=bot_color, items=items)
    return render_page(body, tab="chat", hide_chrome=True)

# ==================== DM THREAD ====================
@app.route("/chat/<int:other_id>")
def chat_thread(other_id):
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    other = db.session.get(User, other_id)
    pref = get_or_create_shared_pref(u.id, other.id)

    wallpapers = {
        "default": "background: #f0f2f5;",
        "dark": "background: #0f172a; color: #f8fafc;",
        "ocean": "background: linear-gradient(135deg, #e0f2fe, #bae6fd);",
        "forest": "background: linear-gradient(135deg, #dcfce7, #bbf7d0);",
        "sunset": "background: linear-gradient(135deg, #ffedd5, #fed7aa);",
    }
    if pref.wallpaper == "custom" and pref.custom_wallpaper_data:
        bg_css = f"background: url('{pref.custom_wallpaper_data}') center/cover no-repeat fixed;"
    else:
        bg_css = wallpapers.get(pref.wallpaper, wallpapers["default"])

    body = render_template_string("""
    <div style="{{ bg_css }} min-height: 100vh; display: flex; flex-direction: column; position: relative;">
      <div class="bg-white p-2 px-3 border-bottom d-flex align-items-center justify-content-between sticky-top" style="z-index: 20;">
        <div class="d-flex align-items-center gap-2">
          <a href="{{ url_for('chat_list') }}" class="btn btn-sm btn-light"><i class="fas fa-arrow-left"></i></a>
          <div class="avatar-circle" style="background: {{ other.avatar_color }};">
            {% if other.avatar_data %}<img src="{{ other.avatar_data }}" />{% elif other.avatar_url %}<img src="{{ other.avatar_url }}" />{% else %}{{ other.full_name[0]|upper }}{% endif %}
          </div>
          <div>
            <div class="fw-bold lh-1 text-dark">{{ other.full_name }}</div>
            <small class="text-success" style="font-size:0.72rem;">
              {{ 'Active now' if is_online(other) else other.city }}
              {% if pref.disappear_seconds > 0 %} • ⏱️ {{ pref.disappear_seconds }}s{% endif %}
            </small>
          </div>
        </div>

        <div class="d-flex align-items-center gap-1">
          <button class="icon-btn text-primary" onclick="startWebRTCCall('audio')" title="Live Voice Call"><i class="fas fa-phone"></i></button>
          <button class="icon-btn text-primary" onclick="startWebRTCCall('video')" title="Live Video Call"><i class="fas fa-video"></i></button>
          <div class="dropdown">
            <button class="icon-btn" data-bs-toggle="dropdown" title="Shared Chat Settings"><i class="fas fa-ellipsis-v"></i></button>
            <ul class="dropdown-menu dropdown-menu-end shadow">
              <li><h6 class="dropdown-header">Shared Wallpaper (Both Sides)</h6></li>
              <li>
                <label class="dropdown-item small" style="cursor:pointer;">
                  <i class="fas fa-image text-primary me-1"></i> Pick Photo from Phone
                  <input type="file" accept="image/*" hidden onchange="uploadSharedWallpaper(this)" />
                </label>
              </li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, wp='default') }}">⚪ Default Light</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, wp='dark') }}">🌑 Midnight Dark</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, wp='ocean') }}">🌊 Ocean</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, wp='forest') }}">🌿 Forest</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, wp='sunset') }}">🌅 Sunset</a></li>
              <li><hr class="dropdown-divider"></li>
              <li><h6 class="dropdown-header">Disappearing Messages</h6></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, disp=0) }}">Off</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, disp=10) }}">10 Seconds</a></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_pref', other_id=other.id, disp=60) }}">1 Minute</a></li>
              <li><hr class="dropdown-divider"></li>
              <li><a class="dropdown-item small" href="{{ url_for('chat_clear', other_id=other.id) }}"><i class="fas fa-broom me-1"></i> Clear Chat</a></li>
            </ul>
          </div>
        </div>
      </div>

      <div class="text-center py-1" style="position: relative; z-index: 5;">
        <small class="badge bg-dark bg-opacity-50">Tap photos to view/download • Hold message 5s to delete</small>
      </div>

      <style>.dm-typing-wrap { display: none; align-items: flex-end; gap: 6px; margin-top: 6px; margin-bottom: 8px; }
      .dm-typing-wrap.show { display: flex; }
      .dm-typing-bubble {
        background: #e4e6eb;
        color: #1e293b;
        border-radius: 18px;
        padding: 9px 13px;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        box-shadow: 0 1px 2px rgba(0,0,0,0.06);
      }
      .dm-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #64748b;
        display: inline-block;
        animation: dmDotBounce 1.2s infinite ease-in-out;
      }
      .dm-dot:nth-child(2) { animation-delay: 0.18s; }
      .dm-dot:nth-child(3) { animation-delay: 0.36s; }
      @keyframes dmDotBounce {
        0%, 60%, 100% { transform: translateY(0); opacity: 0.55; }
        30% { transform: translateY(-5px); opacity: 1; }
      }
      .dm-seen-label { font-size: 0.68rem; color: #1877f2; font-weight: 600; margin-top: 1px; }</style>
      <div id="liveMsgBox" class="p-3 flex-grow-1" style="padding-bottom: 130px !important; overflow-y: auto; position: relative; z-index: 5;"></div>
      <div id="dmTypingIndicator" class="dm-typing-wrap px-3" style="position: relative; z-index: 6;"><div class="dm-typing-bubble"><span class="dm-dot"></span><span class="dm-dot"></span><span class="dm-dot"></span></div><small class="text-muted" style="font-size:0.7rem;">{{ other.full_name.split()[0] }} is typing...</small></div>

      <div class="bg-white p-2 border-top fixed-bottom mx-auto" style="max-width:480px; z-index: 20;">
        <div id="extraTray" class="d-none border-bottom pb-2 mb-2 px-1">
          <div class="row g-2">
            <div class="col-6">
              <label class="btn btn-sm btn-outline-primary w-100 mb-0">
                <i class="fas fa-images me-1"></i> Send Photos
                <input type="file" id="dmMultiPhotoInput" accept="image/*" multiple hidden onchange="sendMultiplePhotosDM(this)" />
              </label>
            </div>
            <div class="col-6">
              <label class="btn btn-sm btn-outline-danger w-100 mb-0">
                <i class="fas fa-video me-1"></i> Send Video
                <input type="file" id="dmVideoInput" accept="video/*" hidden onchange="sendVideoDM(this)" />
              </label>
            </div>
          </div>
        </div>

        <form id="liveChatForm" class="d-flex align-items-center gap-1" onsubmit="sendLiveText(event)">
          <button type="button" class="icon-btn text-primary" onclick="document.getElementById('extraTray').classList.toggle('d-none')" title="Photos & Video">
            <i class="fas fa-plus"></i>
          </button>
          <button type="button" id="voiceNoteBtn" class="icon-btn text-success" onclick="toggleVoiceNote()" title="Record Voice Note">
            <i class="fas fa-voicemail"></i>
          </button>
          <button type="button" id="sttBtn" class="icon-btn text-danger" onclick="startSpeechToText()" title="Speech-to-Text">
            <i class="fas fa-microphone"></i>
          </button>
          <input type="file" id="voiceFallbackInput" accept="audio/*" hidden onchange="sendAudioFileDM(this)" />
          <input type="text" id="liveInput" class="form-control rounded-pill" placeholder="Message {{ other.full_name.split()[0] }}..." autocomplete="off" />
          <button type="submit" class="btn btn-primary rounded-pill px-3"><i class="fas fa-paper-plane"></i></button>
        </form>
      </div>
    </div>

    <div class="modal fade" id="rtcCallModal" tabindex="-1" data-bs-backdrop="static">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4 bg-dark text-white text-center p-4">
          <h6 class="fw-bold mb-1">{{ other.full_name }}</h6>
          <div id="rtcStatus" class="text-info small mb-2">Initializing WebRTC...</div>
          <div id="rtcTimer" class="fs-5 fw-bold mb-3">00:00</div>
          <div class="row g-2 mb-3">
            <div class="col-6">
              <video id="rtcLocalVideo" autoplay playsinline muted class="w-100 rounded-3 bg-black" style="height:140px; object-fit:cover;"></video>
              <small class="text-muted">You</small>
            </div>
            <div class="col-6">
              <video id="rtcRemoteVideo" autoplay playsinline class="w-100 rounded-3 bg-black" style="height:140px; object-fit:cover;"></video>
              <small class="text-muted">{{ other.full_name.split()[0] }}</small>
            </div>
          </div>
          <div class="d-flex justify-content-center flex-wrap gap-2">
            <button type="button" class="btn btn-outline-light rounded-pill px-3" onclick="toggleCallMic()"><i id="rtcMicIcon" class="fas fa-microphone"></i> Mic</button>
            <button type="button" class="btn btn-outline-light rounded-pill px-3" onclick="toggleCallCam()"><i id="rtcCamIcon" class="fas fa-video"></i> Cam</button>
            <button id="rtcAnswerBtn" type="button" class="btn btn-success rounded-pill px-3 d-none" onclick="answerIncomingCall()"><i class="fas fa-phone"></i> Answer</button>
            <button type="button" class="btn btn-danger rounded-circle p-3" onclick="hangupWebRTC()"><i class="fas fa-phone-slash"></i></button>
          </div>
          <div id="rtcMediaNotice" class="text-warning small mt-2"></div>
        </div>
      </div>
    </div>

    <script>
      const OTHER_ID = {{ other.id }};
      const ME_ID = {{ user.id }};
      let pressTimer = null;
      let mediaRecorder = null;
      let audioChunks = [];
      let recordingActive = false;
      let lastRenderedMsgId = 0;
      const renderedIds = new Set();

      let pc = null;
      let localStream = null;
      let activeCallSessionId = null;
      let incomingOfferData = null;
      let callSec = 0;
      let callClockTimer = null;
      let appliedCalleeIceCount = 0;
      let appliedCallerIceCount = 0;

      function buildMessageElement(m) {
        const mine = (m.sender_id === ME_ID);
        let content = '';
        if (m.is_deleted) {
          content = `<em class="opacity-75"><i class="fas fa-ban"></i> This message was deleted</em>`;
        } else {
          if (m.image_data) {
            content += `
              <div class="mb-1">
                <img src="${m.image_data}" class="img-fluid rounded-3" style="max-height:210px; cursor:pointer;" onclick="openPhotoViewer(this.src, 'dm-photo-${m.id}.jpg')" />
                <div class="mt-1"><a href="${m.image_data}" download="dm-photo-${m.id}.jpg" class="btn btn-sm ${mine ? 'btn-light' : 'btn-outline-primary'} rounded-pill py-0 px-2" style="font-size:0.7rem;"><i class="fas fa-download"></i> Download</a></div>
              </div>`;
          }
          if (m.video_data) {
            content += `
              <div class="mb-1">
                <video controls playsinline preload="metadata" class="rounded-3" style="max-width:100%; max-height:220px; background:#000;">
                  <source src="${m.video_data}" type="video/mp4">
                </video>
              </div>`;
          }
          if (m.audio_data) {
            content += `
              <div class="mb-1">
                <audio controls preload="metadata" src="${m.audio_data}" style="max-width:220px; height:36px;"></audio>
              </div>`;
          }
          if (m.body) content += `<div>${m.body}</div>`;
        }
        const wrap = document.createElement('div');
        wrap.id = `msg-row-${m.id}`;
        wrap.className = `d-flex flex-column ${mine ? 'align-items-end' : 'align-items-start'} mb-2`;
        const mineClass = mine ? 'dm-mine-msg' : '';
        wrap.innerHTML = `
          <div onmousedown="startHold(${m.id}, ${mine})" onmouseup="cancelHold()" ontouchstart="startHold(${m.id}, ${mine})" ontouchend="cancelHold()"
               class="px-3 py-2 rounded-4 ${mine ? 'bg-primary text-white' : 'bg-white text-dark shadow-sm'}"
               style="max-width:82%; user-select:none;">
            ${content}
          </div>
          <div class="d-flex align-items-center gap-2 ${mineClass}" data-msg-id="${m.id}">
            <small class="text-muted" style="font-size:0.68rem;">${m.time}</small>
            ${mine ? `<span id="seen-tag-${m.id}" class="dm-seen-label">${m.is_read ? 'Seen' : ''}</span>` : ''}
            ${!m.is_deleted ? `
              <button type="button" onclick="deleteMsgAction(${m.id}, 'me')" class="btn btn-link p-0 text-muted text-decoration-none" style="font-size:0.68rem;">Delete for me</button>
              ${mine ? `<button type="button" onclick="deleteMsgAction(${m.id}, 'everyone')" class="btn btn-link p-0 text-danger text-decoration-none" style="font-size:0.68rem;">Delete for everyone</button>` : ''}
            ` : ''}
          </div>
        `;
        return wrap;
      }

      function renderSeenReceipts(readIds) {
        if (!Array.isArray(readIds)) return;
        const readSet = new Set(readIds.map(Number));
        document.querySelectorAll('.dm-seen-label').forEach(el => { el.textContent = ''; });
        const mineRows = Array.from(document.querySelectorAll('.dm-mine-msg'));
        let latestReadTag = null;
        for (const row of mineRows) {
          const mid = Number(row.dataset.msgId || 0);
          if (readSet.has(mid)) {
            latestReadTag = document.getElementById(`seen-tag-${mid}`);
          }
        }
        if (latestReadTag) {
          latestReadTag.textContent = 'Seen';
        }
      }

      async function fetchLiveMessages() {
        try {
          const url = lastRenderedMsgId > 0
            ? `/api/chat/${OTHER_ID}?since_id=${lastRenderedMsgId}`
            : `/api/chat/${OTHER_ID}`;
          const res = await fetch(url, { cache: 'no-store' });
          if (!res.ok) return;
          const data = await res.json();
          const box = document.getElementById('liveMsgBox');
          const list = data.messages || [];
          let added = false;
          list.forEach(m => {
            if (!renderedIds.has(m.id)) {
              renderedIds.add(m.id);
              box.appendChild(buildMessageElement(m));
              if (m.id > lastRenderedMsgId) lastRenderedMsgId = m.id;
              added = true;
            }
          });
          renderSeenReceipts(data.read_ids || []);
          if (added) {
            const scrollDown = () => {
              box.scrollTop = box.scrollHeight;
              window.scrollTo(0, document.documentElement.scrollHeight);
            };
            scrollDown();
            setTimeout(scrollDown, 80);
          }
        } catch (e) {}
      }

      let lastTypingSentAt = 0;
      function notifyTypingStatus(isTyping) {
        const now = Date.now();
        if (isTyping && now - lastTypingSentAt < 1800) return;
        lastTypingSentAt = isTyping ? now : 0;
        fetch(`/api/chat/${OTHER_ID}/typing`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({typing: Boolean(isTyping)})
        }).catch(() => {});
      }

      async function pollOtherTyping() {
        try {
          const res = await fetch(`/api/chat/${OTHER_ID}/typing`, { cache: 'no-store' });
          if (!res.ok) return;
          const data = await res.json();
          const el = document.getElementById('dmTypingIndicator');
          if (!el) return;
          if (data && data.typing) {
            el.classList.add('show');
          } else {
            el.classList.remove('show');
          }
        } catch (e) {}
      }

      document.addEventListener('DOMContentLoaded', function() {
        const inp = document.getElementById('liveInput');
        if (inp) {
          inp.addEventListener('input', function() {
            notifyTypingStatus(inp.value.trim().length > 0);
          });
          inp.addEventListener('blur', function() {
            notifyTypingStatus(false);
          });
        }
        fetchLiveMessages();
        pollOtherTyping();
        setInterval(fetchLiveMessages, 2000);
        setInterval(pollOtherTyping, 1500);
      });

      async function sendLiveText(e) {
        e.preventDefault();
        const inp = document.getElementById('liveInput');
        const text = inp.value.trim();
        if (!text) return;
        inp.value = '';
        notifyTypingStatus(false);
        await fetch(`/api/chat/${OTHER_ID}/send`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({body: text})
        });
        fetchLiveMessages();
      }

      function readFileAsDataURL(file) {
        return new Promise((resolve) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.readAsDataURL(file);
        });
      }

      async function sendMultiplePhotosDM(input) {
        const files = Array.from(input.files || []);
        if (!files.length) return;
        for (const f of files) {
          const dataUrl = await readFileAsDataURL(f);
          await fetch(`/api/chat/${OTHER_ID}/send`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({body: '', image_data: dataUrl})
          });
        }
        input.value = '';
        document.getElementById('extraTray').classList.add('d-none');
        fetchLiveMessages();
      }

      async function sendVideoDM(input) {
        const file = input.files && input.files[0];
        if (!file) return;
        const dataUrl = await readFileAsDataURL(file);
        await fetch(`/api/chat/${OTHER_ID}/send`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({body: '', video_data: dataUrl})
        });
        input.value = '';
        document.getElementById('extraTray').classList.add('d-none');
        fetchLiveMessages();
      }

      async function uploadSharedWallpaper(input) {
        const file = input.files && input.files[0];
        if (!file) return;
        const dataUrl = await readFileAsDataURL(file);
        await fetch(`/api/chat/${OTHER_ID}/wallpaper`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({image_data: dataUrl})
        });
        location.reload();
      }

      function showMediaPermGuide(reasonText) {
        const reasonEl = document.getElementById('mediaPermReason');
        if (reasonEl && reasonText) reasonEl.textContent = reasonText;
        const modalEl = document.getElementById('mediaPermModal');
        if (modalEl && window.bootstrap) {
          new bootstrap.Modal(modalEl).show();
        }
      }

      async function sendAudioFileDM(input) {
        const file = input.files && input.files[0];
        if (!file) return;
        const dataUrl = await readFileAsDataURL(file);
        await fetch(`/api/chat/${OTHER_ID}/send`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({body: '', audio_data: dataUrl})
        });
        input.value = '';
        fetchLiveMessages();
      }

      let currentFacingMode = 'user';
      const clearAudioConstraints = {
        echoCancellation: { ideal: true },
        noiseSuppression: { ideal: true },
        autoGainControl: { ideal: true },
        channelCount: { ideal: 1 }
      };

      function buildVideoConstraints(facingMode) {
        return {
          facingMode: { ideal: facingMode || currentFacingMode || 'user' },
          width: { ideal: 640 },
          height: { ideal: 480 }
        };
      }

      async function requestCallMedia(wantVideo, facingMode) {
        if (facingMode) currentFacingMode = facingMode;
        const noticeEl = document.getElementById('rtcMediaNotice');
        if (noticeEl) noticeEl.textContent = '';
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          if (noticeEl) noticeEl.textContent = 'Mic/Camera blocked on non-HTTPS URL. Call connected in fallback mode.';
          showMediaPermGuide('Live mic/camera requires HTTPS or localhost, or you can pick an audio file.');
          return null;
        }
        const mediaConstraints = {
          audio: clearAudioConstraints,
          video: wantVideo ? buildVideoConstraints(currentFacingMode) : false
        };
        try {
          const stream = await navigator.mediaDevices.getUserMedia(mediaConstraints);
          const localVid = document.getElementById('rtcLocalVideo');
          if (localVid) {
            localVid.muted = true;
            localVid.playsInline = true;
            localVid.srcObject = stream;
            localVid.play().catch(()=>{});
          }
          return stream;
        } catch (err) {
          if (wantVideo) {
            try {
              const fallbackCamStream = await navigator.mediaDevices.getUserMedia({
                audio: clearAudioConstraints,
                video: true
              });
              const localVid = document.getElementById('rtcLocalVideo');
              if (localVid) {
                localVid.muted = true;
                localVid.playsInline = true;
                localVid.srcObject = fallbackCamStream;
                localVid.play().catch(()=>{});
              }
              return fallbackCamStream;
            } catch (camErr) {
              try {
                const audioOnly = await navigator.mediaDevices.getUserMedia({
                  audio: clearAudioConstraints,
                  video: false
                });
                if (noticeEl) noticeEl.textContent = 'Camera unavailable/blocked; switched to voice-only audio.';
                return audioOnly;
              } catch (e2) {}
            }
          }
          if (noticeEl) noticeEl.textContent = 'Mic/Camera permission blocked. Call window still active without local media.';
          showMediaPermGuide('Microphone or camera permission was blocked or denied. Enable it in your browser site settings or use an audio file.');
          return null;
        }
      }

      async function flipCallCamera() {
        const noticeEl = document.getElementById('rtcMediaNotice');
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
        const nextFacing = currentFacingMode === 'user' ? 'environment' : 'user';
        try {
          const camStream = await navigator.mediaDevices.getUserMedia({
            audio: false,
            video: buildVideoConstraints(nextFacing)
          });
          const newTrack = camStream.getVideoTracks()[0];
          if (!newTrack) return;
          currentFacingMode = nextFacing;
          if (localStream) {
            localStream.getVideoTracks().forEach(t => t.stop());
            localStream.getVideoTracks().forEach(t => localStream.removeTrack(t));
            localStream.addTrack(newTrack);
          }
          if (pc) {
            const sender = pc.getSenders().find(s => s.track && s.track.kind === 'video');
            if (sender) {
              await sender.replaceTrack(newTrack);
            }
          }
          const localVid = document.getElementById('rtcLocalVideo');
          if (localVid && localStream) {
            localVid.muted = true;
            localVid.playsInline = true;
            localVid.srcObject = localStream;
            localVid.play().catch(()=>{});
          }
          if (noticeEl) {
            noticeEl.textContent = nextFacing === 'environment' ? 'Switched to back camera' : 'Switched to front camera';
          }
        } catch (err) {
          if (noticeEl) noticeEl.textContent = 'Could not flip camera on this device.';
        }
      }

      function toggleCallMic() {
        if (!localStream) return showMediaPermGuide('No active microphone stream available yet.');
        const tracks = localStream.getAudioTracks();
        if (!tracks.length) return;
        const nextEnabled = !tracks[0].enabled;
        tracks.forEach(t => { t.enabled = nextEnabled; });
        const icon = document.getElementById('rtcMicIcon');
        if (icon) icon.className = nextEnabled ? 'fas fa-microphone' : 'fas fa-microphone-slash';
      }

      function toggleCallCam() {
        if (!localStream) return showMediaPermGuide('No active camera stream available yet.');
        const tracks = localStream.getVideoTracks();
        if (!tracks.length) return showMediaPermGuide('Camera track not active on this call.');
        const nextEnabled = !tracks[0].enabled;
        tracks.forEach(t => { t.enabled = nextEnabled; });
        const icon = document.getElementById('rtcCamIcon');
        if (icon) icon.className = nextEnabled ? 'fas fa-video' : 'fas fa-video-slash';
      }

      async function toggleVoiceNote() {
        const btn = document.getElementById('voiceNoteBtn');
        if (!recordingActive) {
          if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
            showMediaPermGuide('Microphone recording requires HTTPS or localhost. You can also attach an audio file below.');
            document.getElementById('voiceFallbackInput')?.click();
            return;
          }
          try {
            const stream = await navigator.mediaDevices.getUserMedia({audio: clearAudioConstraints});
            audioChunks = [];
            mediaRecorder = new MediaRecorder(stream);
            mediaRecorder.ondataavailable = (ev) => { if (ev.data.size > 0) audioChunks.push(ev.data); };
            mediaRecorder.onstop = async () => {
              stream.getTracks().forEach(t => t.stop());
              const blob = new Blob(audioChunks, {type: mediaRecorder.mimeType || 'audio/webm'});
              const reader = new FileReader();
              reader.onload = async () => {
                await fetch(`/api/chat/${OTHER_ID}/send`, {
                  method: 'POST',
                  headers: {'Content-Type': 'application/json'},
                  body: JSON.stringify({body: '', audio_data: reader.result})
                });
                fetchLiveMessages();
              };
              reader.readAsDataURL(blob);
            };
            mediaRecorder.start();
            recordingActive = true;
            btn.classList.add('bg-success', 'text-white');
          } catch (e) {
            showMediaPermGuide('Microphone permission was denied or blocked. Allow microphone in your browser site settings or pick an audio file.');
          }
        } else {
          mediaRecorder.stop();
          recordingActive = false;
          btn.classList.remove('bg-success', 'text-white');
        }
      }

      async function deleteMsgAction(msgId, mode) {
        if (mode === 'everyone') {
          if (!confirm('Delete this message for everyone? (Only works within 48 hours of sending)')) return;
        } else {
          if (!confirm('Delete this message for you only?')) return;
        }
        const resp = await fetch(`/api/chat/message/${msgId}/delete`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({mode})
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data.ok) {
          alert(data.error || 'Could not delete message.');
          return;
        }
        const row = document.getElementById(`msg-row-${msgId}`);
        if (row) row.remove();
      }

      function startHold(msgId, isMine) {
        pressTimer = setTimeout(() => {
          deleteMsgAction(msgId, isMine ? 'everyone' : 'me');
        }, 800);
      }
      function cancelHold() { if (pressTimer) clearTimeout(pressTimer); }

      function startSpeechToText() {
        const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRec) return alert('Speech-to-Text works best in Chrome on Android/Desktop.');
        const rec = new SpeechRec();
        rec.lang = 'en-US';
        const btn = document.getElementById('sttBtn');
        btn.classList.add('bg-danger', 'text-white');
        rec.onresult = (ev) => {
          document.getElementById('liveInput').value += ' ' + ev.results[0][0].transcript;
        };
        rec.onend = () => btn.classList.remove('bg-danger', 'text-white');
        rec.start();
      }

      const rtcConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };

      function createPeerConnection(isCaller) {
        appliedCalleeIceCount = 0;
        appliedCallerIceCount = 0;
        const peer = new RTCPeerConnection(rtcConfig);
        if (localStream) {
          localStream.getTracks().forEach(track => peer.addTrack(track, localStream));
        }
        peer.ontrack = (event) => {
          const remoteEl = document.getElementById('rtcRemoteVideo');
          if (remoteEl && event.streams[0]) {
            remoteEl.srcObject = event.streams[0];
            remoteEl.muted = false;
            remoteEl.playsInline = true;
            remoteEl.play().catch(()=>{});
          }
        };
        peer.onicecandidate = async (event) => {
          if (event.candidate && activeCallSessionId) {
            await fetch(`/api/webrtc/${activeCallSessionId}/ice`, {
              method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({role: isCaller ? 'caller' : 'callee', candidate: event.candidate})
            }).catch(()=>{});
          }
        };
        return peer;
      }

      async function startWebRTCCall(callType) {
        localStream = await requestCallMedia(callType === 'video');

        document.getElementById('rtcAnswerBtn').classList.add('d-none');
        document.getElementById('rtcStatus').innerText = (callType === 'video' ? 'Video calling...' : 'Voice calling...') + ' waiting for answer';
        new bootstrap.Modal(document.getElementById('rtcCallModal')).show();

        pc = createPeerConnection(true);
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);

        const res = await fetch('/api/webrtc/start', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({callee_id: OTHER_ID, call_type: callType, offer_sdp: JSON.stringify(offer)})
        });
        const data = await res.json();
        activeCallSessionId = data.session_id;
      }

      async function answerIncomingCall() {
        if (!incomingOfferData || !activeCallSessionId) return;
        localStream = await requestCallMedia(incomingOfferData.call_type === 'video');
        pc = createPeerConnection(false);
        await pc.setRemoteDescription(new RTCSessionDescription(JSON.parse(incomingOfferData.offer_sdp)));
        const answer = await pc.createAnswer();
        await pc.setLocalDescription(answer);

        await fetch(`/api/webrtc/${activeCallSessionId}/answer`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({answer_sdp: JSON.stringify(answer)})
        });
        document.getElementById('rtcAnswerBtn').classList.add('d-none');
        document.getElementById('rtcStatus').innerText = 'Connected live!';
        startCallClock();
      }

      function startCallClock() {
        if (callClockTimer) return;
        callSec = 0;
        callClockTimer = setInterval(() => {
          callSec++;
          const m = String(Math.floor(callSec / 60)).padStart(2, '0');
          const s = String(callSec % 60).padStart(2, '0');
          document.getElementById('rtcTimer').innerText = `${m}:${s}`;
        }, 1000);
      }

      async function pollWebRTCSignals() {
        try {
          const res = await fetch(`/api/webrtc/poll/${OTHER_ID}`);
          if (!res.ok) return;
          const s = await res.json();
          if (!s.session) return;
          const sess = s.session;

          if (sess.status === 'ended') {
            if (activeCallSessionId === sess.id) hangupWebRTC(false);
            return;
          }

          if (sess.callee_id === ME_ID && sess.status === 'ringing' && !activeCallSessionId) {
            activeCallSessionId = sess.id;
            incomingOfferData = sess;
            document.getElementById('rtcStatus').innerText = `Incoming ${sess.call_type} call...`;
            document.getElementById('rtcAnswerBtn').classList.remove('d-none');
            new bootstrap.Modal(document.getElementById('rtcCallModal')).show();
          }

          if (sess.caller_id === ME_ID && sess.answer_sdp && pc && !pc.currentRemoteDescription) {
            await pc.setRemoteDescription(new RTCSessionDescription(JSON.parse(sess.answer_sdp)));
            document.getElementById('rtcStatus').innerText = 'Connected live!';
            startCallClock();
          }

          if (pc && pc.remoteDescription) {
            const remoteIceList = (sess.caller_id === ME_ID) ? (sess.callee_ice || []) : (sess.caller_ice || []);
            let cursor = (sess.caller_id === ME_ID) ? appliedCalleeIceCount : appliedCallerIceCount;
            while (cursor < remoteIceList.length) {
              await pc.addIceCandidate(new RTCIceCandidate(remoteIceList[cursor])).catch(()=>{});
              cursor++;
            }
            if (sess.caller_id === ME_ID) appliedCalleeIceCount = cursor;
            else appliedCallerIceCount = cursor;
          }
        } catch (e) {}
      }

      async function hangupWebRTC(notifyServer = true) {
        if (callClockTimer) { clearInterval(callClockTimer); callClockTimer = null; }
        if (localStream) { localStream.getTracks().forEach(t => t.stop()); localStream = null; }
        if (pc) { pc.close(); pc = null; }
        if (notifyServer && activeCallSessionId) {
          await fetch(`/api/webrtc/${activeCallSessionId}/end`, {method: 'POST'}).catch(()=>{});
        }
        activeCallSessionId = null;
        incomingOfferData = null;
        const modalEl = document.getElementById('rtcCallModal');
        const inst = bootstrap.Modal.getInstance(modalEl);
        if (inst) inst.hide();
      }

      fetchLiveMessages();
      setInterval(fetchLiveMessages, 2000);
      setInterval(pollWebRTCSignals, 1400);
    </script>
    """, user=u, other=other, pref=pref, bg_css=bg_css)
    return render_page(body, tab="chat", hide_chrome=True)

@app.route("/api/chat/<int:other_id>/wallpaper", methods=["POST"])
def api_set_shared_wallpaper(other_id):
    u = current_user()
    if not u:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    img_path = save_data_url_media(data.get("image_data"))
    pref = get_or_create_shared_pref(u.id, other_id)
    if img_path:
        pref.wallpaper = "custom"
        pref.custom_wallpaper_data = img_path
        db.session.commit()
    return jsonify({"ok": True})

_DM_TYPING_STATE = {}

@app.route("/api/chat/<int:other_id>/typing", methods=["POST", "GET"])
def api_chat_typing(other_id):
    u = current_user()
    if not u:
        return jsonify({"ok": False, "typing": False}), 401
    now_ts = datetime.utcnow().timestamp()
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        is_typing = bool(data.get("typing", True))
        if is_typing:
            _DM_TYPING_STATE[(u.id, other_id)] = now_ts + 4.0
        else:
            _DM_TYPING_STATE.pop((u.id, other_id), None)
        return jsonify({"ok": True})

    exp_ts = _DM_TYPING_STATE.get((other_id, u.id), 0.0)
    is_other_typing = now_ts < exp_ts
    return jsonify({"ok": True, "typing": is_other_typing})

@app.route("/api/chat/<int:other_id>")
def api_chat_messages(other_id):
    purge_expired_messages()
    u = current_user()
    if not u:
        return jsonify({"messages": [], "read_ids": []}), 401
    since_id = int(request.args.get("since_id", 0) or 0)
    ChatMessage.query.filter_by(sender_id=other_id, receiver_id=u.id, is_read=False).update({"is_read": True})
    db.session.commit()
    q = ChatMessage.query.filter(
        ((ChatMessage.sender_id == u.id) & (ChatMessage.receiver_id == other_id)) |
        ((ChatMessage.sender_id == other_id) & (ChatMessage.receiver_id == u.id))
    )
    if since_id > 0:
        q = q.filter(ChatMessage.id > since_id)
    all_msgs = q.order_by(ChatMessage.created_at.asc()).all()
    msgs = []
    for m in all_msgs:
        if bool(m.deleted_for_everyone):
            continue
        if m.sender_id == u.id and bool(m.deleted_for_sender):
            continue
        if m.receiver_id == u.id and bool(m.deleted_for_receiver):
            continue
        msgs.append(m)

    read_rows = ChatMessage.query.with_entities(ChatMessage.id).filter(
        ChatMessage.sender_id == u.id,
        ChatMessage.receiver_id == other_id,
        ChatMessage.is_read.is_(True),
        ChatMessage.is_deleted.is_(False),
        ChatMessage.deleted_for_everyone.is_(False),
    ).all()
    read_ids = [r[0] for r in read_rows]

    return jsonify({
        "messages": [{
            "id": m.id,
            "sender_id": m.sender_id,
            "body": m.body,
            "image_data": m.image_data,
            "video_data": m.video_data,
            "audio_data": m.audio_data,
            "is_deleted": bool(m.is_deleted or m.deleted_for_everyone),
            "is_read": bool(m.is_read),
            "time": time_ago(m.created_at)
        } for m in msgs],
        "read_ids": read_ids
    })

@app.route("/api/chat/<int:other_id>/send", methods=["POST"])
def api_chat_send(other_id):
    u = current_user()
    if not u:
        return jsonify({"error": "Not logged in"}), 401
    data = request.get_json(silent=True) or {}
    body = (data.get("body") or "").strip()
    img = save_data_url_media(data.get("image_data"))
    vid = save_data_url_media(data.get("video_data"))
    aud = save_data_url_media(data.get("audio_data"))

    pref = get_or_create_shared_pref(u.id, other_id)
    if pref and pref.disappear_seconds:
        pref.disappear_seconds = 0
    exp = None

    msg = ChatMessage(
        sender_id=u.id, receiver_id=other_id, body=body or None,
        image_data=img, video_data=vid, audio_data=aud, expires_at=exp
    )
    db.session.add(msg)
    db.session.commit()
    return jsonify({"ok": True, "id": msg.id})

@app.route("/api/chat/message/<int:msg_id>/delete", methods=["POST"])
def api_delete_msg(msg_id):
    u = current_user()
    if not u:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    m = db.session.get(ChatMessage, msg_id)
    if not m or (m.sender_id != u.id and m.receiver_id != u.id):
        return jsonify({"ok": False, "error": "Message not found"}), 404

    payload = request.get_json(silent=True) or {}
    mode = (payload.get("mode") or request.args.get("mode") or "").strip().lower()
    if not mode:
        mode = "everyone" if payload.get("delete_for_everyone") else "me"

    if mode == "everyone":
        if m.sender_id != u.id:
            return jsonify({"ok": False, "error": "Only the sender can delete for everyone."}), 403
        created = m.created_at or datetime.utcnow()
        age = datetime.utcnow() - created
        if age > timedelta(hours=48):
            return jsonify({
                "ok": False,
                "expired_window": True,
                "error": "Delete for everyone is only available within 48 hours. Use Delete for me instead."
            }), 400
        m.deleted_for_everyone = True
        m.is_deleted = True
        m.body = None
        m.image_data = None
        m.video_data = None
        m.audio_data = None
        db.session.commit()
        return jsonify({"ok": True, "mode": "everyone"})

    if m.sender_id == u.id:
        m.deleted_for_sender = True
    if m.receiver_id == u.id:
        m.deleted_for_receiver = True
    db.session.commit()
    return jsonify({"ok": True, "mode": "me"})

@app.route("/chat/<int:other_id>/pref")
def chat_pref(other_id):
    u = current_user()
    if u:
        pref = get_or_create_shared_pref(u.id, other_id)
        if "wp" in request.args:
            pref.wallpaper = request.args["wp"]
            if request.args["wp"] != "custom":
                pref.custom_wallpaper_data = None
        if "disp" in request.args:
            pref.disappear_seconds = int(request.args["disp"])
        db.session.commit()
    return redirect(url_for("chat_thread", other_id=other_id))

@app.route("/chat/<int:other_id>/clear")
def chat_clear(other_id):
    u = current_user()
    if u:
        ChatMessage.query.filter(
            ((ChatMessage.sender_id == u.id) & (ChatMessage.receiver_id == other_id)) |
            ((ChatMessage.sender_id == other_id) & (ChatMessage.receiver_id == u.id))
        ).delete()
        db.session.commit()
        flash("Chat cleared.")
    return redirect(url_for("chat_thread", other_id=other_id))

# ==================== WEBRTC SIGNALING ROUTES ====================
@app.route("/api/webrtc/incoming")
def webrtc_incoming():
    u = current_user()
    if not u:
        return jsonify({"incoming": None}), 401
    cutoff = datetime.utcnow() - timedelta(seconds=60)
    sess = (
        WebRTCSession.query.filter(
            WebRTCSession.callee_id == u.id,
            WebRTCSession.status == "ringing",
            WebRTCSession.updated_at >= cutoff,
        )
        .order_by(WebRTCSession.id.desc())
        .first()
    )
    if not sess:
        return jsonify({"incoming": None})
    caller = db.session.get(User, sess.caller_id)
    return jsonify({
        "incoming": {
            "session_id": sess.id,
            "caller_id": sess.caller_id,
            "caller_name": caller.full_name if caller else f"User {sess.caller_id}",
            "call_type": sess.call_type,
            "status": sess.status,
        }
    })

@app.route("/api/webrtc/start", methods=["POST"])
def webrtc_start():
    u = current_user()
    if not u:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    sess = WebRTCSession(
        caller_id=u.id,
        callee_id=int(data.get("callee_id", 0)),
        call_type=data.get("call_type", "audio"),
        status="ringing",
        offer_sdp=data.get("offer_sdp"),
        updated_at=datetime.utcnow()
    )
    db.session.add(sess)
    db.session.commit()
    return jsonify({"session_id": sess.id})

@app.route("/api/webrtc/<int:sess_id>/answer", methods=["POST"])
def webrtc_answer(sess_id):
    u = current_user()
    sess = db.session.get(WebRTCSession, sess_id)
    if u and sess and sess.callee_id == u.id:
        data = request.get_json(silent=True) or {}
        sess.answer_sdp = data.get("answer_sdp")
        sess.status = "active"
        sess.updated_at = datetime.utcnow()
        db.session.commit()
    return jsonify({"ok": True})

@app.route("/api/webrtc/<int:sess_id>/ice", methods=["POST"])
def webrtc_ice(sess_id):
    u = current_user()
    sess = db.session.get(WebRTCSession, sess_id)
    if u and sess:
        data = request.get_json(silent=True) or {}
        role = data.get("role")
        cand = data.get("candidate")
        if cand:
            if role == "caller" and sess.caller_id == u.id:
                arr = json.loads(sess.caller_ice or "[]")
                arr.append(cand)
                sess.caller_ice = json.dumps(arr)
            elif role == "callee" and sess.callee_id == u.id:
                arr = json.loads(sess.callee_ice or "[]")
                arr.append(cand)
                sess.callee_ice = json.dumps(arr)
            sess.updated_at = datetime.utcnow()
            db.session.commit()
    return jsonify({"ok": True})

@app.route("/api/webrtc/<int:sess_id>/end", methods=["POST"])
def webrtc_end(sess_id):
    sess = db.session.get(WebRTCSession, sess_id)
    if sess:
        sess.status = "ended"
        sess.updated_at = datetime.utcnow()
        db.session.commit()
    return jsonify({"ok": True})

@app.route("/api/webrtc/poll/<int:other_id>")
def webrtc_poll(other_id):
    u = current_user()
    if not u:
        return jsonify({"session": None}), 401
    sess = WebRTCSession.query.filter(
        ((WebRTCSession.caller_id == u.id) & (WebRTCSession.callee_id == other_id)) |
        ((WebRTCSession.caller_id == other_id) & (WebRTCSession.callee_id == u.id))
    ).order_by(WebRTCSession.id.desc()).first()
    if not sess:
        return jsonify({"session": None})
    return jsonify({
        "session": {
            "id": sess.id,
            "caller_id": sess.caller_id,
            "callee_id": sess.callee_id,
            "call_type": sess.call_type,
            "status": sess.status,
            "offer_sdp": sess.offer_sdp,
            "answer_sdp": sess.answer_sdp,
            "caller_ice": json.loads(sess.caller_ice or "[]"),
            "callee_ice": json.loads(sess.callee_ice or "[]"),
        }
    })

# ==================== 3. MARKETPLACE TAB ====================
@app.route("/market", methods=["GET", "POST"])
def market():
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        currency = request.form.get("currency", "USD")
        price = float(request.form.get("price", 0))
        area = request.form.get("area", u.city).strip()
        category = request.form.get("category", "Phones & Tech")
        desc = request.form.get("description", "").strip()
        img = save_uploaded_file(request.files.get("photo"), default_ext=".jpg")
        if title and price > 0:
            db.session.add(MarketItem(seller_id=u.id, title=title, currency=currency, price=price,
                                      area=area, category=category, description=desc, image_data=img))
            db.session.commit()
            flash("Item listed on Marketplace!")
        return redirect(url_for("market"))

    items = MarketItem.query.order_by(MarketItem.is_featured.desc(), MarketItem.created_at.desc()).all()
    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex justify-content-between align-items-center mb-3">
        <div><h5 class="fw-bold mb-0">Marketplace</h5><small class="text-muted">USD & LRD Dual Currency • Verified Vendors</small></div>
        <button class="btn btn-primary btn-sm rounded-pill fw-bold" data-bs-toggle="modal" data-bs-target="#sellModal">+ Sell</button>
      </div>
      {% for item in items %}
      <div class="bg-white rounded-4 p-3 mb-3 shadow-sm {{ 'border border-warning border-2' if item.is_featured else '' }}">
        <div class="d-flex justify-content-between align-items-start">
          <div>
            {% if item.is_featured %}<span class="badge bg-warning text-dark mb-1">Featured</span>{% endif %}
            <span class="badge bg-light text-primary border mb-1">{{ item.category }}</span>
            <h6 class="fw-bold mb-1">{{ item.title }}</h6>
          </div>
          <div class="fw-bold text-success small">{{ dual_price(item.currency, item.price) }}</div>
        </div>
        {% if (item.image_data or item.image_url) and not data_saver %}
          {% set m_img = item.image_data if item.image_data else item.image_url %}
          <img src="{{ m_img }}" class="post-media mb-2" onclick="openPhotoViewer(this.src, 'market-{{ item.id }}.jpg')" />
        {% endif %}
        <p class="small text-muted mb-2">{{ item.description }}</p>
        <div class="d-flex justify-content-between align-items-center pt-2 border-top">
          <small class="text-muted"><i class="fas fa-map-marker-alt text-danger"></i> {{ item.area }} • {{ item.seller.full_name }}</small>
          {% if item.seller_id != user.id %}
            <a href="{{ url_for('chat_thread', other_id=item.seller_id) }}" class="btn btn-sm btn-primary rounded-pill fw-semibold">Message Seller</a>
          {% endif %}
        </div>
      </div>
      {% endfor %}
    </div>
    <div class="modal fade" id="sellModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header border-0 pb-0"><h6 class="fw-bold">Sell on Marketplace</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            <form method="post" enctype="multipart/form-data">
              <input type="text" name="title" class="form-control mb-2" placeholder="Item Title" required />
              <div class="row g-2 mb-2">
                <div class="col-4"><select name="currency" class="form-select"><option value="USD">USD ($)</option><option value="LRD">LRD (L$)</option></select></div>
                <div class="col-8"><input type="number" step="0.01" name="price" class="form-control" placeholder="Price" required /></div>
              </div>
              <input type="text" name="area" class="form-control mb-2" value="{{ user.city }}" required />
              <textarea name="description" rows="2" class="form-control mb-2" placeholder="Details..." required></textarea>
              <input type="file" name="photo" accept="image/*" class="form-control form-control-sm mb-3" />
              <button class="btn btn-primary w-100 fw-bold">Publish</button>
            </form>
          </div>
        </div>
      </div>
    </div>
    """, user=u, items=items)
    return render_page(body, tab="market")

# ==================== 4. NATIONAL WASSCE EXAM HALL SIMULATOR ====================
# ==================== BOOKS LIBRARY & IN-APP READER ====================
BLUE_LITE_BOOKS = [
    {
        "id": "bl-1",
        "title": "Foundations of Everyday Physics",
        "author": "Samuel K. Mensah",
        "category": "Science",
        "summary": "Clear, practical chapters on motion, forces, energy, electricity, and waves.",
        "chapters": [
            {
                "heading": "Chapter 1: Motion, Speed, and Force",
                "body": (
                    "Motion describes how an object changes position over time relative to a reference point. "
                    "Average speed is the total distance traveled divided by the time taken, while velocity includes direction. "
                    "A force is a push or pull that can start motion, stop motion, or change an object's direction or shape.\n\n"
                    "Newton's first law reminds us that an object stays at rest or moves at a constant velocity unless an unbalanced force acts on it. "
                    "When a net force acts on a mass, acceleration increases with stronger force and decreases with greater mass."
                )
            },
            {
                "heading": "Chapter 2: Work, Power, and Simple Machines",
                "body": (
                    "In physics, work happens when a force moves an object in the direction of the force. "
                    "Power measures how fast work is done or how quickly energy is transferred.\n\n"
                    "Levers, pulleys, and inclined planes do not create free energy, but they trade distance for smaller input force, "
                    "making heavy lifting and everyday tasks much easier."
                )
            }
        ]
    },
    {
        "id": "bl-2",
        "title": "West Africa & Modern Civics",
        "author": "Grace T. Wreh",
        "category": "History & Civics",
        "summary": "Readable overview of trade routes, civic institutions, constitutions, and community leadership.",
        "chapters": [
            {
                "heading": "Chapter 1: Trade, Culture, and Coastal Connections",
                "body": (
                    "For centuries, West African communities connected inland regions and coastal ports through trade, agriculture, craftwork, and storytelling. "
                    "Markets served not only as places to exchange goods, but also as hubs where news, skills, and ideas spread across towns.\n\n"
                    "Understanding local history helps citizens see how past decisions and institutions shape present-day opportunities."
                )
            },
            {
                "heading": "Chapter 2: Rights, Responsibilities, and Public Service",
                "body": (
                    "A healthy society balances individual rights with shared responsibilities. "
                    "Citizens participate through informed voting, community service, respecting public resources, and holding leaders accountable."
                )
            }
        ]
    },
    {
        "id": "bl-3",
        "title": "How Networks & the Web Work",
        "author": "Icee M. Williams",
        "category": "Technology",
        "summary": "A plain-English guide to IP addresses, HTTP requests, browsers, and keeping connected apps fast.",
        "chapters": [
            {
                "heading": "Chapter 1: Clients, Servers, and Requests",
                "body": (
                    "When you open a webpage or send a chat message, your browser or phone acts as a client sending a request over a network to a server. "
                    "The server checks your session, reads or updates data, and sends back a response such as HTML or JSON.\n\n"
                    "Fast apps keep payloads light, cache repeat data, and handle slow or intermittent connections gracefully."
                )
            },
            {
                "heading": "Chapter 2: Basics of Safe Connections",
                "body": (
                    "Every connection has trust boundaries. Validating inputs on the server, protecting user sessions, "
                    "and keeping software updated are foundational habits for anyone building or using web tools."
                )
            }
        ]
    },
    {
        "id": "bl-4",
        "title": "Stories from the Rainy Season",
        "author": "Amara J. Kollie",
        "category": "Literature",
        "summary": "Short uplifting stories about family, determination, friendship, and turning challenges into growth.",
        "chapters": [
            {
                "heading": "Story 1: The Lantern on Broad Street",
                "body": (
                    "When evening rain drummed hard against the tin roof, Kojo sat beside a warm lamp finishing his notes for the next morning. "
                    "Progress rarely comes from one dramatic leap; usually it comes from showing up page after page even when tired.\n\n"
                    "By dawn, the clouds thinned and the street outside looked fresh and full of possibility."
                )
            },
            {
                "heading": "Story 2: Building Together",
                "body": (
                    "A small group of neighbors pooled their tools and time to fix a broken footbridge before school started. "
                    "What seemed impossible alone became straightforward when everyone shared the load."
                )
            }
        ]
    }
]

def _search_external_books(query_str):
    q = (query_str or "").strip()
    if not q:
        return []
    results = []
    encoded = urllib.parse.quote(q)

    # 1. Gutendex (Project Gutenberg public domain books with plain-text / HTML reader support)
    try:
        g_url = f"https://gutendex.com/books?search={encoded}"
        req = urllib.request.Request(g_url, headers={"User-Agent": "BlueLiteLibrary/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            g_data = json.loads(resp.read().decode("utf-8"))
            for item in (g_data.get("results") or [])[:8]:
                authors = ", ".join(a.get("name", "") for a in (item.get("authors") or []) if a.get("name")) or "Unknown Author"
                formats = item.get("formats") or {}
                txt_url = (
                    formats.get("text/plain; charset=utf-8")
                    or formats.get("text/plain; charset=us-ascii")
                    or formats.get("text/plain")
                    or ""
                )
                html_url = formats.get("text/html; charset=utf-8") or formats.get("text/html") or ""
                cover = formats.get("image/jpeg") or ""
                gid = item.get("id")
                results.append({
                    "id": f"pg-{gid}",
                    "title": item.get("title") or "Untitled",
                    "author": authors,
                    "category": "Classic / Public Domain",
                    "summary": "Free public domain book via Project Gutenberg.",
                    "cover": cover,
                    "reader_api": f"/api/book/gutenberg/{gid}" if txt_url else "",
                    "external_url": html_url or txt_url or f"https://www.gutenberg.org/ebooks/{gid}"
                })
    except Exception:
        pass

    # 2. Open Library search fallback/supplement
    if len(results) < 6:
        try:
            ol_url = f"https://openlibrary.org/search.json?q={encoded}&limit=6"
            req = urllib.request.Request(ol_url, headers={"User-Agent": "BlueLiteLibrary/1.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                ol_data = json.loads(resp.read().decode("utf-8"))
                for doc in (ol_data.get("docs") or [])[:6]:
                    title = doc.get("title") or "Untitled"
                    authors = ", ".join((doc.get("author_name") or [])[:2]) or "Unknown Author"
                    cover_i = doc.get("cover_i")
                    cover = f"https://covers.openlibrary.org/b/id/{cover_i}-M.jpg" if cover_i else ""
                    key = doc.get("key") or ""
                    ol_link = f"https://openlibrary.org{key}" if key else "https://openlibrary.org"
                    results.append({
                        "id": f"ol-{key.strip('/').replace('/', '-')}",
                        "title": title,
                        "author": authors,
                        "category": "Open Library",
                        "summary": f"First published: {doc.get('first_publish_year') or 'N/A'}.",
                        "cover": cover,
                        "reader_api": "",
                        "external_url": ol_link
                    })
        except Exception:
            pass

    return results[:10]

@app.route("/api/book/gutenberg/<int:book_id>")
def api_gutenberg_text(book_id):
    u = current_user()
    if not u:
        return jsonify({"ok": False, "error": "Unauthorized"}), 401
    try:
        meta_url = f"https://gutendex.com/books/{book_id}"
        req = urllib.request.Request(meta_url, headers={"User-Agent": "BlueLiteLibrary/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        formats = meta.get("formats") or {}
        txt_url = (
            formats.get("text/plain; charset=utf-8")
            or formats.get("text/plain; charset=us-ascii")
            or formats.get("text/plain")
        )
        if not txt_url:
            return jsonify({"ok": False, "error": "Plain text version not available for in-app reader."}), 404
        t_req = urllib.request.Request(txt_url, headers={"User-Agent": "BlueLiteLibrary/1.0"})
        with urllib.request.urlopen(t_req, timeout=8) as t_resp:
            raw_txt = t_resp.read().decode("utf-8", errors="replace")
        # Trim very huge books for fast mobile/laptop rendering while keeping plenty to read
        excerpt = raw_txt[:45000]
        return jsonify({
            "ok": True,
            "title": meta.get("title") or f"Book #{book_id}",
            "text": excerpt,
            "truncated": len(raw_txt) > 45000
        })
    except Exception as e:
        return jsonify({"ok": False, "error": f"Could not load book text: {e}"}), 500

@app.route("/learn", methods=["GET"])
def learn():
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    q = (request.args.get("q") or "").strip()
    cat = (request.args.get("cat") or "All").strip()
    read_id = (request.args.get("read") or "").strip()
    try:
        ch_idx = max(0, int(request.args.get("ch", 0) or 0))
    except ValueError:
        ch_idx = 0
    selected_book = next((b for b in BLUE_LITE_BOOKS if b["id"] == read_id), None)
    active_chapter = None
    if selected_book and selected_book.get("chapters"):
        ch_idx = min(ch_idx, len(selected_book["chapters"]) - 1)
        active_chapter = selected_book["chapters"][ch_idx]
    q_low = q.lower()

    local_matches = []
    for b in BLUE_LITE_BOOKS:
        cat_ok = (cat == "All" or not cat or b["category"].lower() == cat.lower())
        q_ok = (
            not q_low
            or q_low in b["title"].lower()
            or q_low in b["author"].lower()
            or q_low in b["category"].lower()
            or q_low in b["summary"].lower()
            or any(q_low in ch["body"].lower() or q_low in ch["heading"].lower() for ch in b["chapters"])
        )
        if cat_ok and q_ok:
            local_matches.append(b)

    external_matches = _search_external_books(q) if q else []
    categories = ["All", "Science", "History & Civics", "Technology", "Literature"]

    body = render_template_string("""
    <style>
      .book-card { background: #fff; border-radius: 16px; padding: 14px; box-shadow: 0 2px 8px rgba(15,23,42,0.06); margin-bottom: 12px; }
      .book-badge { font-size: 0.7rem; font-weight: 600; padding: 3px 9px; border-radius: 999px; background: #eff6ff; color: #1d4ed8; display: inline-block; }
      .reader-box { background: #fffdf7; color: #1e293b; border: 1px solid #e2e8f0; border-radius: 14px; padding: 16px; max-height: 62vh; overflow-y: auto; line-height: 1.65; white-space: pre-line; }
    </style>

    <div class="p-3 pb-5">
      <div class="d-flex justify-content-between align-items-center mb-2">
        <div>
          <h5 class="fw-bold mb-0"><i class="fas fa-book text-primary me-1"></i> Books Library</h5>
          <small class="text-muted">Search books and read directly inside Blue Lite</small>
        </div>
      </div>

      <form method="get" action="{{ url_for('learn') }}" class="mb-2">
        <div class="input-group">
          <input type="text" name="q" value="{{ q }}" class="form-control rounded-start-pill" placeholder="Search book title, author, or topic..." />
          {% if cat and cat != 'All' %}<input type="hidden" name="cat" value="{{ cat }}" />{% endif %}
          <button type="submit" class="btn btn-primary rounded-end-pill px-3"><i class="fas fa-search"></i></button>
        </div>
      </form>

      <div class="d-flex gap-1 overflow-auto pb-2 mb-3">
        {% for c in categories %}
          <a href="{{ url_for('learn', q=q, cat=c if c != 'All' else None) }}"
             class="btn btn-sm rounded-pill px-3 {{ 'btn-primary' if (cat == c or (c == 'All' and not cat)) else 'btn-light border' }}"
             style="white-space: nowrap;">{{ c }}</a>
        {% endfor %}
        {% if q or (cat and cat != 'All') %}
          <a href="{{ url_for('learn') }}" class="btn btn-sm btn-outline-secondary rounded-pill px-2" style="white-space: nowrap;">Clear</a>
        {% endif %}
      </div>

      <h6 class="fw-bold text-secondary small text-uppercase mb-2">
        {{ 'Matching Blue Lite Books' if q else 'Featured Books in Blue Lite' }} ({{ local_matches|length }})
      </h6>

      {% if local_matches %}
        {% for b in local_matches %}
          <div class="book-card">
            <div class="d-flex justify-content-between align-items-start gap-2">
              <div>
                <span class="book-badge mb-1">{{ b.category }}</span>
                <div class="fw-bold fs-6">{{ b.title }}</div>
                <div class="text-muted small mb-1">by {{ b.author }}</div>
              </div>
              <a href="{{ url_for('learn', read=b.id, q=q if q else None, cat=cat if cat and cat != 'All' else None) }}"
                 class="btn btn-sm btn-primary rounded-pill px-3 text-decoration-none">
                <i class="fas fa-book-open me-1"></i> Read
              </a>
            </div>
            <p class="small text-secondary mb-0 mt-1">{{ b.summary }}</p>
          </div>
        {% endfor %}
      {% else %}
        <div class="bg-white rounded-4 p-3 text-center text-muted small mb-3">
          No built-in books matched "{{ q }}". Check external search results below or clear filters.
        </div>
      {% endif %}

      {% if q %}
        <h6 class="fw-bold text-secondary small text-uppercase mt-3 mb-2">
          More Books Found Online for "{{ q }}" ({{ external_matches|length }})
        </h6>
        {% if external_matches %}
          {% for eb in external_matches %}
            <div class="book-card">
              <div class="d-flex gap-3 align-items-start">
                {% if eb.cover %}
                  <img src="{{ eb.cover }}" alt="{{ eb.title }}" style="width:52px; height:74px; object-fit:cover; border-radius:8px; flex-shrink:0;" />
                {% endif %}
                <div class="flex-grow-1">
                  <span class="book-badge mb-1">{{ eb.category }}</span>
                  <div class="fw-bold small">{{ eb.title }}</div>
                  <div class="text-muted" style="font-size:0.78rem;">by {{ eb.author }}</div>
                  <div class="text-secondary mt-1" style="font-size:0.76rem;">{{ eb.summary }}</div>
                  <div class="d-flex flex-wrap gap-2 mt-2">
                    {% if eb.reader_api %}
                      <button type="button" class="btn btn-sm btn-primary rounded-pill py-0 px-2" style="font-size:0.76rem;"
                              data-title="{{ eb.title|e }}" data-api="{{ eb.reader_api }}" onclick="openGutenbergBook(this)">
                        <i class="fas fa-book-reader me-1"></i> Read Here
                      </button>
                    {% endif %}
                    {% if eb.external_url %}
                      <a href="{{ eb.external_url }}" target="_blank" rel="noopener"
                         class="btn btn-sm btn-outline-primary rounded-pill py-0 px-2" style="font-size:0.76rem;">
                        Open Source <i class="fas fa-external-link-alt ms-1"></i>
                      </a>
                    {% endif %}
                  </div>
                </div>
              </div>
            </div>
          {% endfor %}
        {% else %}
          <div class="bg-white rounded-4 p-3 text-center text-muted small">
            No extra online books found right now.
          </div>
        {% endif %}
      {% endif %}
    </div>

    {% if selected_book %}
    <div id="activeBookReader" class="card border-primary shadow-sm rounded-4 mx-3 mb-3">
      <div class="card-header bg-white d-flex justify-content-between align-items-center rounded-top-4">
        <div>
          <div class="fw-bold mb-0" id="readerBookTitle">{{ selected_book.title }}</div>
          <small class="text-muted" id="readerBookAuthor">by {{ selected_book.author }}</small>
        </div>
        <div class="d-flex align-items-center gap-1">
          <button type="button" class="btn btn-sm btn-light border" onclick="adjustReaderFont(-2)" title="Smaller text">A-</button>
          <button type="button" class="btn btn-sm btn-light border" onclick="adjustReaderFont(2)" title="Larger text">A+</button>
          <a href="{{ url_for('learn', q=q if q else None, cat=cat if cat and cat != 'All' else None) }}"
             class="btn btn-sm btn-outline-secondary rounded-pill px-2 text-decoration-none">Close</a>
        </div>
      </div>
      <div class="card-body">
        <div id="readerChapterBar" class="d-flex flex-wrap gap-1 mb-2">
          {% for ch in selected_book.chapters %}
            <a href="{{ url_for('learn', read=selected_book.id, ch=loop.index0, q=q if q else None, cat=cat if cat and cat != 'All' else None) }}"
               class="btn btn-sm rounded-pill text-decoration-none {{ 'btn-primary' if loop.index0 == ch_idx else 'btn-outline-secondary' }}">
              Ch. {{ loop.index }}
            </a>
          {% endfor %}
        </div>
        <div id="readerContent" class="reader-box" style="font-size: 16px;">
          {% if active_chapter %}
            <div class="fw-bold mb-2">{{ active_chapter.heading }}</div>
            <div>{{ active_chapter.body }}</div>
          {% endif %}
        </div>
      </div>
    </div>
    <script>
      let readerFontPx = 16;
      function adjustReaderFont(delta) {
        readerFontPx = Math.max(13, Math.min(24, readerFontPx + delta));
        const box = document.getElementById('readerContent');
        if (box) box.style.fontSize = readerFontPx + 'px';
      }
      document.addEventListener('DOMContentLoaded', function() {
        const panel = document.getElementById('activeBookReader');
        if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    </script>
    {% endif %}
    <script>
      let readerFontPx = 16;

      function getLocalBooks() {
        try {
          const el = document.getElementById('localBooksData');
          return el ? JSON.parse(el.textContent) : [];
        } catch (e) {
          return [];
        }
      }

      function adjustReaderFont(delta) {
        readerFontPx = Math.max(13, Math.min(24, readerFontPx + delta));
        const box = document.getElementById('readerContent');
        if (box) box.style.fontSize = readerFontPx + 'px';
      }

      function closeBookReader() {
        const panel = document.getElementById('activeBookReader');
        if (panel) panel.style.display = 'none';
      }

      function showReaderPanel() {
        const panel = document.getElementById('activeBookReader');
        if (panel) {
          panel.style.display = 'block';
          panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }

      function renderChapterText(heading, bodyText) {
        const box = document.getElementById('readerContent');
        if (!box) return;
        box.innerHTML = '';
        const hEl = document.createElement('div');
        hEl.className = 'fw-bold mb-2';
        hEl.textContent = heading || '';
        const bEl = document.createElement('div');
        bEl.textContent = bodyText || '';
        box.appendChild(hEl);
        box.appendChild(bEl);
        box.scrollTop = 0;
      }

      function selectBookChapter(bookId, chapIdx, activeBtn) {
        const books = getLocalBooks();
        const book = books.find(b => b.id === bookId);
        if (!book || !book.chapters || !book.chapters[chapIdx]) return;
        const bar = document.getElementById('readerChapterBar');
        if (bar) {
          bar.querySelectorAll('button').forEach(x => {
            x.className = 'btn btn-sm rounded-pill btn-outline-secondary';
          });
        }
        if (activeBtn) {
          activeBtn.className = 'btn btn-sm rounded-pill btn-primary';
        }
        const ch = book.chapters[chapIdx];
        renderChapterText(ch.heading, ch.body);
      }

      function openLocalBook(bookId) {
        const books = getLocalBooks();
        const book = books.find(b => b.id === bookId);
        if (!book) return;
        document.getElementById('readerBookTitle').textContent = book.title;
        document.getElementById('readerBookAuthor').textContent = 'by ' + book.author;

        const bar = document.getElementById('readerChapterBar');
        bar.innerHTML = '';
        (book.chapters || []).forEach((ch, idx) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'btn btn-sm rounded-pill ' + (idx === 0 ? 'btn-primary' : 'btn-outline-secondary');
          btn.textContent = 'Ch. ' + (idx + 1);
          btn.onclick = () => selectBookChapter(book.id, idx, btn);
          bar.appendChild(btn);
        });

        if (book.chapters && book.chapters.length) {
          renderChapterText(book.chapters[0].heading, book.chapters[0].body);
        }
        showReaderPanel();
      }

      async function openGutenbergBook(btn) {
        const title = btn.dataset.title || 'Book';
        const apiUrl = btn.dataset.api;
        document.getElementById('readerBookTitle').textContent = title;
        document.getElementById('readerBookAuthor').textContent = 'Project Gutenberg Reader';
        document.getElementById('readerChapterBar').innerHTML = '';
        document.getElementById('readerContent').textContent = 'Loading book text...';
        showReaderPanel();
        try {
          const res = await fetch(apiUrl);
          const data = await res.json();
          if (!res.ok || !data.ok) {
            document.getElementById('readerContent').textContent = data.error || 'Unable to load text.';
            return;
          }
          let txt = data.text || '';
          if (data.truncated) {
            txt += '\n\n--- Preview limit reached in reader ---';
          }
          document.getElementById('readerContent').textContent = txt;
        } catch (e) {
          document.getElementById('readerContent').textContent = 'Error loading book text.';
        }
      }
    </script>
    """, q=q, cat=cat, categories=categories, local_matches=local_matches,
       external_matches=external_matches, selected_book=selected_book, ch_idx=ch_idx, active_chapter=active_chapter)
    return render_page(body, tab="learn")

# ==================== 5. MENU, CREATE CUSTOM AI, SAVED, BIRTHDAYS & SETTINGS ====================
@app.route("/create-ai", methods=["GET", "POST"])
def create_ai_page():
    u = current_user()
    if not u:
        return redirect(url_for("login"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        persona = request.form.get("persona", "").strip()
        avatar = save_uploaded_file(request.files.get("ai_avatar"), default_ext=".jpg")
        if name and persona:
            bot = CustomAI(owner_id=u.id, name=name, persona=persona, avatar_data=avatar)
            db.session.add(bot)
            db.session.commit()
            db.session.add(AIChatMessage(
                user_id=u.id, ai_bot_id=bot.id, sender="ai",
                body=f"Hi! I'm {bot.name}. Ready to help with: {bot.persona[:120]}"
            ))
            db.session.commit()
            flash(f"Custom AI '{name}' created and added to your Chat list!")
            return redirect(url_for("ai_chat", bot_id=bot.id))

    bots = CustomAI.query.filter_by(owner_id=u.id).order_by(CustomAI.created_at.desc()).all()
    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex align-items-center gap-2 mb-3">
        <a href="{{ url_for('menu_page') }}" class="btn btn-sm btn-light"><i class="fas fa-arrow-left"></i></a>
        <h5 class="fw-bold mb-0">Create Your Own AI</h5>
      </div>

      <form method="post" enctype="multipart/form-data" class="bg-white rounded-4 p-3 shadow-sm mb-3">
        <label class="small fw-semibold">AI Name</label>
        <input type="text" name="name" class="form-control mb-2" placeholder="e.g., WASSCE Coach, Creative Writer, Tech Buddy" required />

        <label class="small fw-semibold">AI Personality & Instructions</label>
        <textarea name="persona" rows="3" class="form-control mb-2" placeholder="Tell your AI how to answer, what style to use, or what subject it specializes in..." required></textarea>

        <label class="small fw-semibold">AI Profile Picture</label>
        <input type="file" name="ai_avatar" accept="image/*" class="form-control form-control-sm mb-3" />

        <button class="btn btn-primary w-100 fw-bold rounded-pill">Create & Add to Chat</button>
      </form>

      <h6 class="fw-bold px-1 mb-2">Your Custom AIs ({{ bots|length }})</h6>
      {% for b in bots %}
      <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex justify-content-between align-items-center">
        <div class="d-flex align-items-center gap-2">
          <div class="avatar-circle" style="background: {{ b.avatar_color }};">
            {% if b.avatar_data %}<img src="{{ b.avatar_data }}" />{% else %}{{ b.name[0]|upper }}{% endif %}
          </div>
          <div>
            <div class="fw-bold">{{ b.name }}</div>
            <small class="text-muted">{{ b.persona[:75] }}</small>
          </div>
        </div>
        <a href="{{ url_for('ai_chat', bot_id=b.id) }}" class="btn btn-sm btn-primary rounded-pill">Chat</a>
      </div>
      {% else %}
      <p class="small text-muted px-1">No custom AIs created yet.</p>
      {% endfor %}
    </div>
    """, bots=bots)
    return render_page(body, tab="menu")

@app.route("/menu")
def menu_page():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    other_accounts = User.query.filter(User.id != u.id).all()
    saved_posts = SavedPost.query.filter_by(user_id=u.id).all()
    birthdays = User.query.all()
    custom_ai_count = CustomAI.query.filter_by(owner_id=u.id).count()

    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h4 class="fw-bolder mb-0">Menu</h4>
        <button class="icon-btn" data-bs-toggle="modal" data-bs-target="#searchModal"><i class="fas fa-search"></i></button>
      </div>

      <a href="{{ url_for('profile') }}" class="text-decoration-none">
        <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex align-items-center justify-content-between">
          <div class="d-flex align-items-center gap-2">
            <div class="avatar-circle" style="width:42px; height:42px; background: {{ user.avatar_color }};">
              {% if user.avatar_data %}<img src="{{ user.avatar_data }}" />{% elif user.avatar_url %}<img src="{{ user.avatar_url }}" />{% else %}{{ user.full_name[0]|upper }}{% endif %}
            </div>
            <div>
              <div class="fw-bold">{{ user.full_name }}</div>
              <small class="text-muted">View your profile</small>
            </div>
          </div>
          <i class="fas fa-chevron-down text-muted"></i>
        </div>
      </a>

      <div class="bg-white rounded-4 p-3 mb-3 shadow-sm">
        <div class="fw-semibold small mb-2"><i class="fas fa-users text-primary me-1"></i> Switch account</div>
        <div class="d-flex gap-2 overflow-auto">
          {% for acc in other_accounts %}
            <a href="{{ url_for('switch_account', uid=acc.id) }}" class="btn btn-sm btn-light border rounded-pill text-nowrap">
              {{ acc.full_name.split()[0] }} (@{{ acc.username }})
            </a>
          {% endfor %}
          <a href="{{ url_for('add_account') }}" class="btn btn-sm btn-primary rounded-pill text-nowrap">
            <i class="fas fa-user-plus me-1"></i>Add Account
          </a>
        </div>
      </div>

      <div class="row g-2 mb-3">
        <div class="col-6">
          <a href="{{ url_for('create_ai_page') }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm border border-primary border-opacity-25">
            <i class="fas fa-robot text-primary fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Create AI ({{ custom_ai_count }})</span>
          </a>
        </div>
        <div class="col-6">
          <a href="{{ url_for('ai_chat', bot_id=0) }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm">
            <i class="fas fa-wand-magic-sparkles fs-5 mb-1 d-block" style="color:#7c3aed;"></i>
            <span class="fw-semibold small">Blue AI</span>
          </a>
        </div>
        <div class="col-6">
          <a href="{{ url_for('chat_list') }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm">
            <i class="fas fa-comment-dots text-primary fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Messages</span>
          </a>
        </div>
        <div class="col-6">
          <a href="{{ url_for('friends_page') }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm">
            <i class="fas fa-user-friends text-primary fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Friends</span>
          </a>
        </div>
        <div class="col-6">
          <a href="{{ url_for('home', filter='videos') }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm">
            <i class="fas fa-clapperboard text-danger fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Reels & Videos</span>
          </a>
        </div>
        <div class="col-6">
          <a href="{{ url_for('market') }}" class="bg-white rounded-4 p-3 d-block text-decoration-none shadow-sm">
            <i class="fas fa-store text-info fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Marketplace</span>
          </a>
        </div>
        <div class="col-6">
          <button class="bg-white rounded-4 p-3 w-100 text-start border-0 shadow-sm" data-bs-toggle="modal" data-bs-target="#savedModal">
            <i class="fas fa-bookmark fs-5 mb-1 d-block" style="color:#7c3aed;"></i>
            <span class="fw-semibold small">Saved ({{ saved_posts|length }})</span>
          </button>
        </div>
        <div class="col-6">
          <button class="bg-white rounded-4 p-3 w-100 text-start border-0 shadow-sm" data-bs-toggle="modal" data-bs-target="#bdayModal">
            <i class="fas fa-birthday-cake text-primary fs-5 mb-1 d-block"></i>
            <span class="fw-semibold small">Birthdays</span>
          </button>
        </div>
      </div>

      <h6 class="fw-bold mb-2 px-1"><i class="fas fa-cog text-secondary me-1"></i> Settings & privacy</h6>
      <div class="bg-white rounded-4 shadow-sm overflow-hidden mb-3">
        <a href="{{ url_for('settings_page') }}" class="d-flex justify-content-between align-items-center p-3 text-decoration-none border-bottom">
          <span><i class="fas fa-user-cog text-secondary me-2"></i> <strong>Settings</strong></span>
          <i class="fas fa-chevron-right text-muted small"></i>
        </a>
        <a href="{{ url_for('toggle_dark') }}" class="d-flex justify-content-between align-items-center p-3 text-decoration-none border-bottom">
          <span><i class="fas fa-moon text-secondary me-2"></i> <strong>Dark mode</strong></span>
          <span class="badge {{ 'bg-primary' if dark_mode else 'bg-secondary' }}">{{ 'ON' if dark_mode else 'OFF' }}</span>
        </a>
        <a href="{{ url_for('settings_page') }}" class="d-flex justify-content-between align-items-center p-3 text-decoration-none border-bottom">
          <span><i class="fas fa-language text-secondary me-2"></i> <strong>Language</strong></span>
          <small class="text-muted">{{ user.language }}</small>
        </a>
        <a href="{{ url_for('toggle_data_saver') }}" class="d-flex justify-content-between align-items-center p-3 text-decoration-none border-bottom">
          <span><i class="fas fa-exchange-alt text-secondary me-2"></i> <strong>Data saver</strong></span>
          <span class="badge {{ 'bg-warning text-dark' if data_saver else 'bg-secondary' }}">{{ 'ON' if data_saver else 'OFF' }}</span>
        </a>
        <a href="{{ url_for('clear_space') }}" class="d-flex justify-content-between align-items-center p-3 text-decoration-none">
          <span><i class="fas fa-broom text-secondary me-2"></i> <strong>Clear space</strong></span>
          <small class="text-primary fw-semibold">Free up</small>
        </a>
      </div>

      <a href="{{ url_for('logout') }}" class="btn btn-danger w-100 fw-bold rounded-pill">Log Out</a>
    </div>

    <div class="modal fade" id="savedModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header"><h6 class="modal-title fw-bold">Saved Items</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            {% for sp in saved_posts %}
              <div class="border-bottom pb-2 mb-2 small"><strong>{{ sp.post.user.full_name }}:</strong> {{ sp.post.content[:110] }}</div>
            {% else %}<p class="text-muted small">No saved posts yet.</p>{% endfor %}
          </div>
        </div>
      </div>
    </div>

    <div class="modal fade" id="bdayModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header"><h6 class="modal-title fw-bold">Community Birthdays</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            {% for b in birthdays %}
              <div class="d-flex justify-content-between small border-bottom py-2">
                <strong>{{ b.full_name }}</strong>
                <span class="text-muted">{{ b.birthday }}</span>
              </div>
            {% endfor %}
          </div>
        </div>
      </div>
    </div>
    """, user=u, other_accounts=other_accounts, saved_posts=saved_posts,
       birthdays=birthdays, custom_ai_count=custom_ai_count)
    return render_page(body, tab="menu")

@app.route("/clear-space")
def clear_space():
    session.pop("data_saver", None)
    flash("Cleared temporary cache & freed space!")
    return redirect(url_for("menu_page"))

@app.route("/friends")
def friends_page():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    incoming = Friendship.query.filter_by(receiver_id=u.id, status="pending").all()
    outgoing_ids = {f.receiver_id for f in Friendship.query.filter_by(requester_id=u.id, status="pending").all()}
    accepted_ids = friend_ids_for(u.id)
    all_people = User.query.filter(User.id != u.id).order_by(User.id.desc()).all()

    body = render_template_string("""
    <div class="p-3">
      <h5 class="fw-bold mb-1">Friends & People Worldwide</h5>
      <p class="small text-muted mb-3">Send friend requests across Liberia and around the world</p>
      {% for req in incoming %}
      <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex justify-content-between align-items-center">
        <div><strong>{{ req.requester.full_name }}</strong><div class="small text-muted">{{ req.requester.city }}</div></div>
        <div class="d-flex gap-1">
          <a href="{{ url_for('respond_friend', req_id=req.id, decision='accept') }}" class="btn btn-sm btn-primary rounded-pill">Confirm</a>
          <a href="{{ url_for('respond_friend', req_id=req.id, decision='decline') }}" class="btn btn-sm btn-light rounded-pill">Delete</a>
        </div>
      </div>
      {% endfor %}

      {% for p in all_people %}
      <div class="bg-white rounded-4 p-3 mb-2 shadow-sm d-flex justify-content-between align-items-center">
        <div class="d-flex align-items-center gap-2">
          <div class="avatar-circle" style="background: {{ p.avatar_color }};">
            {% if p.avatar_data %}<img src="{{ p.avatar_data }}" />{% elif p.avatar_url %}<img src="{{ p.avatar_url }}" />{% else %}{{ p.full_name[0]|upper }}{% endif %}
            {% if is_online(p) %}<span class="online-dot"></span>{% endif %}
          </div>
          <div>
            <div class="fw-bold">{{ p.full_name }} {% if p.is_verified %}<i class="fas fa-check-circle text-primary small"></i>{% endif %}</div>
            <small class="text-muted">{{ p.city }}</small>
          </div>
        </div>
        {% if p.id in accepted_ids %}
          <a href="{{ url_for('chat_thread', other_id=p.id) }}" class="btn btn-sm btn-light text-primary fw-semibold rounded-pill">Live Chat</a>
        {% elif p.id in outgoing_ids %}
          <span class="badge bg-secondary rounded-pill">Requested</span>
        {% else %}
          <a href="{{ url_for('send_friend_req', target_id=p.id) }}" class="btn btn-sm btn-primary rounded-pill">Add Friend</a>
        {% endif %}
      </div>
      {% endfor %}
    </div>
    """, incoming=incoming, all_people=all_people, accepted_ids=accepted_ids, outgoing_ids=outgoing_ids)
    return render_page(body, tab="home")

@app.route("/friends/request/<int:target_id>")
def send_friend_req(target_id):
    u = current_user()
    if u and u.id != target_id:
        ex = Friendship.query.filter(
            ((Friendship.requester_id == u.id) & (Friendship.receiver_id == target_id)) |
            ((Friendship.requester_id == target_id) & (Friendship.receiver_id == u.id))
        ).first()
        if not ex:
            db.session.add(Friendship(requester_id=u.id, receiver_id=target_id, status="pending"))
            notify(target_id, f"{u.full_name} sent you a friend request.")
            db.session.commit()
            flash("Friend request sent!")
    return redirect(request.referrer or url_for("friends_page"))

@app.route("/friends/respond/<int:req_id>/<decision>")
def respond_friend(req_id, decision):
    u = current_user()
    req = db.session.get(Friendship, req_id)
    if u and req and req.receiver_id == u.id:
        if decision == "accept":
            req.status = "accepted"
            notify(req.requester_id, f"{u.full_name} accepted your friend request!")
        else:
            db.session.delete(req)
        db.session.commit()
    return redirect(url_for("friends_page"))

@app.route("/notifications")
def notifications():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    items = Notification.query.filter_by(user_id=u.id).order_by(Notification.created_at.desc()).all()
    Notification.query.filter_by(user_id=u.id, is_read=False).update({"is_read": True})
    db.session.commit()
    body = render_template_string("""
    <div class="p-3">
      <h5 class="fw-bold mb-3">Notifications</h5>
      {% for n in items %}
        <div class="bg-white p-3 rounded-4 mb-2 shadow-sm d-flex justify-content-between"><span class="small">{{ n.text }}</span><small class="text-muted">{{ time_ago(n.created_at) }}</small></div>
      {% else %}<p class="text-muted small">No notifications yet.</p>{% endfor %}
    </div>
    """, items=items)
    return render_page(body, tab="home")

@app.route("/profile")
def profile():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    my_posts = Post.query.filter_by(user_id=u.id).all()
    friends_count = len(friend_ids_for(u.id))
    body = render_template_string("""
    <div class="p-3">
      <div class="bg-white rounded-4 p-4 text-center shadow-sm mb-3">
        <div class="position-relative d-inline-block mb-2">
          <div class="avatar-circle mx-auto" style="width:80px; height:80px; font-size:1.8rem; background: {{ user.avatar_color }};">
            {% if user.avatar_data %}<img src="{{ user.avatar_data }}" />{% elif user.avatar_url %}<img src="{{ user.avatar_url }}" />{% else %}{{ user.full_name[0]|upper }}{% endif %}
          </div>
          <button class="btn btn-sm btn-primary rounded-circle position-absolute bottom-0 end-0" style="width:28px; height:28px; padding:0;" data-bs-toggle="modal" data-bs-target="#editProfileModal">
            <i class="fas fa-camera" style="font-size:0.75rem;"></i>
          </button>
        </div>
        <h5 class="fw-bold mb-0">{{ user.full_name }} {% if user.is_verified %}<i class="fas fa-check-circle text-primary small"></i>{% endif %}</h5>
        <div class="small text-muted mb-2">@{{ user.username }} • {{ user.city }}</div>
        <p class="small mb-3">{{ user.bio }}</p>
        <div class="d-flex justify-content-around border-top pt-3">
          <div><div class="fw-bold">{{ my_posts|length }}</div><small class="text-muted">Posts</small></div>
          <div><div class="fw-bold">{{ friends_count }}</div><small class="text-muted">Friends</small></div>
          <div><div class="fw-bold text-primary">{{ user.blue_points }}</div><small class="text-muted">Study Points</small></div>
        </div>
        <div class="d-flex justify-content-center gap-2 mt-3">
          <button class="btn btn-primary btn-sm rounded-pill px-3" data-bs-toggle="modal" data-bs-target="#editProfileModal">Edit Profile</button>
          <a href="{{ url_for('settings_page') }}" class="btn btn-light border btn-sm rounded-pill px-3">Settings & Privacy</a>
        </div>
      </div>
    </div>
    <div class="modal fade" id="editProfileModal" tabindex="-1">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content rounded-4">
          <div class="modal-header border-0 pb-0"><h6 class="fw-bold">Edit Profile & Photo</h6><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
          <div class="modal-body">
            <form action="{{ url_for('edit_profile') }}" method="post" enctype="multipart/form-data">
              <label class="small fw-semibold">Upload Real Profile Picture</label>
              <input type="file" name="avatar_photo" accept="image/*" class="form-control form-control-sm mb-2" />
              <input type="text" name="full_name" value="{{ user.full_name }}" class="form-control mb-2" required />
              <input type="text" name="city" value="{{ user.city }}" class="form-control mb-2" required />
              <textarea name="bio" rows="2" class="form-control mb-3">{{ user.bio }}</textarea>
              <button class="btn btn-primary w-100 fw-bold">Save Changes</button>
            </form>
          </div>
        </div>
      </div>
    </div>
    """, user=u, my_posts=my_posts, friends_count=friends_count)
    return render_page(body, tab="menu")

@app.route("/profile/edit", methods=["POST"])
def edit_profile():
    u = current_user()
    if u:
        u.full_name = request.form.get("full_name", u.full_name).strip()
        u.city = request.form.get("city", u.city).strip()
        u.bio = request.form.get("bio", u.bio).strip()
        photo = save_uploaded_file(request.files.get("avatar_photo"), default_ext=".jpg")
        if photo:
            u.avatar_data = photo
        db.session.commit()
        flash("Profile updated!")
    return redirect(url_for("profile"))

@app.route("/settings", methods=["GET", "POST"])
def settings_page():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    if request.method == "POST":
        u.default_privacy = request.form.get("default_privacy", "Public")
        u.friend_req_privacy = request.form.get("friend_req_privacy", "Everyone")
        u.language = request.form.get("language", "English")
        u.show_active_status = bool(request.form.get("show_active_status"))
        new_pw = request.form.get("new_password", "").strip()
        if new_pw:
            u.password_hash = generate_password_hash(new_pw)
        db.session.commit()
        flash("Settings & privacy saved!")
        return redirect(url_for("settings_page"))

    body = render_template_string("""
    <div class="p-3">
      <div class="d-flex align-items-center gap-2 mb-3">
        <a href="{{ url_for('menu_page') }}" class="btn btn-sm btn-light"><i class="fas fa-arrow-left"></i></a>
        <h5 class="fw-bold mb-0">Settings & Privacy</h5>
      </div>
      <form method="post" class="bg-white rounded-4 p-3 shadow-sm mb-3">
        <label class="small fw-semibold">Default Post Audience</label>
        <select name="default_privacy" class="form-select mb-2">
          <option value="Public" {{ 'selected' if user.default_privacy == 'Public' else '' }}>🌎 Public</option>
          <option value="Friends" {{ 'selected' if user.default_privacy == 'Friends' else '' }}>👥 Friends Only</option>
          <option value="Only Me" {{ 'selected' if user.default_privacy == 'Only Me' else '' }}>🔒 Only Me</option>
        </select>
        <label class="small fw-semibold">Who can send friend requests?</label>
        <select name="friend_req_privacy" class="form-select mb-2">
          <option value="Everyone">Everyone Worldwide</option>
          <option value="Friends of Friends">Friends of Friends</option>
        </select>
        <label class="small fw-semibold">App Language</label>
        <select name="language" class="form-select mb-3">
          <option value="English" {{ 'selected' if user.language == 'English' else '' }}>English</option>
          <option value="French" {{ 'selected' if user.language == 'French' else '' }}>French</option>
          <option value="Kreyol / Pidgin" {{ 'selected' if user.language == 'Kreyol / Pidgin' else '' }}>Kreyol / Pidgin</option>
        </select>
        <div class="form-check form-switch mb-3">
          <input class="form-check-input" type="checkbox" name="show_active_status" id="actSw" {{ 'checked' if user.show_active_status else '' }}>
          <label class="form-check-label small fw-semibold" for="actSw">Show Active Status (Green Dot)</label>
        </div>
        <input type="password" name="new_password" class="form-control mb-3" placeholder="New password (optional)" />
        <button class="btn btn-primary w-100 fw-bold rounded-pill">Save Preferences</button>
      </form>
      <a href="{{ url_for('logout') }}" class="btn btn-danger w-100 fw-bold rounded-pill">Log Out</a>
    </div>
    """, user=u)
    return render_page(body, tab="menu")

@app.route("/search")
def search():
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    q = request.args.get("q", "").strip()
    users = User.query.filter((User.full_name.ilike(f"%{q}%")) | (User.city.ilike(f"%{q}%"))).all() if q else []
    videos = Post.query.filter(((Post.video_data.isnot(None)) | (Post.video_url.isnot(None))) & ((Post.content.ilike(f"%{q}%")) | (Post.tags.ilike(f"%{q}%")))).all() if q else []
    body = render_template_string("""
    <div class="p-3">
      <h6 class="fw-bold mb-3">Search Results for "{{ q }}"</h6>
      <div class="fw-bold small text-muted mb-1">People ({{ users|length }})</div>
      {% for p in users %}
        <div class="bg-white p-2 px-3 rounded-3 mb-2 d-flex justify-content-between align-items-center">
          <span><strong>{{ p.full_name }}</strong> <small class="text-muted">({{ p.city }})</small></span>
          <a href="{{ url_for('chat_thread', other_id=p.id) }}" class="btn btn-sm btn-primary rounded-pill">Live Chat</a>
        </div>
      {% endfor %}
      <div class="fw-bold small text-muted mt-3 mb-1">Videos ({{ videos|length }})</div>
      {% for v in videos %}
        <div class="bg-white p-2 px-3 rounded-3 mb-2">
          <div class="small fw-bold mb-1">{{ v.content[:80] }}</div>
          <a href="{{ url_for('home', filter='videos', vq=q) }}" class="btn btn-sm btn-outline-primary rounded-pill">Watch in Video Feed</a>
        </div>
      {% endfor %}
    </div>
    """, q=q, users=users, videos=videos)
    return render_page(body, tab="home")

with app.app_context():
    db.create_all()
    ensure_chat_delete_columns()
    seed_data()


@app.route("/api/restore-session", methods=["POST"])
def api_restore_session():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    uid = verify_restore_token(token)
    if not uid:
        return jsonify({"ok": False, "clear": True}), 401
    user = db.session.get(User, uid)
    if not user:
        return jsonify({"ok": False, "clear": True}), 401
    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"ok": True})


@app.route("/creator-videos/<int:uid>")
def creator_videos(uid):
    u = current_user()
    if not u:
        return redirect(url_for("login"))
    creator = db.session.get(User, uid)
    if not creator:
        flash("Creator not found.")
        return redirect(url_for("home", filter="videos"))
    creator_posts = (
        Post.query.filter(
            Post.user_id == creator.id,
            (Post.video_data.isnot(None)) | (Post.video_url.isnot(None))
        )
        .order_by(Post.id.desc())
        .all()
    )
    body = render_template_string("""
    <div class="p-3 bl-video-feed">
      <div class="bg-white rounded-4 p-3 mb-3 shadow-sm d-flex justify-content-between align-items-center">
        <div>
          <h6 class="fw-bold mb-0"><i class="fas fa-video text-primary me-1"></i>{{ creator.full_name }}'s Videos</h6>
          <small class="text-muted">@{{ creator.username }} · {{ creator_posts|length }} uploaded</small>
        </div>
        <a href="{{ url_for('home', filter='videos') }}" class="btn btn-sm btn-light rounded-pill">All Videos</a>
      </div>

      {% for vp in creator_posts %}
      {% set vsrc = vp.video_data or vp.video_url %}
      <div class="bg-white rounded-4 p-3 mb-3 shadow-sm bl-video-card" id="video-{{ vp.id }}">
        <div class="small fw-semibold mb-2">{{ vp.content or "Uploaded video" }}</div>
        <video class="w-100 rounded-3 bg-dark bl-auto-video" controls playsinline preload="metadata" src="{{ vsrc }}"></video>
        <div class="d-flex flex-wrap gap-2 mt-2">
          <button type="button" class="btn btn-sm btn-primary rounded-pill bl-play-only-btn">
            <i class="fas fa-play me-1"></i>Play Only This
          </button>
          <a href="{{ vsrc }}" download="bluelite_video_{{ vp.id }}.mp4" class="btn btn-sm btn-outline-secondary rounded-pill">
            <i class="fas fa-download me-1"></i>Download
          </a>
          <button type="button" class="btn btn-sm btn-outline-primary rounded-pill bl-copy-link-btn" data-share-url="{{ request.url_root.rstrip('/') }}{{ url_for('creator_videos', uid=creator.id) }}#video-{{ vp.id }}">
            <i class="fas fa-link me-1"></i>Copy Link
          </button>
        </div>
      </div>
      {% else %}
      <div class="bg-white rounded-4 p-4 text-center text-muted small">No videos uploaded by {{ creator.full_name }} yet.</div>
      {% endfor %}
    </div>
    """, creator=creator, creator_posts=creator_posts)
    return render_page(body, tab="home")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
