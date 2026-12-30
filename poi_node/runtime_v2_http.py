"""Read-only local telemetry endpoint; not exposed to network by default."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .runtime_v2 import GovernanceRuntime
from .trust import EvaluatorRegistry

def serve(state_db='runtime-v2.db',identity_db='evaluators.db',port=8772):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path!='/telemetry':self.send_error(404);return
            registry=EvaluatorRegistry(identity_db)
            runtime=GovernanceRuntime(state_db,registry)
            try:data=json.dumps(runtime.telemetry()).encode()
            finally:runtime.close();registry.close()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers();self.wfile.write(data)
    ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()

if __name__=='__main__':serve()
