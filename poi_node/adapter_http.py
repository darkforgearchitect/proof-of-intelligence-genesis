"""Loopback-only PoI JSON API for integration tests and local applications."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .universal import PoIBridge,Interaction

def serve(db='poi-universal.db',port=8767):
 if not 1024<=port<=65535:raise ValueError('Invalid port')
 class Handler(BaseHTTPRequestHandler):
  def send_json(self,code,obj):
   data=json.dumps(obj).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
  def do_GET(self):
   if self.path=='/v1/health':return self.send_json(200,{'status':'ok','service':'poi-universal'})
   self.send_error(404)
  def do_POST(self):
   if self.path!='/v1/context':return self.send_error(404)
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 1<=n<=16384:return self.send_json(413,{'error':'invalid request size'})
    data=json.loads(self.rfile.read(n));interaction=Interaction(**data)
    with_bridge=PoIBridge(db)
    try:result=with_bridge.context(interaction)
    finally:with_bridge.close()
    return self.send_json(200,result)
   except (ValueError,TypeError,KeyError,json.JSONDecodeError) as e:return self.send_json(400,{'error':str(e)})
 ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
if __name__=='__main__':serve()
