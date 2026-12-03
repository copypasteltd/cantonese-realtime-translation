import json,urllib.request,urllib.error
for url in ['http://127.0.0.1:18930/health','http://127.0.0.1:18930/v1/capabilities','http://127.0.0.1:18931/health']:
 try:
  with urllib.request.urlopen(url,timeout=3) as r:value=json.load(r)
  print(json.dumps({'url':url,'value':value},ensure_ascii=False))
 except Exception as e:print(json.dumps({'url':url,'error':type(e).__name__},ensure_ascii=False))
