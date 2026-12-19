from probe import *
import hashlib,urllib.parse,os
from playwright.sync_api import sync_playwright
redirect='http://127.0.0.1:19801/callback'
def sign(browser,user,client_id='browser'):
 v=secrets.token_urlsafe(40);state=secrets.token_urlsafe()
 challenge=base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip('=')
 auth=oidc+'auth?'+urllib.parse.urlencode(dict(client_id=client_id,redirect_uri=redirect,response_type='code',scope='openid',code_challenge=challenge,code_challenge_method='S256',state=state))
 ctx=browser.new_context();page=ctx.new_page();codes=[]
 import http.server,threading
 class Callback(http.server.BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_GET(self):
   q=urllib.parse.parse_qs(self.path.partition('?')[2])
   if self.path.startswith('/callback?') and q.get('state')==[state] and q.get('iss')==[issuer] and 'code' in q:
    codes.append(q['code'][0]);self.send_response(200);self.end_headers();self.wfile.write(b'complete')
   else:self.send_error(403)
 with http.server.HTTPServer(('127.0.0.1',19801),Callback) as server:
  threading.Thread(target=server.serve_forever,daemon=True).start()
  try:
   page.set_default_timeout(10000);page.goto(auth)
   page.fill('#username',user);page.fill('#password',secret('ad-users')[user]);page.click('#kc-login')
   page.get_by_text('complete',exact=True).wait_for();ctx.close()
  finally:server.shutdown()
 r=httpx.post(url,data=dict(grant_type='authorization_code',client_id=client_id,code=codes[0],redirect_uri=redirect,code_verifier=v),trust_env=False)
 t=r.json()['access_token'];c=check(t,'commission' if client_id=='browser' else 'vmcp')
 assert c['azp']==client_id and c['preferred_username']==user
 print('PKCE',user,client_id,'writer','ChainWriters' in c.get('groups',[]),flush=True)
 return t
def login(cases):
 with sync_playwright() as p:
  b=p.chromium.launch(headless=True,**({'channel':'chrome'} if os.getenv('LOCAL_CHROME') else {}))
  try:return [sign(b,*case) for case in cases]
  finally:b.close()
if __name__=='__main__':
 from client import *
 try:
  a,b=login([('alice',),('casey','human')])
  asyncio.run(smoke(b))
 except BaseException as e:safe(e)
