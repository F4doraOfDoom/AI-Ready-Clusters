import http.server,http.client
class Items(http.server.BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  if self.path!='/items':return self.send_error(404)
  c=http.client.HTTPConnection('127.0.0.1',8000,timeout=3)
  try:
   c.request('GET','/items')
   res=c.getresponse();body=res.read(65537)
   if res.status!=200 or len(body)>65536:return self.send_error(503)
   self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body)
  finally:c.close()
http.server.ThreadingHTTPServer(('0.0.0.0',8088),Items).serve_forever()
