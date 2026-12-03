"""Static/reference tests only. Not physical microphone or compilation evidence."""
import json, pathlib, plistlib, struct, unittest
import xml.etree.ElementTree as ET
ROOT = pathlib.Path(__file__).resolve().parents[2]
APPS = ('windows', 'macos', 'android', 'ios')
def read(app, path): return (ROOT/'apps'/app/path).read_text(encoding='utf-8')
def encode(epoch, seq, pts, pcm):
    if not pcm or len(pcm)%2 or len(pcm)>6400: raise ValueError('invalid PCM')
    return struct.pack('!4sBBHIQQIII', b'CAV1',1,0,40,epoch,seq,pts,len(pcm)//2,len(pcm),0)+pcm
class NativeSourceTests(unittest.TestCase):
    def test_entries_build_permissions(self):
        expected = {'windows':['App.xaml','App.xaml.cs','CantoneseCaption.Windows.csproj','app.manifest','permissions.json','build.ps1'], 'macos':['Sources/App.swift','Package.swift','Info.plist','permissions.entitlements','build.sh'], 'android':['app/src/main/java/local/cantonese/caption/MainActivity.kt','settings.gradle.kts','app/build.gradle.kts','app/src/main/AndroidManifest.xml','build.ps1'], 'ios':['Sources/App.swift','project.yml','Info.plist','build.sh']}
        for app, paths in expected.items():
            for path in paths+['README.md','capabilities.json','.gitignore']: self.assertTrue((ROOT/'apps'/app/path).is_file(), (app,path))
    def test_no_cross_app_paths_or_webviews(self):
        for app in APPS:
            for p in (ROOT/'apps'/app).rglob('*'):
                if not p.is_file() or p.suffix not in {'.cs','.swift','.kt','.kts','.csproj','.xaml','.yml'} or any(x in {'bin','obj','.build','build','.gradle'} for x in p.parts): continue
                text=p.read_text(encoding='utf-8')
                for forbidden in ['WebView','WKWebView','android.webkit','../../','apps/windows','apps/macos','apps/android','apps/ios','apps/web']: self.assertNotIn(forbidden,text,str(p))
    def test_truthful_capabilities(self):
        for app in APPS:
            c=json.loads(read(app,'capabilities.json')); self.assertEqual(c['platform'],app); self.assertFalse(c['webview']); self.assertEqual(c['build']['status'],'not_built')
            self.assertIn('not_',c['capture']['microphone']['status'])
            self.assertIn('source_implemented',c['transport']['audio_upload'])
            self.assertFalse(c.get('production_ready',False))
            self.assertFalse(c.get('verification',{}).get('compiled',False))
            self.assertFalse(c.get('verification',{}).get('device_tested',False))
            if app in ('android','ios'):
                self.assertFalse(c['capture']['system_audio']['enabled']); self.assertFalse(c['capture']['local_diagnostic_uploads'])
            else:
                self.assertTrue(c['capture']['system_audio']['enabled']); self.assertIn('not_device_verified',c['capture']['system_audio']['status'])
    def test_android_permissions(self):
        n='{http://schemas.android.com/apk/res/android}'; doc=ET.fromstring(read('android','app/src/main/AndroidManifest.xml'))
        self.assertEqual({e.attrib[n+'name'] for e in doc.findall('uses-permission')},{'android.permission.'+p for p in ['INTERNET','RECORD_AUDIO','FOREGROUND_SERVICE','FOREGROUND_SERVICE_MICROPHONE','POST_NOTIFICATIONS']})
        service=doc.find('application/service'); self.assertEqual(service.attrib[n+'exported'],'false'); self.assertEqual(service.attrib[n+'foregroundServiceType'],'microphone')
        t=read('android','app/src/main/java/local/cantonese/caption/MicrophoneService.kt')
        for token in ['startForeground','START_NOT_STICKY','stopSource','onDestroy']:self.assertIn(token,t)
        worker=read('android','app/src/main/java/local/cantonese/caption/AudioRecordWorker.kt')
        for token in ['AudioRecord.Builder','READ_BLOCKING','release()','requestStop']:self.assertIn(token,worker)
        self.assertNotIn('newWebSocket',worker)
    def test_apple_permission_and_native_sources(self):
        for app in ['macos','ios']:
            p=plistlib.loads(read(app,'Info.plist').encode()); self.assertTrue(p['NSMicrophoneUsageDescription']); self.assertNotIn('NSAllowsArbitraryLoads',p.get('NSAppTransportSecurity',{})); self.assertIn('AVAudioEngine',read(app,'Sources/NativeCapture.swift'))
        t=read('macos','Sources/NativeCapture.swift')
        for token in ['configuration.capturesAudio','macOS 15.0','configuration.captureMicrophone','stopCapture']:self.assertIn(token,t)
        t=read('ios','Sources/NativeCapture.swift')
        for token in ['requestRecordPermission','setCategory(.record','removeTap','setActive(false','interruptionNotification']: self.assertIn(token,t)
    def test_windows_real_audio_source(self):
        t=read('windows','Native/WinMmMicrophone.cs')
        for token in ['winmm.dll','waveInOpen','waveInStart','waveInStop','waveInReset','waveInClose','rate = 16000','bits = 16','channels = 1']: self.assertIn(token,t)
        self.assertNotIn('AudioStream',t)
    def test_memory_auth_and_no_url_tokens(self):
        for app,path in {'windows':'Native/ApiClient.cs','macos':'Sources/NativeAPI.swift','ios':'Sources/NativeAPI.swift','android':'app/src/main/java/local/cantonese/caption/NativeApi.kt'}.items():
            t=read(app,path); self.assertIn('v1/auth/client-login',t); self.assertIn('Bearer',t)
            for forbidden in ['?token=','?password=','localStorage.','UserDefaults.','SharedPreferences.','getSharedPreferences(','File.Write']:self.assertNotIn(forbidden,t)
    def test_cav1_reference_vectors(self):
        for v in json.loads((pathlib.Path(__file__).parent/'protocol-vectors.json').read_text())['vectors']:
            frame=encode(v['epoch'],int(v['sequence']),int(v['pts_samples']),bytes.fromhex(v['pcm_hex'])); self.assertEqual(frame.hex(),v['expected_hex']); self.assertEqual(frame[6:8],bytes([0,40]))
    def test_pcm_bounds(self):
        for pcm in [b'',b'x',bytes(6402)]:
            with self.assertRaises(ValueError): encode(1,0,0,pcm)
        self.assertEqual(len(encode(1,0,0,bytes(6400))),6440)
    def test_native_encoder_network_order(self):
        w=read('windows','Native/Cav1.cs')
        for token in ['WriteUInt32BigEndian','WriteUInt64BigEndian','AsSpan(12)','AsSpan(20)','AsSpan(28)','AsSpan(32)','AsSpan(36)']: self.assertIn(token,w)
        for app in ['macos','ios']: self.assertIn('bigEndian',read(app,'Sources/Cav1.swift'))
        self.assertIn('ByteOrder.BIG_ENDIAN',read('android','app/src/main/java/local/cantonese/caption/Cav1.kt'))
    def test_windows_bounded_stream_flow(self):
        t=read('windows','Native/AudioStream.cs')
        for token in ['authenticate','stream_token','CreateBounded<byte[]>','audio.ack','credit_ms','accepted_pts_end','stream.ended','TryEnqueue']: self.assertIn(token,t)
        self.assertNotIn('?token=',t)
if __name__=='__main__': unittest.main(verbosity=2)
