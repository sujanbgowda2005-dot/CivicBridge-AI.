import os, re, uuid, math, secrets, hashlib
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from difflib import SequenceMatcher
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from sqlalchemy import UniqueConstraint
from PIL import Image, UnidentifiedImageError

BASE=Path(__file__).resolve().parent
app=Flask(__name__,instance_path=str(BASE/'instance'),instance_relative_config=True)
Path(app.instance_path).mkdir(exist_ok=True)
app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY','development-only-change-me'),SQLALCHEMY_DATABASE_URI=os.environ.get('DATABASE_URL','sqlite:///'+str(BASE/'instance'/'civicbridge.db')),SQLALCHEMY_TRACK_MODIFICATIONS=False,MAX_CONTENT_LENGTH=6*1024*1024,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE')=='1',PERMANENT_SESSION_LIFETIME=timedelta(hours=8),WTF_CSRF_TIME_LIMIT=3600)
db=SQLAlchemy(app); login_manager=LoginManager(app);login_manager.login_view='login';csrf=CSRFProtect(app)
CATEGORIES={'roads':'Roads & Potholes','garbage':'Waste & Sanitation','water':'Water Supply','drainage':'Drainage & Sewage','lights':'Street Lighting','parks':'Parks & Public Spaces','other':'Other'}
DEPARTMENTS={'roads':'Roads Department','garbage':'Sanitation Department','water':'Water Supply Department','drainage':'Drainage Department','lights':'Electrical Department','parks':'Parks Department','other':'Civic Helpdesk'}
KEYWORDS={'roads': ['pothole', 'road', 'asphalt', 'footpath', 'crack', 'street', 'traffic', 'bridge'], 'garbage': ['garbage', 'trash', 'waste', 'dump', 'litter', 'dirty', 'cleaning'], 'water': ['water', 'pipe', 'tap', 'leak', 'supply', 'pipeline', 'water shortage'], 'drainage': ['drain', 'sewage', 'sewer', 'overflow', 'flood', 'blocked drain', 'flooding'], 'lights': ['light', 'lamp', 'dark', 'streetlight', 'electricity', 'power', 'transformer', 'wire', 'outage'], 'parks': ['park', 'tree', 'playground', 'garden', 'public garden']}
STATES=['submitted','triaged','assigned','in_progress','resolved_pending_confirmation','closed','reopened','rejected']
ALLOWED={'submitted':['triaged','rejected'],'triaged':['assigned','rejected'],'assigned':['in_progress','triaged'],'in_progress':['resolved_pending_confirmation','triaged'],'resolved_pending_confirmation':['closed','reopened'],'reopened':['triaged'],'closed':[],'rejected':[]}
def now(): return datetime.now(timezone.utc)
class User(db.Model,UserMixin):
 id=db.Column(db.Integer,primary_key=True);name=db.Column(db.String(100),nullable=False);email=db.Column(db.String(180),unique=True,nullable=False,index=True);password_hash=db.Column(db.String(255),nullable=False);role=db.Column(db.String(16),nullable=False,default='citizen');department=db.Column(db.String(40));verified=db.Column(db.Boolean,default=False);verification_hash=db.Column(db.String(64));verification_expires=db.Column(db.DateTime(timezone=True));low_data=db.Column(db.Boolean,default=False)
class Complaint(db.Model):
 id=db.Column(db.Integer,primary_key=True);ref=db.Column(db.String(24),unique=True,index=True,nullable=False);citizen_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False);title=db.Column(db.String(140),nullable=False);description=db.Column(db.Text,nullable=False);category=db.Column(db.String(30),nullable=False);department=db.Column(db.String(60),nullable=False);locality=db.Column(db.String(160),nullable=False);lat=db.Column(db.Float);lng=db.Column(db.Float);photo=db.Column(db.String(100));status=db.Column(db.String(40),default='submitted',index=True);ai_category=db.Column(db.String(30));ai_reason=db.Column(db.String(500));ai_flag=db.Column(db.String(300));assigned_id=db.Column(db.Integer,db.ForeignKey('user.id'));created=db.Column(db.DateTime(timezone=True),default=now);updated=db.Column(db.DateTime(timezone=True),default=now);supports=db.relationship('Support',backref='complaint',lazy=True)
class Support(db.Model):
 id=db.Column(db.Integer,primary_key=True);complaint_id=db.Column(db.Integer,db.ForeignKey('complaint.id'),nullable=False);user_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False);__table_args__=(UniqueConstraint('complaint_id','user_id'),)
class Note(db.Model):
 id=db.Column(db.Integer,primary_key=True);complaint_id=db.Column(db.Integer,db.ForeignKey('complaint.id'),nullable=False);actor_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False);body=db.Column(db.String(1200),nullable=False);private=db.Column(db.Boolean,default=False);created=db.Column(db.DateTime(timezone=True),default=now)
class Event(db.Model):
 id=db.Column(db.Integer,primary_key=True);complaint_id=db.Column(db.Integer,db.ForeignKey('complaint.id'),nullable=False);actor_id=db.Column(db.Integer,db.ForeignKey('user.id'),nullable=False);old=db.Column(db.String(40));new=db.Column(db.String(40),nullable=False);reason=db.Column(db.String(500));created=db.Column(db.DateTime(timezone=True),default=now)
@login_manager.user_loader
def load(uid): return db.session.get(User,int(uid))
@app.context_processor
def globals_for_templates(): return dict(categories=CATEGORIES,states=STATES)
def role_required(role):
 def deco(fn):
  @wraps(fn)
  @login_required
  def inner(*args,**kwargs):
   if current_user.role!=role: abort(403)
   return fn(*args,**kwargs)
  return inner
 return deco
def verify_owner(c):
 if current_user.role=='citizen' and c.citizen_id!=current_user.id: abort(404)
 if current_user.role=='officer' and c.department!=current_user.department: abort(403)
def classify(text):
 s=text.lower(); scores={cat:sum(1 for k in keys if k in s) for cat,keys in KEYWORDS.items()};cat=max(scores,key=scores.get);cat=cat if scores[cat] else 'other';return cat, ('Matched issue terms for '+CATEGORIES[cat] if scores[cat] else 'No clear category keywords; manual review recommended')
def distance(a,b,c,d):
 r=6371; p1,p2=math.radians(a),math.radians(c);dp=math.radians(c-a);dl=math.radians(d-b);h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2;return 2*r*math.asin(min(1,math.sqrt(h)))
def duplicates(title,description,category,locality,lat=None,lng=None):
 out=[]
 for c in Complaint.query.filter(Complaint.category==category,Complaint.status.notin_(['closed','rejected'])).order_by(Complaint.created.desc()).limit(250):
  sim=SequenceMatcher(None,(title+' '+description).lower()[:400],(c.title+' '+c.description).lower()[:400]).ratio()
  same_area=locality.strip().lower()==c.locality.strip().lower();near=lat is not None and lng is not None and c.lat is not None and distance(lat,lng,c.lat,c.lng)<0.6
  if (same_area or near) and (sim>=0.43 or SequenceMatcher(None,title.lower(),c.title.lower()).ratio()>=0.65):out.append((c,round(sim,2)))
 return sorted(out,key=lambda x:x[1],reverse=True)[:5]
def email_verification(user):
 token=secrets.token_urlsafe(32);user.verification_hash=hashlib.sha256(token.encode()).hexdigest();user.verification_expires=now()+timedelta(hours=24);db.session.commit();link=url_for('verify',token=token,_external=True)
 # Local demo uses console; production requires an email provider integration.
 print('LOCAL DEVELOPMENT VERIFICATION LINK:',link,flush=True)
 return link
@app.route('/')
def home():return render_template('home.html')
@app.route('/register',methods=['GET','POST'])
def register():
 if request.method=='POST':
  name=request.form.get('name','').strip();email=request.form.get('email','').strip().lower();password=request.form.get('password','');confirm=request.form.get('confirm','')
  if not 2<=len(name)<=100 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email) or len(password)<10 or password!=confirm or request.form.get('consent')!='yes':flash('Check your name, email, password (10+ characters), confirmation and consent.','error')
  elif User.query.filter_by(email=email).first():flash('Email is already registered.','error')
  else:
   u=User(name=name,email=email,password_hash=generate_password_hash(password),role='citizen');db.session.add(u);db.session.commit();link=email_verification(u);flash('Account created. Verify email before logging in. For local demo, open the link printed in the server terminal.','success');return redirect(url_for('login'))
 return render_template('register.html')
@app.route('/verify/<token>')
def verify(token):
 h=hashlib.sha256(token.encode()).hexdigest();u=User.query.filter_by(verification_hash=h).first()
 if not u or not u.verification_expires or u.verification_expires.replace(tzinfo=timezone.utc)<now():abort(404)
 u.verified=True;u.verification_hash=None;u.verification_expires=None;db.session.commit();flash('Email verified. You can sign in.','success');return redirect(url_for('login'))
@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  email=request.form.get('email','').strip().lower();u=User.query.filter_by(email=email).first()
  if not u or not check_password_hash(u.password_hash,request.form.get('password','')):flash('Invalid credentials.','error')
  elif not u.verified:flash('Verify your email first. Check the local server terminal for the demo link.','error')
  else:login_user(u);session.permanent=True;return redirect(url_for('officer_queue' if u.role=='officer' else 'dashboard'))
 return render_template('login.html')
@app.route('/logout',methods=['POST'])
@login_required
def logout():logout_user();return redirect(url_for('home'))
@app.route('/dashboard')
@role_required('citizen')
def dashboard():
 own=Complaint.query.filter_by(citizen_id=current_user.id).order_by(Complaint.created.desc()).all();nearby=Complaint.query.filter(Complaint.status.notin_(['rejected']),Complaint.citizen_id!=current_user.id).order_by(Complaint.created.desc()).limit(30).all();return render_template('dashboard.html',own=own,nearby=nearby)
@app.route('/reports/new',methods=['GET','POST'])
@role_required('citizen')
def new_report():
 if request.method=='POST':
  title=request.form.get('title','').strip();desc=request.form.get('description','').strip();cat=request.form.get('category','other');loc=request.form.get('locality','').strip();lat=lng=None
  try:
   if request.form.get('lat') and request.form.get('lng'):lat=float(request.form['lat']);lng=float(request.form['lng']);assert -90<=lat<=90 and -180<=lng<=180
  except (ValueError,AssertionError):flash('Invalid coordinates.','error');return redirect(url_for('new_report'))
  if not 8<=len(title)<=140 or not 20<=len(desc)<=3000 or cat not in CATEGORIES or not 3<=len(loc)<=160:flash('Enter a title (8+), description (20+), category and locality.','error');return redirect(url_for('new_report'))
  matches=duplicates(title,desc,cat,loc,lat,lng)
  if matches and request.form.get('force')!='yes':return render_template('new.html',matches=matches,prefill=request.form)
  photo=None;file=request.files.get('photo')
  if file and file.filename:
   if Path(file.filename).suffix.lower() not in ('.jpg','.jpeg','.png','.webp'):flash('Upload JPG, PNG or WebP only.','error');return redirect(url_for('new_report'))
   try:
    im=Image.open(file.stream);im.verify();file.stream.seek(0);im=Image.open(file.stream).convert('RGB');im.thumbnail((1400,1400));photo=uuid.uuid4().hex+'.jpg';folder=BASE/'instance'/'uploads';folder.mkdir(exist_ok=True);im.save(folder/photo,'JPEG',quality=78)
   except (UnidentifiedImageError,OSError):flash('Invalid image.','error');return redirect(url_for('new_report'))
  ai_cat,reason=classify(title+' '+desc);flag='AI cannot verify physical reality. Officer evidence review required.' if not photo else 'Photo supplied; authenticity still requires officer review.'
  c=Complaint(ref='CB-'+uuid.uuid4().hex[:10].upper(),citizen_id=current_user.id,title=title,description=desc,category=cat,department=DEPARTMENTS[cat],locality=loc,lat=lat,lng=lng,photo=photo,ai_category=ai_cat,ai_reason=reason,ai_flag=flag);db.session.add(c);db.session.flush();db.session.add(Event(complaint_id=c.id,actor_id=current_user.id,new='submitted',reason='Citizen report received'));db.session.commit();flash('Report received. Save your tracking ID.','success');return redirect(url_for('report',ref=c.ref))
 return render_template('new.html',matches=None,prefill={})
@app.route('/reports/<ref>')
@login_required
def report(ref):
 c=Complaint.query.filter_by(ref=ref).first_or_404();verify_owner(c);events=Event.query.filter_by(complaint_id=c.id).order_by(Event.created).all();notes=Note.query.filter_by(complaint_id=c.id).order_by(Note.created).all();support=Support.query.filter_by(complaint_id=c.id,user_id=current_user.id).first() is not None;return render_template('report.html',c=c,events=events,notes=notes,supported=support)
@app.route('/reports/<ref>/photo')
@login_required
def photo(ref):
 c=Complaint.query.filter_by(ref=ref).first_or_404();verify_owner(c)
 if not c.photo:abort(404)
 return send_from_directory(BASE/'instance'/'uploads',c.photo)
@app.route('/reports/<ref>/support',methods=['POST'])
@role_required('citizen')
def support(ref):
 c=Complaint.query.filter_by(ref=ref).first_or_404()
 if c.status in ('rejected','closed'):abort(400)
 existing=Support.query.filter_by(complaint_id=c.id,user_id=current_user.id).first()
 if existing:db.session.delete(existing)
 else:db.session.add(Support(complaint_id=c.id,user_id=current_user.id))
 db.session.commit();return redirect(url_for('report',ref=ref))
@app.route('/reports/<ref>/message',methods=['POST'])
@login_required
def message(ref):
 c=Complaint.query.filter_by(ref=ref).first_or_404();verify_owner(c);body=request.form.get('body','').strip()
 if not 2<=len(body)<=1200:abort(400)
 private=current_user.role=='officer' and request.form.get('private')=='yes';db.session.add(Note(complaint_id=c.id,actor_id=current_user.id,body=body,private=private));db.session.commit();return redirect(url_for('report',ref=ref))
@app.route('/reports/<ref>/feedback',methods=['POST'])
@role_required('citizen')
def feedback(ref):
 c=Complaint.query.filter_by(ref=ref,citizen_id=current_user.id).first_or_404()
 if c.status!='resolved_pending_confirmation':abort(400)
 choice=request.form.get('choice');new='closed' if choice=='confirm' else 'reopened' if choice=='reopen' else None
 if not new:abort(400)
 reason=request.form.get('reason','').strip()
 if new=='reopened' and len(reason)<10:flash('Please explain why this needs further work (10+ characters).','error');return redirect(url_for('report',ref=ref))
 old=c.status;c.status=new;c.updated=now();db.session.add(Event(complaint_id=c.id,actor_id=current_user.id,old=old,new=new,reason=reason or 'Citizen confirmed resolution'));db.session.commit();return redirect(url_for('report',ref=ref))
@app.route('/officer/queue')
@role_required('officer')
def officer_queue():
 q=Complaint.query.filter_by(department=current_user.department);status=request.args.get('status','');q=q.filter_by(status=status) if status in STATES else q;reports=q.order_by(Complaint.created.desc()).limit(200).all();return render_template('officer.html',reports=reports)
@app.route('/officer/reports/<ref>/transition',methods=['POST'])
@role_required('officer')
def transition(ref):
 c=Complaint.query.filter_by(ref=ref,department=current_user.department).first_or_404();new=request.form.get('status');reason=request.form.get('reason','').strip()
 if new not in ALLOWED.get(c.status,[]):abort(400)
 if len(reason)<8:flash('Enter a reason/update of at least 8 characters.','error');return redirect(url_for('report',ref=ref))
 old=c.status;c.status=new;c.updated=now();c.assigned_id=current_user.id if new=='assigned' else c.assigned_id;db.session.add(Event(complaint_id=c.id,actor_id=current_user.id,old=old,new=new,reason=reason));db.session.commit();return redirect(url_for('report',ref=ref))
@app.route('/settings/data',methods=['POST'])
@login_required
def data_setting():current_user.low_data=not current_user.low_data;db.session.commit();return redirect(request.referrer or url_for('home'))
@app.route('/api/assistant',methods=['POST'])
@login_required
def assistant():
 data=request.get_json(silent=True) or {};s=str(data.get('text',''))[:1500];cat,why=classify(s);return jsonify(category=cat,department=DEPARTMENTS[cat],explanation=why,notice='Rules-based suggestion only. Not evidence of truth or official approval.')
@app.route('/api/map')
@login_required
def map_data():
 if current_user.role=='officer':q=Complaint.query.filter_by(department=current_user.department)
 else:q=Complaint.query.filter_by(citizen_id=current_user.id)
 return jsonify([{'ref':c.ref,'title':c.title,'lat':c.lat,'lng':c.lng,'status':c.status} for c in q.filter(Complaint.lat.isnot(None),Complaint.lng.isnot(None)).limit(200)])
@app.route('/health')
def health():return jsonify(status='ok')
@app.cli.command('init-db')
def init_db():db.create_all();print('Database initialized')
@app.cli.command('create-officer')
def create_officer():
 import getpass
 email=input('Officer email: ').strip().lower();name=input('Officer name: ').strip();print('Departments:',', '.join(DEPARTMENTS.values()));dep=input('Exact department: ').strip();pw=getpass.getpass('Password (10+ chars): ')
 if dep not in DEPARTMENTS.values() or len(pw)<10 or not name or User.query.filter_by(email=email).first():raise ValueError('Invalid department/password/name or duplicate email')
 db.session.add(User(email=email,name=name,password_hash=generate_password_hash(pw),role='officer',department=dep,verified=True));db.session.commit();print('Officer created')
@app.errorhandler(403)
def denied(e):return render_template('error.html',message='Access denied.'),403
@app.errorhandler(404)
def missing(e):return render_template('error.html',message='Page or report not found.'),404
@app.errorhandler(413)
def large(e):return render_template('error.html',message='Image too large. Maximum request size is 6 MB.'),413
if __name__=='__main__':app.run(debug=os.environ.get('FLASK_DEBUG')=='1')
