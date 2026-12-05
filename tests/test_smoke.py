import os,tempfile,unittest
os.environ['SECRET_KEY']='test-secret'
from app import app,db,User,Complaint,Support
class Smoke(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();app.config.update(TESTING=True,SQLALCHEMY_DATABASE_URI='sqlite:///'+self.temp.name+'/test.db',WTF_CSRF_ENABLED=False)
  with app.app_context():db.session.remove();db.engine.dispose();db.create_all()
  self.client=app.test_client()
 def tearDown(self):
  with app.app_context():db.session.remove();db.drop_all();db.engine.dispose()
  self.temp.cleanup()
 def test_health(self):self.assertEqual(self.client.get('/health').json['status'],'ok')
 def test_register_and_protected(self):
  self.assertEqual(self.client.get('/dashboard').status_code,302)
  r=self.client.post('/register',data={'name':'Test Citizen','email':'test@example.com','password':'StrongPass123!','confirm':'StrongPass123!','consent':'yes'})
  self.assertEqual(r.status_code,302)
  with app.app_context():self.assertEqual(User.query.filter_by(email='test@example.com').first().role,'citizen')
if __name__=='__main__':unittest.main()
