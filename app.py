import os
import io
import json
import requests as _requests
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import google.generativeai as genai
import pdfkit
import pydicom
import tempfile

# Configure Gemini API key — env var takes priority, hardcoded fallback for local dev
_gemini_key = os.environ.get('GEMINI_API_KEY', 'AIzaSyAN0ekAGf-jcebLpMvwisn1-vfWwXZ9Dvg')
if _gemini_key:
    genai.configure(api_key=_gemini_key)

# Initialize Flask App
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-fallback-key-change-in-prod')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///neuroscan.db'
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max upload

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.login_view = 'auth'
login_manager.init_app(app)

# Ensure upload directory exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# --- Database Models ---

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(150), nullable=False)
    letterhead_filename = db.Column(db.String(255), nullable=True)
    professionals = db.relationship('ProfessionalDetails', backref='user', lazy=True)
    reports = db.relationship('Report', backref='user', lazy=True)

class ProfessionalDetails(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    title = db.Column(db.String(150), nullable=True)

class Report(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=db.func.now())
    patient_name = db.Column(db.String(200), nullable=True)
    patient_id = db.Column(db.String(100), nullable=True)
    modality = db.Column(db.String(50), nullable=True)
    study_date = db.Column(db.String(50), nullable=True)
    report_json = db.Column(db.Text, nullable=True)  # full report_data serialized as JSON

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Routes (1-8 Sequence) ---

@app.route('/')
def welcome():
    # Step 1: Welcome/Auth Gateway
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return render_template('welcome.html')

@app.route('/auth', methods=['GET', 'POST'])
def auth():
    # Login & Signup handler
    if request.method == 'POST':
        print(f"DEBUG FORM SUBMISSION: {request.form}")
        action = request.form.get('action')
        username = request.form.get('username')
        password = request.form.get('password')

        if action == 'login':
            user = User.query.filter_by(username=username).first()
            if user and check_password_hash(user.password, password):
                login_user(user)
                return redirect(url_for('dashboard'))
            flash("Invalid credentials.", "error")
        elif action == 'signup':
            if User.query.filter_by(username=username).first():
                flash("Username already exists.", "error")
            else:
                new_user = User(username=username, password=generate_password_hash(password))
                db.session.add(new_user)
                db.session.commit()
                login_user(new_user)
                return redirect(url_for('dashboard'))

    return render_template('auth.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('welcome'))

@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    # Step 2: Dashboard & Configuration (Letterhead)
    if request.method == 'POST':
        if 'letterhead' in request.files:
            file = request.files['letterhead']
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"user_{current_user.id}_{filename}")
                file.save(filepath)
                current_user.letterhead_filename = f"user_{current_user.id}_{filename}"
                db.session.commit()
                flash("Letterhead updated successfully.", "success")
    return render_template('dashboard.html')

@app.route('/api/extract_dicom_meta', methods=['POST'])
@login_required
def extract_dicom_meta():
    """Accept a DICOM file upload and return extracted metadata as JSON."""
    if 'dicom_file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['dicom_file']
    if file.filename == '':
        return jsonify({'error': 'Empty filename'}), 400

    try:
        # Write to temp file so pydicom can read it
        with tempfile.NamedTemporaryFile(suffix='.dcm', delete=False) as tmp:
            file.save(tmp.name)
            tmp_path = tmp.name

        ds = pydicom.dcmread(tmp_path, force=True)
        os.unlink(tmp_path)  # clean up temp file

        def safe_get(tag, default=''):
            try:
                val = getattr(ds, tag, None)
                if val is None:
                    return default
                return str(val).strip()
            except Exception:
                return default

        # Parse patient age – DICOM stores as '035Y', '6M', etc.
        raw_age = safe_get('PatientAge')
        if raw_age and raw_age[-1].isalpha():
            age_num = raw_age[:-1].lstrip('0') or '0'
            age_unit = {'Y': 'years', 'M': 'months', 'D': 'days'}.get(raw_age[-1].upper(), '')
            age_display = f"{age_num} {age_unit}".strip()
        else:
            age_display = raw_age

        # Parse patient name
        pn = safe_get('PatientName')
        if pn:
            # pydicom returns PersonName object; convert to readable string
            pn = str(pn).replace('^', ' ').strip()

        # Parse study date YYYYMMDD -> YYYY-MM-DD
        study_date = safe_get('StudyDate')
        if len(study_date) == 8 and study_date.isdigit():
            study_date = f"{study_date[:4]}-{study_date[4:6]}-{study_date[6:]}"

        meta = {
            'name': pn,
            'id': safe_get('PatientID'),
            'age': age_display,
            'sex': safe_get('PatientSex'),
            'modality': safe_get('Modality'),
            'study_date': study_date,
            'series_description': safe_get('SeriesDescription'),
            'study_description': safe_get('StudyDescription'),
            'institution': safe_get('InstitutionName'),
            'manufacturer': safe_get('Manufacturer'),
            'body_part': safe_get('BodyPartExamined'),
            'accession_number': safe_get('AccessionNumber'),
            'referring_physician': str(getattr(ds, 'ReferringPhysicianName', '') or '').replace('^', ' ').strip(),
            'rows': safe_get('Rows'),
            'columns': safe_get('Columns'),
            'slice_thickness': safe_get('SliceThickness'),
            'kvp': safe_get('KVP'),
            'pixel_spacing': ', '.join(str(v) for v in getattr(ds, 'PixelSpacing', [])) or '',
        }
        return jsonify({'status': 'ok', 'meta': meta})

    except Exception as e:
        return jsonify({'error': f'Failed to read DICOM: {str(e)}'}), 500


def _get_gemini_models():
    """Query the Gemini models list and return all capable models in priority order."""
    try:
        r = _requests.get(
            f'https://generativelanguage.googleapis.com/v1beta/models?key={_gemini_key}',
            timeout=15
        )
        r.raise_for_status()
        models = r.json().get('models', [])
        capable = [m['name'] for m in models
                   if 'generateContent' in m.get('supportedGenerationMethods', [])]

        # Sort by preference
        priority = ['gemini-1.5-flash', 'gemini-1.5-pro', 'gemini-2.0-flash',
                    'gemini-2.0-flash-lite', 'gemini-pro', 'gemini']
        ordered = []
        for pref in priority:
            for m in capable:
                if pref in m and m not in ordered:
                    ordered.append(m)
        # Append any remaining capable models not already listed
        for m in capable:
            if m not in ordered:
                ordered.append(m)
        return ordered
    except Exception:
        return []


def _gemini_generate(prompt, temperature=0.2):
    """Call Gemini generateContent, falling through models on 429/404."""
    models = _get_gemini_models()
    if not models:
        raise RuntimeError('No Gemini models available for this API key.')

    last_error = None
    for model in models:
        model_id = model.split('/')[-1]
        url = (f'https://generativelanguage.googleapis.com/v1beta/models/'
               f'{model_id}:generateContent?key={_gemini_key}')
        try:
            resp = _requests.post(url, json={
                'contents': [{'parts': [{'text': prompt}]}],
                'generationConfig': {'temperature': temperature}
            }, timeout=60)
            if resp.status_code in (429, 404, 503):
                last_error = f'{resp.status_code} on {model_id}'
                continue  # try next model
            resp.raise_for_status()
            result = resp.json()
            return result['candidates'][0]['content']['parts'][0]['text'].strip()
        except Exception as e:
            last_error = str(e)
            continue

    raise RuntimeError(f'All models exhausted. Last error: {last_error}')


@app.route('/api/generate_report', methods=['POST'])
@login_required
def generate_report_api():
    """Generate a clinical CT report using Gemini REST API."""
    if not _gemini_key:
        return jsonify({'error': 'Gemini API key not configured on server.'}), 503

    data = request.json or {}
    history  = data.get('history',  '').strip()
    findings = data.get('findings', '').strip()
    if not history or not findings:
        return jsonify({'error': 'Both history and findings are required.'}), 400

    system_prompt = (
        'You are a highly experienced radiologist. The provided \'History\' and \'Findings\' are typed in short-form. '
        'Expand these into a standard, formal CT scan report without adding unnatural embellishments or fabricating clinical details. '
        'Convert medical abbreviations into standard medical prose, but maintain a concise, professional clinical tone. '
        'Structure the complete report strictly into: CLINICAL INDICATION, TECHNIQUE, FINDINGS, IMPRESSION. '
        'Output ONLY the finalized report text.'
    )
    full_prompt = f'{system_prompt}\n\nHistory: {history}\nFindings: {findings}'

    try:
        text = _gemini_generate(full_prompt, temperature=0.2)
        return jsonify({'status': 'ok', 'report': text})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/refine_report', methods=['POST'])
@login_required
def refine_report_api():
    """Refine an existing report draft using Gemini REST API."""
    if not _gemini_key:
        return jsonify({'error': 'Gemini API key not configured on server.'}), 503

    data = request.json or {}
    draft       = data.get('draft',       '').strip()
    instruction = data.get('instruction', '').strip()
    if not draft or not instruction:
        return jsonify({'error': 'Both draft and instruction are required.'}), 400

    prompt = (
        'Refine the draft medical report according to the instruction. '
        'Retain the exact structure (CLINICAL INDICATION, TECHNIQUE, FINDINGS, IMPRESSION). '
        f'Output ONLY the finalized text.\n\nDraft:\n{draft}\n\nInstruction: {instruction}'
    )

    try:
        text = _gemini_generate(prompt, temperature=0.1)
        return jsonify({'status': 'ok', 'report': text})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/patient', methods=['GET', 'POST'])
@login_required
def patient():
    # Step 2: Review and Edit Patient Data (optionally extracted from DICOM)
    if request.method == 'POST':
        patient_data = {
            'name': request.form.get('name'),
            'id': request.form.get('id'),
            'age': request.form.get('age'),
            'sex': request.form.get('sex'),
            'modality': request.form.get('modality'),
            'study_date': request.form.get('study_date'),
            'series_description': request.form.get('series_description', ''),
            'study_description': request.form.get('study_description', ''),
            'institution': request.form.get('institution', ''),
            'body_part': request.form.get('body_part', ''),
            'accession_number': request.form.get('accession_number', ''),
            'referring_physician': request.form.get('referring_physician', ''),
        }
        report_data = session.get('report_data', {})
        report_data['patient'] = patient_data
        session['report_data'] = report_data
        return redirect(url_for('report'))

    return render_template('patient.html')

@app.route('/report', methods=['GET', 'POST'])
@login_required
def report():
    # Step 5: Clinical History & AI Report
    if request.method == 'POST':
        history = request.form.get('history')
        findings = request.form.get('findings')
        
        # We would call Gemini here or trust JS to do it and pass the final text.
        # For security, doing it in backend is better if we have the API key.
        # Let's assume the frontend submits the finalized report text string.
        final_report_text = request.form.get('final_report_text')
        
        report_data = session.get('report_data', {})
        report_data['history'] = history
        report_data['findings'] = findings
        report_data['report_text'] = final_report_text
        session['report_data'] = report_data
        
        return redirect(url_for('viewer'))
        
    return render_template('report.html')

@app.route('/viewer')
@login_required
def viewer():
    # Step 6: DICOM Viewer, Contrast, and Image Marking
    return render_template('viewer.html')

@app.route('/save_marked_images', methods=['POST'])
@login_required
def save_marked_images():
    # API to accept base64 marked image strings from the viewer
    data = request.json
    images = data.get('images', [])
    
    report_data = session.get('report_data', {})
    report_data['marked_images'] = images
    session['report_data'] = report_data
    
    return jsonify({"status": "success"})

@app.route('/professionals', methods=['GET', 'POST'])
@login_required
def professionals():
    # Step 7: Select Radiographer & MD Signatures
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'save_new':
            new_prof = ProfessionalDetails(
                user_id=current_user.id,
                role=request.form.get('role'),
                name=request.form.get('name'),
                title=request.form.get('title')
            )
            db.session.add(new_prof)
            db.session.commit()
            flash("Professional contact saved.", "success")
            
        elif action == 'continue':
            # Save selected to session for PDF
            sel_rad = request.form.get('radiographer_id')
            sel_md = request.form.get('md_id')
            sel_radio = request.form.get('radiologist_id')
            
            report_data = session.get('report_data', {})
            report_data['signatories'] = {
                'radiographer': ProfessionalDetails.query.get(sel_rad).name if sel_rad else None,
                'md': ProfessionalDetails.query.get(sel_md).name if sel_md else None,
                'radiologist': ProfessionalDetails.query.get(sel_radio).name if sel_radio else None
            }
            session['report_data'] = report_data
            return redirect(url_for('overview'))

    profs = ProfessionalDetails.query.filter_by(user_id=current_user.id).all()
    return render_template('professionals.html', profs=profs)

@app.route('/overview')
@login_required
def overview():
    # Final step: Assemble all parts for final preview and persist report
    report_data = session.get('report_data', {})
    letterhead = current_user.letterhead_filename

    # Persist report to DB if it has patient data
    patient = report_data.get('patient', {})
    if patient.get('name') or patient.get('id'):
        record = Report(
            user_id=current_user.id,
            patient_name=patient.get('name', ''),
            patient_id=patient.get('id', ''),
            modality=patient.get('modality', ''),
            study_date=patient.get('study_date', ''),
            report_json=json.dumps(report_data)
        )
        db.session.add(record)
        db.session.commit()

    return render_template('overview.html', data=report_data, letterhead=letterhead)

@app.route('/history')
@login_required
def history():
    """Show all past reports for the logged-in user."""
    reports = Report.query.filter_by(user_id=current_user.id).order_by(Report.created_at.desc()).all()
    return render_template('history.html', reports=reports)

@app.route('/history/<int:report_id>')
@login_required
def history_detail(report_id):
    """Show a single past report in full."""
    record = Report.query.filter_by(id=report_id, user_id=current_user.id).first_or_404()
    report_data = json.loads(record.report_json or '{}')
    letterhead = current_user.letterhead_filename
    return render_template('overview.html', data=report_data, letterhead=letterhead, readonly=True)

@app.route('/download_pdf', methods=['POST'])
@login_required
def download_pdf():
    # Step 8B: Generate PDF using pdfkit from the rendered HTML overview
    # Re-render without UI buttons purely for print
    report_data = session.get('report_data', {})
    letterhead = current_user.letterhead_filename
    
    html = render_template('pdf_template.html', data=report_data, letterhead=letterhead)
    
    # Needs wkhtmltopdf installed on system.
    # pdf_data = pdfkit.from_string(html, False)
    # return send_file(io.BytesIO(pdf_data), download_name="report.pdf", as_attachment=True)
    
    # For now, returning HTML view formatted for print due to system dependencies
    return html

# --- Run Application ---
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
