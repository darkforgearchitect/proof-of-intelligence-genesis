"""Opt-in external evidence discovery. Outputs candidates, never 'proven true'."""
import json,os,urllib.parse,urllib.request

def _json_request(url,payload=None,headers=None,timeout=20):
 data=None if payload is None else json.dumps(payload).encode()
 request=urllib.request.Request(url,data=data,headers=headers or {})
 with urllib.request.urlopen(request,timeout=timeout) as response:
  if response.status!=200:raise RuntimeError('Grounding provider error')
  return json.load(response)

def google_grounding(query,model='gemini-2.5-flash'):
 key=os.environ.get('GEMINI_API_KEY')
 if not key:raise RuntimeError('Set GEMINI_API_KEY in your local environment')
 if not query.strip() or len(query)>2000:raise ValueError('Invalid query')
 url='https://<scrubbed-url-domain>/v1beta/models/'+urllib.parse.quote(model,safe='.-')+':generateContent'
 data=_json_request(url,{'contents':[{'parts':[{'text':'Find source evidence for this claim, distinguish corroboration from contradiction, and state uncertainty: '+query}]}],'tools':[{'google_search':{}}]},headers={'Content-Type':'application/json','x-goog-api-key':key})
 candidates=data.get('candidates',[])
 result=[]
 for candidate in candidates:
  metadata=candidate.get('groundingMetadata') or {}
  for chunk in metadata.get('groundingChunks',[]):
   web=chunk.get('web') or {}
   if web.get('uri'):result.append({'provider':'google_grounding','url':web['uri'],'title':web.get('title',''),'stance':'unclear'})
 return result

def crossref_doi(doi):
 doi=doi.strip().removeprefix('https://<scrubbed-url-domain>')
 if not doi.startswith('10.') or len(doi)>250:raise ValueError('Invalid DOI')
 url='https://<scrubbed-url-domain>/works/'+urllib.parse.quote(doi,safe='')
 data=_json_request(url,headers={'User-Agent':'DeepML-PoI-Research/0.3 (metadata lookup)'})['message']
 return {'provider':'crossref','doi':data.get('DOI'),'title':(data.get('title') or [''])[0],'type':data.get('type'),'url':data.get('URL'),'stance':'unclear'}
