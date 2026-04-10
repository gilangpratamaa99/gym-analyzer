import os, json, sqlite3, base64, bcrypt, uuid
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
import anthropic

# ── Config ────────────────────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "gymanalyzer-secret-change-in-prod")

UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), "uploads")
ALLOWED_IMG   = {"png", "jpg", "jpeg", "webp", "heic"}
ALLOWED_DOC   = {"png", "jpg", "jpeg", "webp", "pdf"}
MAX_MB        = 15

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

login_manager = LoginManager(app)
login_manager.login_view = "login"

DB_PATH = os.path.join(os.path.dirname(__file__), "gym.db")

# ── Database ──────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            email    TEXT    UNIQUE NOT NULL,
            name     TEXT    NOT NULL,
            password TEXT    NOT NULL,
            created  TEXT    DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS analyses (
            id           TEXT    PRIMARY KEY,
            user_id      INTEGER NOT NULL,
            created      TEXT    DEFAULT (datetime('now')),
            body_photo   TEXT,
            inbody_photo TEXT,
            inbody_data  TEXT,
            result_json  TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        """)

init_db()

# ── User model ────────────────────────────────────────────────────────
class User(UserMixin):
    def __init__(self, row):
        self.id    = row["id"]
        self.email = row["email"]
        self.name  = row["name"]

@login_manager.user_loader
def load_user(user_id):
    db  = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return User(row) if row else None

# ── Helpers ───────────────────────────────────────────────────────────
def allowed_file(filename, allowed):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed

def save_upload(file, prefix):
    ext      = file.filename.rsplit(".", 1)[1].lower()
    fname    = f"{prefix}_{uuid.uuid4().hex[:8]}.{ext}"
    path     = os.path.join(UPLOAD_FOLDER, fname)
    file.save(path)
    return fname

def img_to_b64(path):
    ext_map = {"jpg":"jpeg","jpeg":"jpeg","png":"png","webp":"webp"}
    ext     = path.rsplit(".", 1)[-1].lower()
    mt      = f"image/{ext_map.get(ext, 'jpeg')}"
    with open(path, "rb") as f:
        data = base64.standard_b64encode(f.read()).decode()
    return mt, data

# ── Claude Analysis ───────────────────────────────────────────────────
def analyze_with_claude(body_photo_path, inbody_path, inbody_text, user_name):
    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

    content = []

    # Instruksi sistem
    system_prompt = """Kamu adalah ahli fitness dan nutrisi profesional.
Tugas kamu adalah menganalisa kondisi tubuh seseorang berdasarkan foto tubuh dan/atau data InBody yang diberikan.
Berikan analisa dalam format JSON yang terstruktur dengan field berikut:
{
  "ringkasan": "ringkasan kondisi tubuh 2-3 kalimat",
  "komposisi": {
    "tipe_tubuh": "misalnya: Ectomorph / Mesomorph / Endomorph / Kombinasi",
    "estimasi_lemak": "persentase estimasi atau dari InBody",
    "estimasi_massa_otot": "keterangan",
    "postur": "keterangan postur dari foto",
    "area_prioritas": ["area1", "area2"]
  },
  "skor": {
    "keseimbangan_otot": 7,
    "proporsi_tubuh": 6,
    "estimasi_kebugaran": 6
  },
  "program_latihan": {
    "fokus_utama": "keterangan",
    "jadwal_mingguan": [
      {"hari": "Senin", "tipe": "Push", "latihan": ["Exercise 1 (4x8-10)", "Exercise 2 (3x12)"]},
      {"hari": "Selasa", "tipe": "Pull", "latihan": ["Exercise 1", "Exercise 2"]},
      {"hari": "Rabu", "tipe": "Cardio/Rest", "latihan": ["30 mnt jalan cepat"]},
      {"hari": "Kamis", "tipe": "Legs", "latihan": []},
      {"hari": "Jumat", "tipe": "Bahu+Core", "latihan": []},
      {"hari": "Sabtu", "tipe": "Cardio", "latihan": []},
      {"hari": "Minggu", "tipe": "Rest", "latihan": []}
    ],
    "tips_latihan": ["tip1", "tip2", "tip3"]
  },
  "pola_makan": {
    "kalori_target": "estimasi TDEE dan target",
    "protein_target": "gram per hari",
    "karbohidrat": "keterangan",
    "lemak": "keterangan",
    "makanan_dianjurkan": ["makanan1", "makanan2"],
    "makanan_dihindari": ["makanan1", "makanan2"],
    "jadwal_makan": ["sarapan", "pre-workout", "post-workout", "makan malam"],
    "suplemen_opsional": ["suplemen1", "suplemen2"]
  },
  "catatan_khusus": ["catatan1", "catatan2"]
}
PENTING: Kembalikan HANYA JSON valid, tanpa teks lain, tanpa markdown code block."""

    # Pesan utama
    text_parts = [f"Nama member: {user_name}\n\n"]

    if inbody_text:
        text_parts.append(f"Data InBody / Komposisi Tubuh yang diinput manual:\n{inbody_text}\n\n")

    if body_photo_path and os.path.exists(body_photo_path):
        text_parts.append("Foto tubuh member terlampir. Analisa postur, proporsi, dan area yang perlu prioritas.\n")
        mt, b64 = img_to_b64(body_photo_path)
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": mt, "data": b64}
        })

    if inbody_path and os.path.exists(inbody_path) and inbody_path != body_photo_path:
        text_parts.append("Foto hasil InBody / laporan komposisi tubuh terlampir.\n")
        mt, b64 = img_to_b64(inbody_path)
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": mt, "data": b64}
        })

    text_parts.append("\nBerikan analisa lengkap dalam format JSON sesuai instruksi.")
    content.append({"type": "text", "text": "".join(text_parts)})

    response = client.messages.create(
        model  = "claude-opus-4-6",
        max_tokens = 4096,
        system = system_prompt,
        messages   = [{"role": "user", "content": content}]
    )

    raw = response.content[0].text.strip()
    # Hapus markdown fence kalau ada
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.rsplit("```", 1)[0].strip()

    return json.loads(raw)

# ── Auth Routes ────────────────────────────────────────────────────────
@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))

@app.route("/login", methods=["GET","POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email    = request.form.get("email","").strip().lower()
        password = request.form.get("password","")
        db  = get_db()
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row and bcrypt.checkpw(password.encode(), row["password"].encode()):
            login_user(User(row), remember=True)
            return redirect(url_for("dashboard"))
        flash("Email atau password salah.", "error")
    return render_template("login.html")

@app.route("/register", methods=["GET","POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        name     = request.form.get("name","").strip()
        email    = request.form.get("email","").strip().lower()
        password = request.form.get("password","")
        confirm  = request.form.get("confirm","")
        if not name or not email or not password:
            flash("Semua field harus diisi.", "error")
        elif password != confirm:
            flash("Password tidak cocok.", "error")
        elif len(password) < 6:
            flash("Password minimal 6 karakter.", "error")
        else:
            hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
            try:
                db = get_db()
                db.execute("INSERT INTO users (email,name,password) VALUES (?,?,?)", (email,name,hashed))
                db.commit()
                flash("Akun berhasil dibuat! Silakan login.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Email sudah terdaftar.", "error")
    return render_template("register.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

# ── Dashboard ─────────────────────────────────────────────────────────
@app.route("/dashboard")
@login_required
def dashboard():
    db   = get_db()
    rows = db.execute(
        "SELECT id,created,result_json FROM analyses WHERE user_id=? ORDER BY created DESC",
        (current_user.id,)
    ).fetchall()
    analyses = []
    for r in rows:
        result = json.loads(r["result_json"]) if r["result_json"] else {}
        analyses.append({
            "id":      r["id"],
            "created": r["created"],
            "ringkasan": result.get("ringkasan","—")[:120] if result else "—"
        })
    return render_template("dashboard.html", analyses=analyses)

# ── Upload & Analyze ──────────────────────────────────────────────────
@app.route("/upload", methods=["GET","POST"])
@login_required
def upload():
    if request.method == "POST":
        body_file   = request.files.get("body_photo")
        inbody_file = request.files.get("inbody_photo")
        inbody_text = request.form.get("inbody_text","").strip()

        body_fname   = None
        inbody_fname = None
        errors       = []

        if not body_file or body_file.filename == "":
            errors.append("Foto tubuh wajib diunggah.")
        elif not allowed_file(body_file.filename, ALLOWED_IMG):
            errors.append("Format foto tubuh tidak didukung (gunakan JPG/PNG/WEBP).")
        else:
            body_fname = save_upload(body_file, "body")

        if inbody_file and inbody_file.filename != "":
            if not allowed_file(inbody_file.filename, ALLOWED_DOC):
                errors.append("Format hasil InBody tidak didukung (gunakan JPG/PNG/WEBP).")
            else:
                inbody_fname = save_upload(inbody_file, "inbody")

        if not body_fname and not inbody_fname and not inbody_text:
            errors.append("Minimal upload foto tubuh atau masukkan data InBody.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("upload.html")

        # Jalankan analisa
        body_path   = os.path.join(UPLOAD_FOLDER, body_fname)   if body_fname   else None
        inbody_path = os.path.join(UPLOAD_FOLDER, inbody_fname) if inbody_fname else None

        try:
            result = analyze_with_claude(body_path, inbody_path, inbody_text, current_user.name)
        except Exception as e:
            flash(f"Gagal melakukan analisa: {str(e)}", "error")
            return render_template("upload.html")

        # Simpan ke DB
        aid = uuid.uuid4().hex
        db  = get_db()
        db.execute(
            "INSERT INTO analyses (id,user_id,body_photo,inbody_photo,inbody_data,result_json) VALUES (?,?,?,?,?,?)",
            (aid, current_user.id, body_fname, inbody_fname, inbody_text, json.dumps(result, ensure_ascii=False))
        )
        db.commit()
        return redirect(url_for("analysis", aid=aid))

    return render_template("upload.html")

# ── Analysis Result ───────────────────────────────────────────────────
@app.route("/analysis/<aid>")
@login_required
def analysis(aid):
    db  = get_db()
    row = db.execute(
        "SELECT * FROM analyses WHERE id=? AND user_id=?",
        (aid, current_user.id)
    ).fetchone()
    if not row:
        flash("Analisa tidak ditemukan atau Anda tidak memiliki akses.", "error")
        return redirect(url_for("dashboard"))
    result = json.loads(row["result_json"]) if row["result_json"] else {}
    return render_template("analysis.html", analysis=row, result=result)

# ── Muscle Map (preserved from original) ─────────────────────────────
@app.route("/muscle-map")
@login_required
def muscle_map():
    return render_template("muscle_map.html")

# ── Delete Analysis ───────────────────────────────────────────────────
@app.route("/analysis/<aid>/delete", methods=["POST"])
@login_required
def delete_analysis(aid):
    db  = get_db()
    row = db.execute("SELECT * FROM analyses WHERE id=? AND user_id=?", (aid, current_user.id)).fetchone()
    if row:
        for fname in [row["body_photo"], row["inbody_photo"]]:
            if fname:
                path = os.path.join(UPLOAD_FOLDER, fname)
                if os.path.exists(path):
                    os.remove(path)
        db.execute("DELETE FROM analyses WHERE id=?", (aid,))
        db.commit()
        flash("Analisa berhasil dihapus.", "success")
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    app.run(debug=True, port=5050)
