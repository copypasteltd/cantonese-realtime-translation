import importlib.metadata as m, shutil, json
packages=["fastapi","uvicorn","pydantic","httpx","websockets","numpy","sherpa-onnx","pytest"]
versions={}
for p in packages:
 try:versions[p]=m.version(p)
 except m.PackageNotFoundError:versions[p]=None
print(json.dumps({"packages":versions,"tools":{x:shutil.which(x) for x in ["dotnet","swift","java","gradle","cl","git"]}},ensure_ascii=False))
