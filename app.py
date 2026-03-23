import os
import io
import json
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import google.generativeai as genai
import pdfkit

# Configure Gemini API key from environment
_gemini_key = os.environ.get('GEMINI_API_KEY')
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
    letterhead_filename = db.Column(db.String(255), nullable=True) # stores filename in uploads/ 
    professionals = db.relationship('ProfessionalDetails', backref='user', lazy=True)

class ProfessionalDetails(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    role = db.Column(db.String(50), nullable=False)    # 'radiographer', 'md', 'radiologist'
    name = db.Column(db.String(150), nullable=False)
    title = db.Column(db.String(150), nullable=True)   # e.g., 'MD, PhD'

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
        print(f"DEBUG FORM SUBMISSION: {request.form}", flush=True)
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

@app.route('/load_dicom')
@login_required
def load_dicom():
    # Step 3: Purely data ingestion and header reading
    # We clear previous active session report data
    session.pop('report_data', None) 
    return render_template('load_dicom.html')

@app.route('/patient', methods=['GET', 'POST'])
@login_required
def patient():
    # Step 4: Review and Edit Extracted Patient Data
    if request.method == 'POST':
        # Save edited patient data to session
        patient_data = {
            'name': request.form.get('name'),
            'id': request.form.get('id'),
            'age': request.form.get('age'),
            'sex': request.form.get('sex'),
            'modality': request.form.get('modality'),
            'study_date': request.form.get('study_date')
        }
        
        report_data = session.get('report_data', {})
        report_data['patient'] = patient_data
        session['report_data'] = report_data
        return redirect(url_for('report'))

    # If GET, we pass the data extracted from previous JS step via query or localstorage fallback
    # But usually, it's better if frontend handles it and posts to /patient.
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
    # Step 8: Assemble all parts for final preview
    report_data = session.get('report_data', {})
    letterhead = current_user.letterhead_filename
    return render_template('overview.html', data=report_data, letterhead=letterhead)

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
