from flask import Flask, render_template, request, jsonify, redirect, url_for, session
from flask_sqlalchemy import SQLAlchemy
import requests
import json
import os
import uuid
from dotenv import load_dotenv
from sqlalchemy import desc

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB limit

# --- KONFIGURASI DATABASE (TIDAK BERUBAH) ---
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL').replace("postgres://", "postgresql://", 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# --- MODEL DATABASE (TIDAK BERUBAH) ---
# Kita tetap menggunakan skema database yang sama, karena data dari SpeechAce
# dapat dipetakan dengan baik ke kolom yang sudah ada.
class Assessment(db.Model):
    __tablename__ = 'assessments'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, nullable=False)
    name = db.Column(db.String, nullable=False)
    nik = db.Column(db.String, nullable=False)
    question = db.Column(db.String, nullable=False)
    predicted_text = db.Column(db.Text)
    overall_score = db.Column(db.Float)
    pronunciation_score = db.Column(db.Float)
    fluency_score = db.Column(db.Float)
    grammar_score = db.Column(db.Float)
    vocabulary_score = db.Column(db.Float)
    ielts_prediction = db.Column(db.Float)
    cefr_prediction = db.Column(db.String)
    pte_prediction = db.Column(db.String)
    content_relevance = db.Column(db.String)
    content_relevance_feedback = db.Column(db.Text)
    assessment_date = db.Column(db.DateTime, server_default=db.func.now())
    raw_response = db.Column(db.Text)

# --- FUNGSI INISIALISASI DATABASE (TIDAK BERUBAH) ---
@app.route('/init-db')
def init_db_command():
    with app.app_context():
        db.create_all()
    return "Database tables created!"

# --- ROUTE LAINNYA (TIDAK BERUBAH) ---
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login', methods=['POST'])
def login():
    name = request.form.get('name', '').strip()
    nik = request.form.get('nik', '').strip()
    
    if not name or not nik:
        return render_template('index.html', error='Nama dan NIK harus diisi')
    
    if name.lower() == 'admin' and nik.lower() == 'admin':
        session['is_admin'] = True
        return redirect(url_for('admin_dashboard'))
    
    session['user_name'] = name
    session['user_nik'] = nik
    session['user_id'] = str(uuid.uuid4())
    session['is_admin'] = False
    
    return redirect(url_for('assessment'))

@app.route('/assessment')
def assessment():
    if 'user_name' not in session and not session.get('is_admin'):
        return redirect(url_for('index'))
    
    if session.get('is_admin'):
        return redirect(url_for('admin_dashboard'))
    
    return render_template('assessment.html', 
                         name=session['user_name'],
                         nik=session['user_nik'])

# --- ROUTE SUBMIT DENGAN LOGIKA API SPEECHACE ---
# --- ROUTE SUBMIT DENGAN LOGIKA API SPEECHACE (VERSI FINAL) ---
@app.route('/submit_assessment', methods=['POST'])
def submit_assessment():
    if 'user_name' not in session:
        return jsonify({'error': 'Session expired'}), 401

    try:
        if 'audio_file' not in request.files:
            return jsonify({'error': 'No audio file provided'}), 400
        
        audio_file = request.files['audio_file']
        
        SPEECHACE_API_KEY = os.environ.get('SPEECHACE_API_KEY')
        SPEECHACE_API_URL = os.environ.get('SPEECHACE_API_URL')
        
        question_text = "What have you been doing at work this past week?"

        params = {
            'key': SPEECHACE_API_KEY,
            'dialect': 'en-us',
            'user_id': session['user_id']
        }
        form_data = {'relevance_context': question_text}
        files = {'user_audio_file': (audio_file.filename, audio_file.stream, audio_file.mimetype)}

        response = requests.post(SPEECHACE_API_URL, params=params, data=form_data, files=files)

        if response.status_code != 200:
            return jsonify({'error': f'API Error: {response.status_code} - {response.text}'}), 500

        result = response.json()
        print(f"==== SPEECHACE RAW RESPONSE ====\n{json.dumps(result, indent=2)}\n==============================")
        
        if result.get('status') == 'error':
            error_message = result.get('detail_message', 'Unknown API error')
            return jsonify({'error': f'SpeechAce API Error: {error_message}'}), 500

        # --- PERBAIKAN UTAMA ADA DI SINI ---
        # Kita harus mengambil data dari dalam objek "speech_score"
        speech_score_data = result.get('speech_score', {})

        speechace_result = speech_score_data.get('speechace_score', {})
        ielts_result = speech_score_data.get('ielts_score', {})
        cefr_result = speech_score_data.get('cefr_score', {})
        pte_result = speech_score_data.get('pte_score', {})
        relevance_result = speech_score_data.get('relevance', {})

        overall_score = speechace_result.get('overall', 0)
        pronunciation_score = speechace_result.get('pronunciation', 0)
        fluency_score = speechace_result.get('fluency', 0)
        grammar_score = speechace_result.get('grammar', 0)
        vocabulary_score = speechace_result.get('vocab', 0)

        ielts_prediction = ielts_result.get('overall', 0)
        cefr_prediction = cefr_result.get('overall', '')
        pte_prediction = pte_result.get('overall', 'N/A') 

        is_relevant = relevance_result.get('class', 'FALSE') == 'TRUE'
        content_relevance = "RELEVANT" if is_relevant else "NOT_RELEVANT"
        
        content_relevance_feedback = ""
        if not is_relevant and speech_score_data.get('score_issue_list'):
            for issue in speech_score_data['score_issue_list']:
                if issue.get('short_message') == 'response_relevance_false':
                    content_relevance_feedback = issue.get('detail_message')
                    break
        # --- AKHIR PERBAIKAN ---

        new_assessment = Assessment(
            user_id=session['user_id'],
            name=session['user_name'],
            nik=session['user_nik'],
            question=question_text,
            predicted_text=speech_score_data.get('transcript', ''),
            overall_score=overall_score,
            pronunciation_score=pronunciation_score,
            fluency_score=fluency_score,
            grammar_score=grammar_score,
            vocabulary_score=vocabulary_score,
            ielts_prediction=ielts_prediction,
            cefr_prediction=cefr_prediction,
            pte_prediction=str(pte_prediction), # Pastikan PTE adalah string
            content_relevance=content_relevance,
            content_relevance_feedback=content_relevance_feedback,
            raw_response=json.dumps(result)
        )
        db.session.add(new_assessment)
        db.session.commit()

        return jsonify({
            'success': True,
            'results': {
                'predicted_text': new_assessment.predicted_text,
                'overall_score': new_assessment.overall_score,
                'pronunciation_score': new_assessment.pronunciation_score,
                'fluency_score': new_assessment.fluency_score,
                'grammar_score': new_assessment.grammar_score,
                'vocabulary_score': new_assessment.vocabulary_score,
                'ielts_prediction': new_assessment.ielts_prediction,
                'cefr_prediction': new_assessment.cefr_prediction,
                'pte_prediction': new_assessment.pte_prediction,
                'content_relevance': new_assessment.content_relevance,
                'content_relevance_feedback': new_assessment.content_relevance_feedback,
            }
        })

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

# --- ROUTE ADMIN (TIDAK BERUBAH) ---
@app.route('/admin')
def admin_dashboard():
    if not session.get('is_admin'):
        return redirect(url_for('index'))
    
    query = Assessment.query
    name_filter = request.args.get('name_filter', '').strip()
    if name_filter:
        query = query.filter(Assessment.name.ilike(f"%{name_filter}%"))
    
    assessments = query.order_by(desc(Assessment.assessment_date)).all()
    
    return render_template('admin.html', assessments=assessments)

@app.route('/admin/detail/<int:assessment_id>')
def admin_detail(assessment_id):
    if not session.get('is_admin'):
        return redirect(url_for('index'))
    
    assessment = db.session.get(Assessment, assessment_id)
    if not assessment:
        return redirect(url_for('admin_dashboard'))

    raw_response = json.loads(assessment.raw_response) if assessment.raw_response else {}
    
    return render_template('admin_detail.html', assessment=assessment, raw_response=raw_response)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)