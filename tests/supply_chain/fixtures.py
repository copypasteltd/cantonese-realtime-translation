"""Synthetic declarations and source archive bytes; no package manager/runtime."""
import hashlib
import json
from tooling.supply_chain.declarations import MANIFEST_PATHS,inventory_documents
from tooling.supply_chain.archive import build_source_archive
from tooling.dependency_inventory import canonical_bytes


def documents():
    data={path:''for path in MANIFEST_PATHS}
    data.update({'requirements.txt':'fastapi>=0.1,<1\n','requirements.lock':'fastapi==0.5\n',
                 'requirements-inference.lock':'-r requirements.lock\nnumpy==1.2\n',
                 'services/api/requirements.txt':'fastapi>=0.1,<1\n',
                 'services/inference-worker/requirements.txt':'fastapi>=0.1,<1\nnumpy>=1,<2\n',
                 'apps/chrome-extension/src/manifest.json':json.dumps({'manifest_version':3,'name':'Fixture','version':'0.0.0'}),
                 'apps/windows/CantoneseCaption.Windows.csproj':'<Project><ItemGroup><PackageReference Include="Fixture" Version="[1.2.3]" /></ItemGroup></Project>',
                 'apps/android/app/build.gradle.kts':'dependencies { implementation("test.fixture:fixture:1.2.3") }',
                 'apps/android/build.gradle.kts':'plugins { id("com.android.application") version "8.9.2" apply false }',
                 'apps/android/settings.gradle.kts':'rootProject.name = "Fixture"',
                 'apps/macos/Package.swift':'// swift-tools-version: 5.9\nimport PackageDescription',
                 'apps/ios/project.yml':'name: Fixture\n'})
    for path in MANIFEST_PATHS:
        if path.endswith('package.json'):
            data[path]=json.dumps({'name':'fixture'if path=='package.json'else'@fixture/'+path.split('/')[1],
                                   'version':'0.0.1','private':True})
    return data


def summary():
    return {'phase':'code-build-only','passed':True,'service_start_allowed':False,'model_load_allowed':False,
            'browser_start_allowed':False,'native_compilation_verified':False,
            'steps':[{'name':'fixture','exit_code':0,'passed':True}], 'executed_test_assertions':1}


def source_files():
    docs=documents()
    files={name:text.encode('utf-8')for name,text in docs.items()}
    files.update({'README.md':b'Synthetic only','AGENTS.md':b'CODE BUILD ONLY',
                  'artifacts/code-check/summary.json':canonical_bytes(summary()),
                  'artifacts/dependency-inventory.json':canonical_bytes(inventory_documents(docs))})
    return files


def archive():return build_source_archive(source_files(),'0.0.1')
