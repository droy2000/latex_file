import os
import re
import sys
import json
import time
import shutil
import socket
import sqlite3
import threading
import subprocess
from contextlib import closing
from flask import Flask, request, jsonify, send_from_directory
import gdrive_sync
from flask import Flask, request, jsonify, send_from_directory, redirect
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    BUNDLE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    BUNDLE_DIR = APP_DIR

app = Flask(__name__)
compile_lock = threading.Lock()

DB_FILE = os.path.join(APP_DIR, "bms_data.db")
OLD_JSON_FILE = os.path.join(APP_DIR, "data.json")
TEX_FILE = os.path.join(APP_DIR, "bms_tests.tex")
MAIN_TEX = os.path.join(APP_DIR, "main.tex")
MAIN_PDF = os.path.join(APP_DIR, "main.pdf")
IMG_DIR = os.path.join(APP_DIR, "images")
os.makedirs(IMG_DIR, exist_ok=True)

bundled_tex = os.path.join(BUNDLE_DIR, "main.tex")
if not os.path.exists(MAIN_TEX) and os.path.exists(bundled_tex):
    shutil.copyfile(bundled_tex, MAIN_TEX)


def get_conn():
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db():
    with closing(get_conn()) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS requirements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS test_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id TEXT NOT NULL,
                tc_id TEXT NOT NULL,
                setup TEXT NOT NULL DEFAULT '',
                setup_img TEXT NOT NULL DEFAULT '',
                initial_cond TEXT NOT NULL DEFAULT '',
                procedure TEXT NOT NULL DEFAULT '',
                expected TEXT NOT NULL DEFAULT '',
                acceptance TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                approval TEXT NOT NULL DEFAULT '',
                evidence TEXT NOT NULL DEFAULT '',
                evidence_img TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_tests_req_id ON test_cases(req_id);
            CREATE INDEX IF NOT EXISTS idx_tests_status ON test_cases(status);
            CREATE INDEX IF NOT EXISTS idx_tests_tc_id ON test_cases(tc_id);
        """)

        # Auto-migrate existing data.json if SQLite is empty
        req_count = conn.execute("SELECT COUNT(*) FROM requirements").fetchone()[0]
        tc_count = conn.execute("SELECT COUNT(*) FROM test_cases").fetchone()[0]
        if req_count == 0 and tc_count == 0 and os.path.exists(OLD_JSON_FILE):
            try:
                with open(OLD_JSON_FILE, "r", encoding="utf-8") as f:
                    old = json.load(f)
                old_reqs = old.get("requirements", []) if isinstance(old, dict) else []
                old_tests = old.get("tests", []) if isinstance(old, dict) else (old if isinstance(old, list) else [])

                for r in old_reqs:
                    conn.execute(
                        "INSERT OR IGNORE INTO requirements (req_id, title, description) VALUES (?, ?, ?)",
                        (r.get("reqId", ""), r.get("title", ""), r.get("description", "")),
                    )
                for t in old_tests:
                    conn.execute(
                        """INSERT INTO test_cases
                           (req_id, tc_id, setup, setup_img, initial_cond, procedure, expected, acceptance, status, approval, evidence, evidence_img)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            t.get("reqId", ""), t.get("tcId", ""), t.get("setup", ""), t.get("setupImg", ""),
                            t.get("initialCond", ""), t.get("procedure", ""), t.get("expected", ""),
                            t.get("acceptance", ""), t.get("status", "PENDING"), t.get("approval", ""),
                            t.get("evidence", ""), t.get("evidenceImg", ""),
                        ),
                    )
                os.replace(OLD_JSON_FILE, OLD_JSON_FILE + ".migrated")
                print(f"[MIGRATED] Imported {len(old_reqs)} requirements and {len(old_tests)} tests into SQLite.")
            except Exception as e:
                print(f"[WARN] Could not migrate data.json: {e}")


# Initialize on import (required for Render/Gunicorn and local runs)
gdrive_sync.sync_down(DB_FILE, IMG_DIR)
init_db()


def serialize_req(r):
    return {
        "id": r["id"],
        "reqId": r["req_id"],
        "title": r["title"],
        "description": r["description"],
    }


def serialize_test(t):
    return {
        "id": t["id"],
        "reqId": t["req_id"],
        "tcId": t["tc_id"],
        "setup": t["setup"],
        "setupImg": t["setup_img"],
        "initialCond": t["initial_cond"],
        "procedure": t["procedure"],
        "expected": t["expected"],
        "acceptance": t["acceptance"],
        "status": t["status"],
        "approval": t["approval"],
        "evidence": t["evidence"],
        "evidenceImg": t["evidence_img"],
    }


def find_pdflatex():
    exe = shutil.which("pdflatex")
    if exe:
        return exe
    fallback = os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Programs", "MiKTeX", "miktex", "bin", "x64", "pdflatex.exe"
    )
    return fallback if os.path.exists(fallback) else "pdflatex"


def check_latex():
    exe = find_pdflatex()
    try:
        proc = subprocess.run(
            [exe, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
        )
        first_line = (proc.stdout or "").strip().splitlines()[0] if proc.stdout else ""
        if proc.returncode == 0:
            return {"ok": True, "path": exe, "version": first_line}
        return {"ok": False, "path": exe, "error": first_line or "pdflatex failed"}
    except FileNotFoundError:
        return {"ok": False, "path": exe, "error": "pdflatex.exe not found (install MiKTeX)."}
    except Exception as e:
        return {"ok": False, "path": exe, "error": str(e)}


def get_wifi_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def save_image(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    _, ext = os.path.splitext(file_storage.filename)
    ext = ext.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".pdf"}:
        raise ValueError("Only .png, .jpg, .jpeg, or .pdf images are supported.")
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(file_storage.filename)[0])
    filename = f"{int(time.time())}_{stem}{ext}"
    saved_path = os.path.join(IMG_DIR, filename)
    file_storage.save(saved_path)
    try:
        gdrive_sync.upload_image(saved_path, filename)
    except Exception as e:
        print(f"[GDRIVE ERR] Image upload failed: {e}")
    return f"images/{filename}"


def tex_text(s):
    replacements = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
        "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
        "<": r"\textless{}", ">": r"\textgreater{}",
        "°": r"$^\circ$", "±": r"$\pm$", "≤": r"$\le$", "≥": r"$\ge$",
    }
    pattern = re.compile("|".join(re.escape(k) for k in replacements))
    escaped = pattern.sub(lambda m: replacements[m.group(0)], str(s or "").strip())
    return re.sub(r"(\r?\n)+", lambda m: " \\newline ", escaped)


def status_tex(st):
    if st == "PASS":
        return r"\cellcolor{green!15}\textbf{\textcolor{green!50!black}{PASS}}"
    if st == "FAIL":
        return r"\cellcolor{red!15}\textbf{\textcolor{red!70!black}{FAIL}}"
    return r"\cellcolor{yellow!20}\textbf{\textcolor{orange!70!black}{PENDING}}"


def img_block(path):
    clean = (path or "").strip()
    if not clean or not os.path.exists(os.path.join(APP_DIR, clean)):
        return ""
    return rf" \newline \vspace{{4pt}} \includegraphics[width=0.85\linewidth, height=5cm, keepaspectratio]{{{clean}}}"


def write_tex_and_compile():
    with compile_lock:
        with closing(get_conn()) as conn:
            reqs = [serialize_req(r) for r in conn.execute("SELECT * FROM requirements ORDER BY id ASC").fetchall()]
            tests = [serialize_test(t) for t in conn.execute("SELECT * FROM test_cases ORDER BY id ASC").fetchall()]

        req_map = {r["reqId"]: r for r in reqs}

        if not reqs and not tests:
            tex = "No BMS requirements or test cases added yet.\n"
        else:
            tex = ""
            if reqs:
                req_rows = "\n".join(
                    f"  \\textbf{{{tex_text(r['reqId'])}}} & {tex_text(r['title'])} & {tex_text(r['description'])} \\\\ \\hline"
                    for r in reqs
                )
                tex += (
                    "\\section*{BMS Requirements}\n"
                    "\\begin{longtable}{|p{3.1cm}|p{4.1cm}|p{8.8cm}|}\n"
                    "  \\hline\n"
                    "  \\rowcolor{gray!15} \\textbf{Req ID} & \\textbf{Title} & \\textbf{Description} \\\\ \\hline\n"
                    "  \\endfirsthead\n"
                    "  \\hline\n"
                    "  \\rowcolor{gray!15} \\textbf{Req ID} & \\textbf{Title} & \\textbf{Description} \\\\ \\hline\n"
                    "  \\endhead\n"
                    f"{req_rows}\n\\end{{longtable}}\n\n"
                )

            if tests:
                index_rows = "\n".join(
                    f"  {tex_text(t['reqId'])} & {tex_text(t['tcId'])} & {status_tex(t['status'])} & {tex_text(t['approval'])} \\\\ \\hline"
                    for t in tests
                )
                tex += (
                    "\\section*{Test Summary Index}\n"
                    "\\begin{longtable}{|p{3.3cm}|p{3.3cm}|p{2.1cm}|p{7.2cm}|}\n"
                    "  \\hline\n"
                    "  \\rowcolor{gray!15} \\textbf{Requirement ID} & \\textbf{Test Case ID} & \\textbf{Status} & \\textbf{Tester / Date} \\\\ \\hline\n"
                    "  \\endfirsthead\n"
                    "  \\hline\n"
                    "  \\rowcolor{gray!15} \\textbf{Requirement ID} & \\textbf{Test Case ID} & \\textbf{Status} & \\textbf{Tester / Date} \\\\ \\hline\n"
                    "  \\endhead\n"
                    f"{index_rows}\n\\end{{longtable}}\n\n\\section*{{Detailed BMS Test Cases}}\n"
                )

                for t in tests:
                    req_info = req_map.get(t["reqId"])
                    req_display = (
                        f"\\textbf{{{tex_text(t['reqId'])}}} --- {tex_text(req_info['title'])}"
                        if req_info else tex_text(t["reqId"])
                    )
                    tex += f"""
\\begin{{tabularx}}{{\\textwidth}}{{|>{{\\bfseries\\columncolor{{gray!10}}}}p{{4.3cm}}|X|}}
  \\hline
  1. Requirement ID & {req_display} \\\\ \\hline
  2. Test Case ID & \\textbf{{{tex_text(t['tcId'])}}} \\\\ \\hline
  3. Test Setup & {tex_text(t['setup'])}{img_block(t.get('setupImg'))} \\\\ \\hline
  4. Initial Conditions & {tex_text(t['initialCond'])} \\\\ \\hline
  5. Test Procedure & {tex_text(t['procedure'])} \\\\ \\hline
  6. Expected Result & {tex_text(t['expected'])} \\\\ \\hline
  7. Acceptance Criteria & {tex_text(t['acceptance'])} \\\\ \\hline
  8. Pass / Fail Status & {status_tex(t['status'])} \\\\ \\hline
  9. Evidence \\& Approval & {tex_text(t['evidence'])}{img_block(t.get('evidenceImg'))} \\newline \\textbf{{Approved by:}} {tex_text(t['approval'])} \\\\ \\hline
\\end{{tabularx}}
\\vspace{{0.6cm}}
"""

        with open(TEX_FILE, "w", encoding="utf-8") as f:
            f.write(tex)

        exe = find_pdflatex()
        for _ in range(2):
            proc = subprocess.run(
                [exe, "-interaction=nonstopmode", "-no-shell-escape", "main.tex"],
                cwd=APP_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if proc.returncode != 0:
                print("LaTeX Error:\n", proc.stdout[-1500:])
                return False, proc.stdout[-1200:]
        return True, proc.stdout[-1200:]


def sync_db_and_compile():
    ok, log = write_tex_and_compile()
    if gdrive_sync.is_enabled():
        with compile_lock:
            try:
                with closing(get_conn()) as conn:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                gdrive_sync.upload_or_update(DB_FILE, "bms_data.db")
                if ok and os.path.exists(MAIN_PDF):
                    gdrive_sync.upload_or_update(MAIN_PDF, "main.pdf")
            except Exception as e:
                print(f"[GDRIVE ERR] DB/PDF upload failed: {e}")
    return ok, log


def parse_test_form(form, files):
    entry = {
        "reqId": (form.get("reqId") or "").strip(),
        "tcId": (form.get("tcId") or "").strip(),
        "setup": form.get("setup", ""),
        "setupImg": form.get("setupImg", ""),
        "initialCond": form.get("initialCond", ""),
        "procedure": form.get("procedure", ""),
        "expected": form.get("expected", ""),
        "acceptance": form.get("acceptance", ""),
        "status": form.get("status", "PENDING"),
        "approval": form.get("approval", ""),
        "evidence": form.get("evidence", ""),
        "evidenceImg": form.get("evidenceImg", ""),
    }
    if "setupImgFile" in files and files["setupImgFile"].filename:
        entry["setupImg"] = save_image(files["setupImgFile"])
    if "evidenceImgFile" in files and files["evidenceImgFile"].filename:
        entry["evidenceImg"] = save_image(files["evidenceImgFile"])
    return entry


@app.route("/")
def home():
    folder = APP_DIR if os.path.exists(os.path.join(APP_DIR, "index.html")) else BUNDLE_DIR
    return send_from_directory(folder, "index.html")


@app.route("/api/latex-check", methods=["GET"])
def api_latex_check():
    return jsonify(check_latex())


@app.route("/pdf")
def serve_pdf():
    if not os.path.exists(MAIN_PDF):
        write_tex_and_compile()
    if not os.path.exists(MAIN_PDF):
        return "PDF failed to compile. Check terminal.", 500
    return send_from_directory(APP_DIR, "main.pdf")


@app.route("/images/<path:filename>")
def serve_img(filename):
    return send_from_directory(IMG_DIR, filename)


# --- Requirements Routes ---
@app.route("/api/requirements/all", methods=["GET"])
def get_all_requirements_dropdown():
    with closing(get_conn()) as conn:
        rows = conn.execute("SELECT id, req_id, title FROM requirements ORDER BY req_id ASC").fetchall()
        return jsonify([{"id": r["id"], "reqId": r["req_id"], "title": r["title"]} for r in rows])


@app.route("/api/requirements", methods=["GET"])
def get_requirements():
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(100, max(1, request.args.get("per_page", 10, type=int)))
    q = (request.args.get("q") or "").strip()

    where, params = "", []
    if q:
        where = "WHERE req_id LIKE ? OR title LIKE ? OR description LIKE ?"
        like_q = f"%{q}%"
        params = [like_q, like_q, like_q]

    with closing(get_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM requirements {where}", params).fetchone()[0]
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, total_pages)
        offset = (page - 1) * per_page

        rows = conn.execute(
            f"SELECT * FROM requirements {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, per_page, offset],
        ).fetchall()

    return jsonify({
        "items": [serialize_req(r) for r in rows],
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    })


@app.route("/api/requirements", methods=["POST"])
def add_requirement():
    body = request.get_json(silent=True) or {}
    req_id = (body.get("reqId") or "").strip()
    title = (body.get("title") or "").strip()
    desc = (body.get("description") or "").strip()
    if not req_id or not title:
        return jsonify({"error": "Requirement ID and Title are required."}), 400

    with closing(get_conn()) as conn, conn:
        dup = conn.execute("SELECT id FROM requirements WHERE LOWER(req_id) = LOWER(?)", (req_id,)).fetchone()
        if dup:
            return jsonify({"error": f"Requirement ID '{req_id}' already exists."}), 400
        conn.execute(
            "INSERT INTO requirements (req_id, title, description) VALUES (?, ?, ?)",
            (req_id, title, desc),
        )

    ok, log = sync_db_and_compile()
    return jsonify({"ok": True, "pdf_ok": ok, "log": log})


@app.route("/api/requirements/<int:row_id>", methods=["PUT"])
def update_requirement(row_id):
    body = request.get_json(silent=True) or {}
    req_id = (body.get("reqId") or "").strip()
    title = (body.get("title") or "").strip()
    desc = (body.get("description") or "").strip()
    if not req_id or not title:
        return jsonify({"error": "Requirement ID and Title are required."}), 400

    with closing(get_conn()) as conn, conn:
        existing = conn.execute("SELECT * FROM requirements WHERE id = ?", (row_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Requirement not found."}), 404
        dup = conn.execute(
            "SELECT id FROM requirements WHERE LOWER(req_id) = LOWER(?) AND id != ?",
            (req_id, row_id),
        ).fetchone()
        if dup:
            return jsonify({"error": f"Requirement ID '{req_id}' already exists."}), 400

        old_id = existing["req_id"]
        conn.execute(
            "UPDATE requirements SET req_id = ?, title = ?, description = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (req_id, title, desc, row_id),
        )
        if old_id != req_id:
            conn.execute("UPDATE test_cases SET req_id = ? WHERE req_id = ?", (req_id, old_id))

    ok, log = sync_db_and_compile()
    return jsonify({"ok": True, "pdf_ok": ok, "log": log})


@app.route("/api/requirements/<int:row_id>", methods=["DELETE"])
def delete_requirement(row_id):
    with closing(get_conn()) as conn, conn:
        cur = conn.execute("DELETE FROM requirements WHERE id = ?", (row_id,))
        if cur.rowcount == 0:
            return jsonify({"error": "Requirement not found."}), 404

    ok, log = sync_db_and_compile()
    return jsonify({"ok": True, "pdf_ok": ok, "log": log})


# --- Test Cases Routes ---
@app.route("/api/tests", methods=["GET"])
def get_tests():
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(100, max(1, request.args.get("per_page", 10, type=int)))
    q = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip().upper()
    req_filter = (request.args.get("req_id") or "").strip()

    clauses, params = [], []
    if q:
        clauses.append("(tc_id LIKE ? OR req_id LIKE ? OR setup LIKE ? OR evidence LIKE ? OR approval LIKE ?)")
        like_q = f"%{q}%"
        params.extend([like_q] * 5)
    if status_filter in {"PASS", "FAIL", "PENDING"}:
        clauses.append("status = ?")
        params.append(status_filter)
    if req_filter:
        clauses.append("req_id = ?")
        params.append(req_filter)

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with closing(get_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM test_cases {where}", params).fetchone()[0]
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, total_pages)
        offset = (page - 1) * per_page

        rows = conn.execute(
            f"SELECT * FROM test_cases {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, per_page, offset],
        ).fetchall()

        stats_row = conn.execute("""
            SELECT
                COUNT(*) AS total_all,
                COALESCE(SUM(CASE WHEN status = 'PASS' THEN 1 ELSE 0 END), 0) AS pass_count,
                COALESCE(SUM(CASE WHEN status = 'FAIL' THEN 1 ELSE 0 END), 0) AS fail_count,
                COALESCE(SUM(CASE WHEN status = 'PENDING' THEN 1 ELSE 0 END), 0) AS pending_count
            FROM test_cases
        """).fetchone()

    return jsonify({
        "items": [serialize_test(t) for t in rows],
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "stats": dict(stats_row),
    })


@app.route("/api/tests", methods=["POST"])
def add_test():
    try:
        entry = parse_test_form(request.form, request.files)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if not entry["reqId"] or not entry["tcId"]:
        return jsonify({"error": "Requirement ID and Test Case ID are required."}), 400

    with closing(get_conn()) as conn, conn:
        dup = conn.execute(
            "SELECT id FROM test_cases WHERE LOWER(tc_id) = LOWER(?)",
            (entry["tcId"],),
        ).fetchone()
        if dup:
            return jsonify({"error": f"Test Case ID '{entry['tcId']}' already exists."}), 400

        conn.execute(
            """INSERT INTO test_cases
               (req_id, tc_id, setup, setup_img, initial_cond, procedure, expected, acceptance, status, approval, evidence, evidence_img)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                entry["reqId"], entry["tcId"], entry["setup"], entry["setupImg"],
                entry["initialCond"], entry["procedure"], entry["expected"],
                entry["acceptance"], entry["status"], entry["approval"],
                entry["evidence"], entry["evidenceImg"],
            ),
        )

    ok, log = sync_db_and_compile()
    return jsonify({"ok": True, "pdf_ok": ok, "log": log})


@app.route("/api/tests/<int:row_id>", methods=["PUT"])
def update_test(row_id):
    try:
        entry = parse_test_form(request.form, request.files)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if not entry["reqId"] or not entry["tcId"]:
        return jsonify({"error": "Requirement ID and Test Case ID are required."}), 400

    with closing(get_conn()) as conn, conn:
        dup = conn.execute(
            "SELECT id FROM test_cases WHERE LOWER(tc_id) = LOWER(?) AND id != ?",
            (entry["tcId"], row_id),
        ).fetchone()
        if dup:
            return jsonify({"error": f"Test Case ID '{entry['tcId']}' already exists."}), 400

        cur = conn.execute(
            """UPDATE test_cases
               SET req_id=?, tc_id=?, setup=?, setup_img=?, initial_cond=?, procedure=?,
                   expected=?, acceptance=?, status=?, approval=?, evidence=?, evidence_img=?,
                   updated_at=CURRENT_TIMESTAMP
               WHERE id=?""",
            (
                entry["reqId"], entry["tcId"], entry["setup"], entry["setupImg"],
                entry["initialCond"], entry["procedure"], entry["expected"],
                entry["acceptance"], entry["status"], entry["approval"],
                entry["evidence"], entry["evidenceImg"], row_id,
            ),
        )
        if cur.rowcount == 0:
            return jsonify({"error": "Test case not found."}), 404

    ok, log = sync_db_and_compile()
    return jsonify({"ok": True, "pdf_ok": ok, "log": log})

@app.route("/api/extract", methods=["POST"])
def api_extract():
    if "image" not in request.files or not request.files["image"].filename:
        return jsonify({"error": "No image uploaded"}), 400
    try:
        if not getattr(sys, "frozen", False):
            ocr_file = os.path.join(APP_DIR, "bms_ocr.py")
            if not os.path.exists(ocr_file) or os.path.getsize(ocr_file) == 0:
                return jsonify({"error": "bms_ocr.py is empty."}), 501
        from bms_ocr import extract_bms_values
        rel_path = save_image(request.files["image"])
        values = extract_bms_values(os.path.join(APP_DIR, rel_path))
        return jsonify({"image_path": rel_path, "values": values})
    except Exception as e:
        return jsonify({"error": f"OCR failed: {e}"}), 500


@app.route("/api/sync-down", methods=["POST"])
def api_sync_down():
    if not gdrive_sync.is_enabled():
        return jsonify({"synced": False, "message": "Local mode (Google Drive not configured)."})
    with compile_lock:
        ok, msg = gdrive_sync.sync_down(DB_FILE, IMG_DIR)
        if not ok:
            return jsonify({"synced": False, "error": msg}), 500
        init_db()
    pdf_ok, _ = write_tex_and_compile()
    return jsonify({"synced": True, "pdf_ok": pdf_ok, "message": msg})

PENDING_FLOWS = {}


@app.route("/api/gdrive/status", methods=["GET"])
def api_gdrive_status():
    return jsonify({
        "enabled": gdrive_sync.is_enabled(),
        "folder_id": gdrive_sync.get_folder_id(),
        "has_token": bool(os.environ.get("GDRIVE_TOKEN_JSON") or os.path.exists(gdrive_sync.TOKEN_FILE)),
        "has_credentials": os.path.exists(os.path.join(APP_DIR, "credentials.json")),
    })


@app.route("/api/gdrive/toggle", methods=["POST"])
def api_gdrive_toggle():
    body = request.get_json(silent=True) or {}
    enabled = bool(body.get("enabled", True))
    folder_id = (body.get("folder_id") or gdrive_sync.get_folder_id()).strip()
    gdrive_sync.save_config(folder_id, enabled=enabled)
    return jsonify({"enabled": gdrive_sync.is_enabled(), "folder_id": gdrive_sync.get_folder_id()})


@app.route("/api/gdrive/connect", methods=["GET"])
def api_gdrive_connect():
    cred_path = os.path.join(APP_DIR, "credentials.json")
    if not os.path.exists(cred_path):
        return "Missing credentials.json in project folder.", 400
    if not request.host.startswith(("localhost", "127.0.0.1")):
        return "Open http://localhost:5000 on the host PC to authorize Google Drive.", 400

    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    redirect_uri = f"http://{request.host}/api/gdrive/callback"
    flow = Flow.from_client_secrets_file(cred_path, scopes=gdrive_sync.SCOPES, redirect_uri=redirect_uri)
    auth_url, state = flow.authorization_url(access_type="offline", prompt="consent")
    PENDING_FLOWS[state] = flow
    return redirect(auth_url)


@app.route("/api/gdrive/callback", methods=["GET"])
def api_gdrive_callback():
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    state = request.args.get("state")
    flow = PENDING_FLOWS.pop(state, None)
    if not flow:
        return "OAuth session expired. Go back and click Connect Google Drive again.", 400

    flow.fetch_token(authorization_response=request.url)
    creds = flow.credentials
    with open(gdrive_sync.TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(creds.to_json())

    folder_id = gdrive_sync.get_folder_id()
    if not folder_id:
        service = build("drive", "v3", credentials=creds, cache_discovery=False)
        folder = service.files().create(
            body={"name": "BMS_Report_App", "mimeType": "application/vnd.google-apps.folder"},
            fields="id",
        ).execute()
        folder_id = folder["id"]

    gdrive_sync.save_config(folder_id, enabled=True)
    return redirect("/")
if __name__ == "__main__":
    latex = check_latex()
    ip = get_wifi_ip()
    print("\n==================================================")
    if latex["ok"]:
        print(f" [OK] LaTeX  : {latex['version']}")
    else:
        print(f" [ERR] LaTeX : {latex['error']}")
    print(f" Drive Sync  : {'ENABLED' if gdrive_sync.is_enabled() else 'LOCAL ONLY'}")
    print(f" SQLite DB   : {DB_FILE}")
    print(f" Local PC    : http://localhost:5000")
    print(f" Wi-Fi LAN   : http://{ip}:5000")
    print("==================================================\n")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), threaded=True)