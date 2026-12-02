import os
import re
import glob

# 1. AndroidManifest.xml me sabhi Android versions ki Bluetooth/Location permissions
manifest_path = "android/app/src/main/AndroidManifest.xml"
if os.path.exists(manifest_path):
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = f.read()

    perms = [
        "android.permission.BLUETOOTH",
        "android.permission.BLUETOOTH_ADMIN",
        "android.permission.BLUETOOTH_SCAN",
        "android.permission.BLUETOOTH_CONNECT",
        "android.permission.BLUETOOTH_ADVERTISE",
        "android.permission.ACCESS_FINE_LOCATION",
        "android.permission.ACCESS_COARSE_LOCATION",
    ]
    perm_lines = []
    for p in perms:
        if p not in manifest:
            perm_lines.append(f'    <uses-permission android:name="{p}" />')

    if perm_lines:
        manifest = manifest.replace(
            "<application",
            "\n".join(perm_lines) + "\n\n    <application",
            1,
        )
        with open(manifest_path, "w", encoding="utf-8") as f:
            f.write(manifest)
    print("AndroidManifest.xml updated.")

# 2. Web files me JS Bluetooth interface names detect karna
detected_ifaces = set(["LudoBT", "AndroidBT", "BluetoothBridge", "NativeBT"])
web_roots = ["android/app/src/main/assets/public"]
env_web = os.environ.get("WEB_DIR", "")
if env_web and os.path.exists(env_web):
    web_roots.append(env_web)

for root in web_roots:
    for ext in ("*.html", "*.js"):
        for fp in glob.glob(os.path.join(root, "**", ext), recursive=True):
            try:
                txt = open(fp, "r", encoding="utf-8", errors="ignore").read()
                for m in re.findall(r"window\.([A-Za-z0-9_]*BT[A-Za-z0-9_]*|Bluetooth[A-Za-z0-9_]*)\.", txt):
                    detected_ifaces.add(m)
            except Exception:
                pass

# 3. MainActivity.java: Auto-Host (background) + Live Nearby Scan + Direct Connect + Hardware Volume Control
main_activities = glob.glob("android/app/src/main/java/**/MainActivity.java", recursive=True)
if main_activities:
    ma_path = main_activities[0]
    old_ma = open(ma_path, "r", encoding="utf-8", errors="ignore").read()
    pkg_match = re.search(r"package\s+([a-zA-Z0-9_.]+)\s*;", old_ma)
    pkg_name = pkg_match.group(1) if pkg_match else "com.satish.ludoroyal"

    for m in re.findall(r'addJavascriptInterface\s*\(\s*[^,]+,\s*"([^"]+)"\s*\)', old_ma):
        detected_ifaces.add(m)

    iface_regs = "\n".join(
        [f'            wv.addJavascriptInterface(btBridge, "{name}");' for name in sorted(detected_ifaces)]
    )

    java_code = r'''package __PACKAGE_NAME__;

import android.Manifest;
import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothServerSocket;
import android.bluetooth.BluetoothSocket;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import com.getcapacitor.BridgeActivity;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {
    private static final UUID SPP_UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
    private static final int REQ_BT_PERMS = 4021;
    private static final int REQ_ENABLE_BT = 4022;

    private BluetoothAdapter btAdapter;
    private BluetoothSocket activeSocket;
    private BluetoothServerSocket insecureServer;
    private BluetoothServerSocket secureServer;
    private volatile boolean hostRunning = false;
    private volatile boolean pendingScan = false;
    private String connectedDeviceName = "";

    private final Map<String, JSONObject> foundDevices = new HashMap<>();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private final BroadcastReceiver discoveryReceiver = new BroadcastReceiver() {
        @SuppressLint("MissingPermission")
        @Override
        public void onReceive(Context context, Intent intent) {
            String action = intent.getAction();
            if (BluetoothDevice.ACTION_FOUND.equals(action)) {
                BluetoothDevice dev = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                if (dev != null && dev.getAddress() != null) {
                    try {
                        String addr = dev.getAddress();
                        String name = null;
                        try { name = dev.getName(); } catch (Exception ignored) {}
                        if (name == null || name.trim().isEmpty()) {
                            name = "Phone (" + addr.substring(Math.max(0, addr.length() - 5)) + ")";
                        }
                        JSONObject obj = new JSONObject();
                        obj.put("name", name);
                        obj.put("address", addr);
                        obj.put("paired", dev.getBondState() == BluetoothDevice.BOND_BONDED);
                        foundDevices.put(addr, obj);
                        pushDeviceListToWeb(true);
                    } catch (Exception ignored) {}
                }
            } else if (BluetoothAdapter.ACTION_DISCOVERY_FINISHED.equals(action)) {
                pushDeviceListToWeb(false);
            } else if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
                int state = intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR);
                if (state == BluetoothAdapter.STATE_ON) {
                    startBackgroundHost();
                    if (pendingScan) {
                        pendingScan = false;
                        beginDiscovery();
                    }
                }
            }
        }
    };

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setVolumeControlStream(AudioManager.STREAM_MUSIC);

        btAdapter = BluetoothAdapter.getDefaultAdapter();

        IntentFilter filter = new IntentFilter();
        filter.addAction(BluetoothDevice.ACTION_FOUND);
        filter.addAction(BluetoothAdapter.ACTION_DISCOVERY_FINISHED);
        filter.addAction(BluetoothAdapter.ACTION_STATE_CHANGED);
        registerReceiver(discoveryReceiver, filter);

        try {
            WebView wv = this.bridge.getWebView();
            LudoBTBridge btBridge = new LudoBTBridge();
__INTERFACE_REGISTRATIONS__
        } catch (Exception ignored) {}

        mainHandler.postDelayed(() -> {
            if (hasAllBtPermissions()) {
                startBackgroundHost();
            } else {
                requestAllBtPermissions(false);
            }
        }, 1200);
    }

    private boolean hasAllBtPermissions() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            return ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED
                && ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
        }
        return ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    private void requestAllBtPermissions(boolean startScanAfter) {
        pendingScan = startScanAfter;
        List<String> needed = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED)
                needed.add(Manifest.permission.BLUETOOTH_SCAN);
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED)
                needed.add(Manifest.permission.BLUETOOTH_CONNECT);
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_ADVERTISE) != PackageManager.PERMISSION_GRANTED)
                needed.add(Manifest.permission.BLUETOOTH_ADVERTISE);
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            needed.add(Manifest.permission.ACCESS_FINE_LOCATION);
        }
        if (!needed.isEmpty()) {
            ActivityCompat.requestPermissions(this, needed.toArray(new String[0]), REQ_BT_PERMS);
        } else {
            startBackgroundHost();
            if (pendingScan) {
                pendingScan = false;
                beginDiscovery();
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_BT_PERMS && hasAllBtPermissions()) {
            startBackgroundHost();
            if (pendingScan) {
                pendingScan = false;
                beginDiscovery();
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_ENABLE_BT && btAdapter != null && btAdapter.isEnabled()) {
            startBackgroundHost();
            if (pendingScan) {
                pendingScan = false;
                beginDiscovery();
            }
        }
    }

    @SuppressLint("MissingPermission")
    private synchronized void startBackgroundHost() {
        if (hostRunning || btAdapter == null || !btAdapter.isEnabled() || !hasAllBtPermissions()) return;
        hostRunning = true;

        new Thread(() -> {
            try {
                insecureServer = btAdapter.listenUsingInsecureRfcommWithServiceRecord("LudoRoyalOpen", SPP_UUID);
                while (hostRunning && insecureServer != null) {
                    BluetoothSocket sock = insecureServer.accept();
                    if (sock != null) handleAcceptedSocket(sock);
                }
            } catch (Exception ignored) {
                hostRunning = false;
            }
        }).start();

        new Thread(() -> {
            try {
                secureServer = btAdapter.listenUsingRfcommWithServiceRecord("LudoRoyalSecure", SPP_UUID);
                while (hostRunning && secureServer != null) {
                    BluetoothSocket sock = secureServer.accept();
                    if (sock != null) handleAcceptedSocket(sock);
                }
            } catch (Exception ignored) {}
        }).start();
    }

    @SuppressLint("MissingPermission")
    private void handleAcceptedSocket(BluetoothSocket sock) {
        try {
            if (activeSocket != null && activeSocket != sock) {
                try { activeSocket.close(); } catch (Exception ignored) {}
            }
            activeSocket = sock;
            String name = "Connected Phone";
            try {
                if (sock.getRemoteDevice() != null && sock.getRemoteDevice().getName() != null) {
                    name = sock.getRemoteDevice().getName();
                }
            } catch (Exception ignored) {}
            connectedDeviceName = name;
            notifyStatusToWeb("CONNECTED", connectedDeviceName);
            startReaderThread(sock);
        } catch (Exception ignored) {}
    }

    @SuppressLint("MissingPermission")
    private void beginDiscovery() {
        if (btAdapter == null) {
            notifyStatusToWeb("ERROR", "Is phone me Bluetooth nahi hai");
            return;
        }
        if (!hasAllBtPermissions()) {
            requestAllBtPermissions(true);
            return;
        }
        if (!btAdapter.isEnabled()) {
            pendingScan = true;
            Intent enableBt = new Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE);
            startActivityForResult(enableBt, REQ_ENABLE_BT);
            return;
        }
        startBackgroundHost();
        foundDevices.clear();

        try {
            Set<BluetoothDevice> bonded = btAdapter.getBondedDevices();
            if (bonded != null) {
                for (BluetoothDevice d : bonded) {
                    JSONObject obj = new JSONObject();
                    String n = d.getName();
                    if (n == null || n.trim().isEmpty()) n = d.getAddress();
                    obj.put("name", n);
                    obj.put("address", d.getAddress());
                    obj.put("paired", true);
                    foundDevices.put(d.getAddress(), obj);
                }
            }
        } catch (Exception ignored) {}

        pushDeviceListToWeb(true);
        try {
            if (btAdapter.isDiscovering()) btAdapter.cancelDiscovery();
            btAdapter.startDiscovery();
        } catch (Exception ignored) {}
    }

    @SuppressLint("MissingPermission")
    private void connectToAddress(String address) {
        new Thread(() -> {
            try {
                if (btAdapter == null || !hasAllBtPermissions()) return;
                notifyStatusToWeb("CONNECTING", address);
                if (btAdapter.isDiscovering()) {
                    btAdapter.cancelDiscovery();
                    Thread.sleep(300);
                }
                BluetoothDevice device = btAdapter.getRemoteDevice(address);
                BluetoothSocket sock = null;

                try {
                    sock = device.createInsecureRfcommSocketToServiceRecord(SPP_UUID);
                    sock.connect();
                } catch (Exception e1) {
                    try { if (sock != null) sock.close(); } catch (Exception ignored) {}
                    sock = null;
                }

                if (sock == null) {
                    try {
                        sock = device.createRfcommSocketToServiceRecord(SPP_UUID);
                        sock.connect();
                    } catch (Exception e2) {
                        try { if (sock != null) sock.close(); } catch (Exception ignored) {}
                        sock = null;
                    }
                }

                if (sock == null) {
                    try {
                        Method m = device.getClass().getMethod("createRfcommSocket", int.class);
                        sock = (BluetoothSocket) m.invoke(device, 1);
                        sock.connect();
                    } catch (Exception e3) {
                        try { if (sock != null) sock.close(); } catch (Exception ignored) {}
                        sock = null;
                    }
                }

                if (sock != null && sock.isConnected()) {
                    if (activeSocket != null) {
                        try { activeSocket.close(); } catch (Exception ignored) {}
                    }
                    activeSocket = sock;
                    String name = device.getName();
                    if (name == null || name.trim().isEmpty()) name = address;
                    connectedDeviceName = name;
                    notifyStatusToWeb("CONNECTED", connectedDeviceName);
                    startReaderThread(sock);
                } else {
                    notifyStatusToWeb("FAILED", "Connect nahi hua. Doosre phone par Play Ludo khula aur Bluetooth ON rakhein.");
                }
            } catch (Exception e) {
                notifyStatusToWeb("FAILED", "Connection error: " + e.getMessage());
            }
        }).start();
    }

    private void startReaderThread(BluetoothSocket sock) {
        new Thread(() -> {
            try {
                BufferedReader reader = new BufferedReader(
                    new InputStreamReader(sock.getInputStream(), StandardCharsets.UTF_8)
                );
                String line;
                while ((line = reader.readLine()) != null) {
                    final String msg = line;
                    mainHandler.post(() -> evalJs(
                        "if(window.__onLudoBtMessage) window.__onLudoBtMessage(" + JSONObject.quote(msg) + ");"
                    ));
                }
            } catch (Exception ignored) {
            } finally {
                if (activeSocket == sock) {
                    activeSocket = null;
                    connectedDeviceName = "";
                    notifyStatusToWeb("DISCONNECTED", "");
                }
            }
        }).start();
    }

    private void sendOverSocket(String data) {
        if (activeSocket == null || !activeSocket.isConnected() || data == null) return;
        final String payload = data.endsWith("\n") ? data : (data + "\n");
        new Thread(() -> {
            try {
                OutputStream os = activeSocket.getOutputStream();
                os.write(payload.getBytes(StandardCharsets.UTF_8));
                os.flush();
            } catch (Exception ignored) {}
        }).start();
    }

    private void pushDeviceListToWeb(boolean scanning) {
        try {
            JSONArray arr = new JSONArray();
            for (JSONObject obj : foundDevices.values()) arr.put(obj);
            final String js = "if(window.__onLudoBtDevices) window.__onLudoBtDevices("
                + arr.toString() + "," + (scanning ? "true" : "false") + ");";
            mainHandler.post(() -> evalJs(js));
        } catch (Exception ignored) {}
    }

    private void notifyStatusToWeb(String status, String info) {
        final String js = "if(window.__onLudoBtStatus) window.__onLudoBtStatus("
            + JSONObject.quote(status) + "," + JSONObject.quote(info == null ? "" : info) + ");";
        mainHandler.post(() -> evalJs(js));
    }

    private void evalJs(String script) {
        try {
            if (this.bridge != null && this.bridge.getWebView() != null) {
                this.bridge.getWebView().evaluateJavascript(script, null);
            }
        } catch (Exception ignored) {}
    }

    @Override
    public void onDestroy() {
        hostRunning = false;
        try { unregisterReceiver(discoveryReceiver); } catch (Exception ignored) {}
        try { if (activeSocket != null) activeSocket.close(); } catch (Exception ignored) {}
        try { if (insecureServer != null) insecureServer.close(); } catch (Exception ignored) {}
        try { if (secureServer != null) secureServer.close(); } catch (Exception ignored) {}
        super.onDestroy();
    }

    public class LudoBTBridge {
        @JavascriptInterface
        public void startScan() {
            mainHandler.post(() -> beginDiscovery());
        }

        @JavascriptInterface
        public void connect(String address) {
            connectToAddress(address);
        }

        @JavascriptInterface
        public void disconnect() {
            try { if (activeSocket != null) activeSocket.close(); } catch (Exception ignored) {}
            activeSocket = null;
            connectedDeviceName = "";
            notifyStatusToWeb("DISCONNECTED", "");
        }

        @JavascriptInterface
        public void send(String data) {
            sendOverSocket(data);
        }

        @JavascriptInterface
        public void sendMessage(String data) {
            sendOverSocket(data);
        }

        @JavascriptInterface
        public void sendData(String data) {
            sendOverSocket(data);
        }

        @JavascriptInterface
        public boolean isConnected() {
            return activeSocket != null && activeSocket.isConnected();
        }

        @JavascriptInterface
        public String getConnectedName() {
            return connectedDeviceName;
        }

        @JavascriptInterface
        public void openMenu() {
            mainHandler.post(() -> evalJs("if(window.__openControlPanelBtModal) window.__openControlPanelBtModal();"));
        }

        @JavascriptInterface
        public void openDialog() {
            openMenu();
        }

        @JavascriptInterface
        public void showMenu() {
            openMenu();
        }
    }
}
'''
    java_code = java_code.replace("__PACKAGE_NAME__", pkg_name)
    java_code = java_code.replace("__INTERFACE_REGISTRATIONS__", iface_regs)
    with open(ma_path, "w", encoding="utf-8") as f:
        f.write(java_code)
    print("Updated MainActivity.java at:", ma_path)

# 4. Web UI script:
# - Ludo Ringtone (Menu/Home/Control Panel me baje, Play Ludo start hote hi band ho jaye)
# - Play Ludo bilkul saaf (koi BT button nahi)
# - Control Panel me Bluetooth Scan/Connect + 4 Color Live Turn Signal + 2/3/4 Players Name & Color
# - Sound 1.6x boost
enhancements_js = r'''(function () {
  if (window.__ludoEnhancementsLoaded) return;
  window.__ludoEnhancementsLoaded = true;

  // --- A. SOUND BOOST (1.6x) ---
  const SOUND_BOOST = 1.6;
  const RawAC = window.AudioContext || window.webkitAudioContext;
  if (RawAC && !RawAC.__ludoBoosted) {
    const WrappedAC = function () {
      const ctx = new RawAC();
      const boostGain = ctx.createGain();
      boostGain.gain.value = SOUND_BOOST;
      boostGain.connect(ctx.destination);
      try {
        Object.defineProperty(ctx, "destination", { get: () => boostGain });
      } catch (e) {}
      return ctx;
    };
    WrappedAC.prototype = RawAC.prototype;
    WrappedAC.__ludoBoosted = true;
    window.AudioContext = WrappedAC;
    if (window.webkitAudioContext) window.webkitAudioContext = WrappedAC;
  }

  const origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    try { this.volume = 1.0; } catch (e) {}
    return origPlay.apply(this, arguments);
  };

  // --- B. LUDO RINGTONE (Har jagah baje, Play Ludo start hote hi band ho jaye) ---
  let bgmCtx = null;
  let bgmTimer = null;
  let bgmPlaying = false;
  let userInteracted = false;
  let currentIsPlayBoard = false;

  // Cheerful Ludo-style melody notes (Hz)
  const LUDO_MELODY = [
    523.25, 659.25, 783.99, 659.25, 880.00, 783.99, 659.25, 587.33,
    523.25, 659.25, 783.99, 1046.50, 880.00, 783.99, 659.25, 0
  ];
  let noteIdx = 0;

  function playMelodyNote() {
    if (!bgmPlaying || currentIsPlayBoard || document.hidden) return;
    try {
      if (!bgmCtx && RawAC) bgmCtx = new RawAC();
      if (!bgmCtx) return;
      if (bgmCtx.state === "suspended") bgmCtx.resume();

      const freq = LUDO_MELODY[noteIdx % LUDO_MELODY.length];
      noteIdx++;
      if (freq > 0) {
        const osc = bgmCtx.createOscillator();
        const gain = bgmCtx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(freq, bgmCtx.currentTime);
        gain.gain.setValueAtTime(0.001, bgmCtx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.14, bgmCtx.currentTime + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.001, bgmCtx.currentTime + 0.24);
        osc.connect(gain);
        gain.connect(bgmCtx.destination);
        osc.start();
        osc.stop(bgmCtx.currentTime + 0.25);
      }
    } catch (e) {}
  }

  function startLudoRingtone() {
    if (bgmPlaying || currentIsPlayBoard || !userInteracted || document.hidden) return;
    bgmPlaying = true;
    playMelodyNote();
    bgmTimer = setInterval(playMelodyNote, 280);
  }

  function stopLudoRingtone() {
    bgmPlaying = false;
    if (bgmTimer) {
      clearInterval(bgmTimer);
      bgmTimer = null;
    }
  }

  function onFirstUserTouch() {
    userInteracted = true;
    if (!currentIsPlayBoard) startLudoRingtone();
  }
  document.addEventListener("pointerdown", onFirstUserTouch, { passive: true });
  document.addEventListener("touchstart", onFirstUserTouch, { passive: true });
  document.addEventListener("click", onFirstUserTouch, { passive: true });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopLudoRingtone();
    else if (!currentIsPlayBoard) startLudoRingtone();
  });

  // --- C. STYLES ---
  const style = document.createElement("style");
  style.textContent = `
    .ludo-hidden-board-bt { display: none !important; visibility: hidden !important; pointer-events: none !important; }
    #ludo-cp-panel-box {
      display: none;
      margin: 8px auto;
      padding: 10px 12px;
      border-radius: 14px;
      background: rgba(15, 23, 42, 0.96);
      border: 1.5px solid #38bdf8;
      color: #fff;
      font-family: sans-serif;
      max-width: 96%;
      box-sizing: border-box;
    }
    #ludo-cp-bt-btn {
      border: none;
      border-radius: 999px;
      cursor: pointer;
      font-weight: 700;
      font-family: sans-serif;
      background: linear-gradient(135deg, #2563eb, #06b6d4);
      color: #fff;
      padding: 7px 14px;
      font-size: 12px;
    }
    #ludo-cp-bt-btn.connected {
      background: linear-gradient(135deg, #16a34a, #22c55e);
    }
    #ludo-cp-turn-signal {
      display: none;
      margin-top: 8px;
      padding: 6px 10px;
      border-radius: 10px;
      background: rgba(30, 41, 59, 0.95);
      border: 1px solid #facc15;
      font-size: 12px;
      font-weight: 800;
      text-align: center;
      color: #fde047;
    }
    #ludo-cp-players-list {
      display: none;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px solid rgba(148, 163, 184, 0.25);
    }
    .ludo-player-chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 800;
      opacity: 0.85;
      transition: transform 0.2s, box-shadow 0.2s;
    }
    .ludo-player-chip.active-turn {
      opacity: 1;
      transform: scale(1.06);
      box-shadow: 0 0 12px #ffffff, 0 0 18px #facc15;
      border-width: 2px !important;
    }
    .ludo-chip-red { background: #dc2626; border: 1.5px solid #fca5a5; color: #ffffff; }
    .ludo-chip-green { background: #16a34a; border: 1.5px solid #86efac; color: #ffffff; }
    .ludo-chip-yellow { background: #facc15; border: 1.5px solid #fef08a; color: #111827; }
    .ludo-chip-blue { background: #2563eb; border: 1.5px solid #93c5fd; color: #ffffff; }
    #ludo-bt-modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 99999;
      background: rgba(0,0,0,0.75);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 16px;
      font-family: sans-serif;
    }
    #ludo-bt-modal {
      width: 100%;
      max-width: 360px;
      background: #0f172a;
      border: 1.5px solid #38bdf8;
      border-radius: 16px;
      padding: 16px;
      color: #f8fafc;
      box-shadow: 0 15px 35px rgba(0,0,0,0.75);
    }
    .ludo-bt-dev-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      background: #1e293b;
      border: 1px solid #334155;
      border-radius: 10px;
      padding: 10px 12px;
      margin-top: 8px;
      cursor: pointer;
    }
    .ludo-bt-dev-item:active { background: #2563eb; }
  `;
  document.head.appendChild(style);

  // --- D. CONTROL PANEL BOX ---
  const cpBox = document.createElement("div");
  cpBox.id = "ludo-cp-panel-box";
  cpBox.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
      <button type="button" id="ludo-cp-bt-btn">🔵 Connect Bluetooth</button>
      <span id="ludo-cp-count-label" style="font-size:12px;font-weight:700;color:#fde047;"></span>
    </div>
    <div id="ludo-cp-turn-signal"></div>
    <div id="ludo-cp-players-list"></div>
  `;
  document.body.appendChild(cpBox);

  // --- E. BLUETOOTH SCANNER MODAL ---
  const modalBackdrop = document.createElement("div");
  modalBackdrop.id = "ludo-bt-modal-backdrop";
  modalBackdrop.innerHTML = `
    <div id="ludo-bt-modal">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong style="font-size:16px;color:#38bdf8;">Bluetooth Connect</strong>
        <button type="button" id="ludo-bt-close" style="background:#334155;color:#fff;border:none;border-radius:8px;padding:4px 10px;font-weight:bold;">X</button>
      </div>
      <div id="ludo-bt-scan-status" style="font-size:12px;color:#94a3b8;margin-top:6px;">
        Aas-paas ke khule Bluetooth phones dhoondh rahe hain...
      </div>
      <div id="ludo-bt-device-list" style="max-height:230px;overflow-y:auto;margin-top:6px;"></div>
      <div style="display:flex;gap:8px;margin-top:12px;">
        <button type="button" id="ludo-bt-rescan" style="flex:1;background:#0284c7;color:#fff;border:none;border-radius:10px;padding:9px;font-weight:bold;">🔄 Scan Again</button>
        <button type="button" id="ludo-bt-disc" style="background:#dc2626;color:#fff;border:none;border-radius:10px;padding:9px 12px;font-weight:bold;display:none;">Disconnect</button>
      </div>
      <div style="font-size:11px;color:#cbd5e1;margin-top:8px;line-height:1.35;">
        Tip: Doosre phone par Play Ludo khula aur Bluetooth ON rakhein.
      </div>
    </div>
  `;
  document.body.appendChild(modalBackdrop);

  window.__openControlPanelBtModal = function () {
    modalBackdrop.style.display = "flex";
    const discBtn = document.getElementById("ludo-bt-disc");
    if (window.LudoBT && window.LudoBT.isConnected && window.LudoBT.isConnected()) {
      discBtn.style.display = "block";
    } else {
      discBtn.style.display = "none";
    }
    if (window.LudoBT && window.LudoBT.startScan) {
      window.LudoBT.startScan();
    }
  };

  cpBox.querySelector("#ludo-cp-bt-btn").onclick = window.__openControlPanelBtModal;
  modalBackdrop.querySelector("#ludo-bt-close").onclick = () => { modalBackdrop.style.display = "none"; };
  modalBackdrop.querySelector("#ludo-bt-rescan").onclick = () => {
    if (window.LudoBT && window.LudoBT.startScan) window.LudoBT.startScan();
  };
  modalBackdrop.querySelector("#ludo-bt-disc").onclick = () => {
    if (window.LudoBT && window.LudoBT.disconnect) window.LudoBT.disconnect();
    modalBackdrop.style.display = "none";
  };

  window.__onLudoBtDevices = function (devices, scanning) {
    const statusEl = document.getElementById("ludo-bt-scan-status");
    const listEl = document.getElementById("ludo-bt-device-list");
    if (!statusEl || !listEl) return;
    statusEl.textContent = scanning
      ? "Scanning... Jis phone se connect karna hai uske naam par click karein:"
      : "Scan poora hua. Neeche phone ke naam par click karein:";

    if (!devices || devices.length === 0) {
      listEl.innerHTML = `<div style="padding:14px;text-align:center;color:#94a3b8;font-size:12px;">Abhi koi Bluetooth phone nahi mila. Doosre phone ka Bluetooth ON karke Scan Again dabayein.</div>`;
      return;
    }
    listEl.innerHTML = "";
    devices.forEach((dev) => {
      const row = document.createElement("div");
      row.className = "ludo-bt-dev-item";
      row.innerHTML = `
        <div>
          <div style="font-weight:bold;font-size:14px;color:#fff;">📱 ${dev.name}</div>
          <div style="font-size:11px;color:#94a3b8;">${dev.paired ? "Paired" : "Nearby Open"} • ${dev.address}</div>
        </div>
        <span style="background:#22c55e;color:#052e16;font-weight:bold;font-size:11px;padding:4px 10px;border-radius:999px;">Connect</span>
      `;
      row.onclick = () => {
        statusEl.textContent = dev.name + " se connect ho raha hai...";
        if (window.LudoBT && window.LudoBT.connect) {
          window.LudoBT.connect(dev.address);
        }
      };
      listEl.appendChild(row);
    });
  };

  // --- F. PLAYER NAME + COLOR + LIVE TURN SIGNAL (Board -> Control Panel) ---
  const savedTypedNames = { Red: "", Green: "", Yellow: "", Blue: "" };

  function captureTypedPlayerNames() {
    const inputs = Array.from(document.querySelectorAll('input[type="text"], input:not([type])'));
    const colorKeys = ["Red", "Green", "Yellow", "Blue"];
    inputs.forEach((inp, idx) => {
      const val = (inp.value || "").trim();
      if (!val) return;
      const hint = (
        (inp.placeholder || "") + " " +
        (inp.id || "") + " " +
        (inp.name || "") + " " +
        ((inp.parentElement && inp.parentElement.innerText) || "")
      ).toLowerCase();

      if (/red|player\s*1/.test(hint)) savedTypedNames.Red = val;
      else if (/green|player\s*2/.test(hint)) savedTypedNames.Green = val;
      else if (/yellow|player\s*3/.test(hint)) savedTypedNames.Yellow = val;
      else if (/blue|player\s*4/.test(hint)) savedTypedNames.Blue = val;
      else if (idx < 4) savedTypedNames[colorKeys[idx]] = val;
    });
  }

  document.addEventListener("input", captureTypedPlayerNames, true);
  document.addEventListener("change", captureTypedPlayerNames, true);

  function extractPlayerNameFromCard(cardEl, fallbackName) {
    const rawLines = (cardEl.innerText || "")
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);

    const cleanLines = rawLines.filter((line) => {
      if (/^[0-4]\s*\/\s*4$/i.test(line)) return false;
      if (/^home\s*[0-4]\s*\/\s*4$/i.test(line)) return false;
      if (/^(tap\s*dice|roll|rolling|waiting|turn|ludo\s*royal|apna\s*ludo|bot|cpu)$/i.test(line)) return false;
      if (/^player\s*[1-4]'?s?\s*turn$/i.test(line)) return false;
      return line.length >= 2 && line.length <= 24;
    });

    return cleanLines.length > 0 ? cleanLines[0] : fallbackName;
  }

  function detectCurrentTurnFromBoard(playersList) {
    const bodyTxt = document.body.innerText || "";
    if (/player\s*1'?s?\s*turn|red'?s?\s*turn/i.test(bodyTxt)) return "Red";
    if (/player\s*2'?s?\s*turn|green'?s?\s*turn/i.test(bodyTxt)) return "Green";
    if (/player\s*3'?s?\s*turn|yellow'?s?\s*turn/i.test(bodyTxt)) return "Yellow";
    if (/player\s*4'?s?\s*turn|blue'?s?\s*turn/i.test(bodyTxt)) return "Blue";

    // Agar custom name ke saath "'s Turn" likha ho (jaise "Satish's Turn")
    for (const p of playersList) {
      if (p.name) {
        const rx = new RegExp(p.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "'?s?\\s*turn", "i");
        if (rx.test(bodyTxt)) return p.color;
      }
    }
    return "";
  }

  function detectActivePlayersFromBoard() {
    captureTypedPlayerNames();
    const playersMap = {};
    const order = ["Red", "Green", "Yellow", "Blue"];
    const defaults = { Red: "Player 1", Green: "Player 2", Yellow: "Player 3", Blue: "Player 4" };

    const candidates = Array.from(document.querySelectorAll("div, section, article")).filter((el) => {
      const t = (el.innerText || "").trim();
      if (!/home\s*[0-4]\s*\/\s*4/i.test(t) && !/^[0-4]\s*\/\s*4$/m.test(t)) return false;
      const r = el.getBoundingClientRect();
      return r.width > 40 && r.width < window.innerWidth * 0.65 && r.height > 20 && r.height < window.innerHeight * 0.35;
    });

    candidates.forEach((card) => {
      const r = card.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const txt = (card.innerText || "").toLowerCase();

      let color = "";
      if (/\bred\b|player\s*1/.test(txt)) color = "Red";
      else if (/\bgreen\b|player\s*2/.test(txt)) color = "Green";
      else if (/\byellow\b|player\s*3/.test(txt)) color = "Yellow";
      else if (/\bblue\b|player\s*4/.test(txt)) color = "Blue";
      else {
        const isLeft = cx < window.innerWidth / 2;
        const isTop = cy < window.innerHeight / 2;
        if (isTop && isLeft) color = "Red";
        else if (isTop && !isLeft) color = "Green";
        else if (!isTop && !isLeft) color = "Yellow";
        else color = "Blue";
      }

      const fallback = savedTypedNames[color] || defaults[color];
      const pName = extractPlayerNameFromCard(card, fallback);
      if (!playersMap[color] || pName !== defaults[color]) {
        playersMap[color] = { color: color, name: pName };
      }
    });

    if (Object.keys(playersMap).length < 2) {
      const bodyTxt = document.body.innerText || "";
      if (/player\s*1|\bred\b/i.test(bodyTxt)) playersMap["Red"] = { color: "Red", name: savedTypedNames.Red || "Player 1" };
      if (/player\s*2|\bgreen\b/i.test(bodyTxt)) playersMap["Green"] = { color: "Green", name: savedTypedNames.Green || "Player 2" };
      if (/player\s*3|\byellow\b/i.test(bodyTxt)) playersMap["Yellow"] = { color: "Yellow", name: savedTypedNames.Yellow || "Player 3" };
      if (/player\s*4|\bblue\b/i.test(bodyTxt)) playersMap["Blue"] = { color: "Blue", name: savedTypedNames.Blue || "Player 4" };
    }

    const list = order.filter((c) => playersMap[c]).map((c) => playersMap[c]);
    const activeTurn = detectCurrentTurnFromBoard(list);
    return { count: list.length, players: list, activeTurn: activeTurn };
  }

  let lastSentPlayerInfo = "";
  function syncPlayerCountToRemote(force) {
    if (!window.LudoBT || !window.LudoBT.isConnected || !window.LudoBT.isConnected()) return;
    const info = detectActivePlayersFromBoard();
    if (info.count >= 2 && info.count <= 4) {
      const payload = JSON.stringify({
        __ludo_cmd: "PLAYER_INFO",
        count: info.count,
        players: info.players,
        activeTurn: info.activeTurn,
      });
      if (force || payload !== lastSentPlayerInfo) {
        lastSentPlayerInfo = payload;
        window.LudoBT.send(payload);
      }
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function renderPlayersInControlPanel(count, players, activeTurn) {
    const listBox = document.getElementById("ludo-cp-players-list");
    const countLbl = document.getElementById("ludo-cp-count-label");
    const turnEl = document.getElementById("ludo-cp-turn-signal");
    if (!listBox) return;

    const validPlayers = Array.isArray(players) ? players.slice(0, 4) : [];
    const actualCount = validPlayers.length >= 2 ? validPlayers.length : (count >= 2 && count <= 4 ? count : 0);

    if (!actualCount || validPlayers.length < 2) {
      listBox.style.display = "none";
      if (countLbl) countLbl.textContent = "";
      if (turnEl) turnEl.style.display = "none";
      return;
    }

    const meta = {
      Red: { icon: "🔴", cls: "ludo-chip-red" },
      Green: { icon: "🟢", cls: "ludo-chip-green" },
      Yellow: { icon: "🟡", cls: "ludo-chip-yellow" },
      Blue: { icon: "🔵", cls: "ludo-chip-blue" },
    };

    if (countLbl) {
      countLbl.textContent = "👥 " + actualCount + " Players";
    }

    if (turnEl) {
      if (activeTurn && meta[activeTurn]) {
        const activeP = validPlayers.find((p) => p.color === activeTurn);
        const pLabel = activeP && activeP.name ? `${escapeHtml(activeP.name)} (${activeTurn})` : activeTurn;
        turnEl.innerHTML = `⚡ Abhi Chaal: ${meta[activeTurn].icon} ${pLabel}`;
        turnEl.style.display = "block";
      } else {
        turnEl.style.display = "none";
      }
    }

    let html = "";
    validPlayers.forEach((p) => {
      const m = meta[p.color] || { icon: "⚪", cls: "ludo-chip-blue" };
      const isTurn = activeTurn && p.color === activeTurn;
      const cleanName = (p.name || "").trim();
      const label =
        cleanName && cleanName.toLowerCase() !== p.color.toLowerCase()
          ? `${escapeHtml(cleanName)} (${p.color})`
          : p.color;
      html += `<span class="ludo-player-chip ${m.cls} ${isTurn ? "active-turn" : ""}">${m.icon} ${label}${isTurn ? " ⚡" : ""}</span>`;
    });

    listBox.innerHTML = html;
    listBox.style.display = "flex";
  }

  window.__onLudoBtStatus = function (status, info) {
    const cpBtn = document.getElementById("ludo-cp-bt-btn");
    const statusEl = document.getElementById("ludo-bt-scan-status");
    const listBox = document.getElementById("ludo-cp-players-list");
    const countLbl = document.getElementById("ludo-cp-count-label");
    const turnEl = document.getElementById("ludo-cp-turn-signal");

    if (status === "CONNECTED") {
      if (cpBtn) {
        cpBtn.textContent = "🟢 " + (info || "Connected");
        cpBtn.classList.add("connected");
      }
      modalBackdrop.style.display = "none";
      lastSentPlayerInfo = "";
      setTimeout(() => syncPlayerCountToRemote(true), 400);
      if (window.LudoBT && window.LudoBT.send) {
        window.LudoBT.send(JSON.stringify({ __ludo_cmd: "ASK_PLAYERS" }));
      }
    } else if (status === "CONNECTING") {
      if (statusEl) statusEl.textContent = "Connect ho raha hai, kripya rukein...";
    } else if (status === "FAILED") {
      if (statusEl) statusEl.textContent = info || "Connect nahi ho paya, dobara try karein.";
    } else if (status === "DISCONNECTED") {
      if (cpBtn) {
        cpBtn.textContent = "🔵 Connect Bluetooth";
        cpBtn.classList.remove("connected");
      }
      if (listBox) listBox.style.display = "none";
      if (countLbl) countLbl.textContent = "";
      if (turnEl) turnEl.style.display = "none";
    }
  };

  window.__onLudoBtMessage = function (msg) {
    try {
      const parsed = JSON.parse(msg);
      if (parsed && parsed.__ludo_cmd === "PLAYER_INFO") {
        renderPlayersInControlPanel(parsed.count, parsed.players, parsed.activeTurn);
        return;
      }
      if (parsed && parsed.__ludo_cmd === "ASK_PLAYERS") {
        syncPlayerCountToRemote(true);
        return;
      }
    } catch (e) {}

    try {
      window.dispatchEvent(new CustomEvent("ludo-bt-message", { detail: msg }));
      window.dispatchEvent(new MessageEvent("message", { data: msg }));
    } catch (e) {}

    const handlers = ["onBluetoothMessage", "handleBluetoothData", "receiveBTMessage", "onBTData", "onLudoRemoteCommand"];
    handlers.forEach((fn) => {
      if (typeof window[fn] === "function") {
        try { window[fn](msg); } catch (e) {}
      }
    });
  };

  // --- G. SCREEN MODE: Play Ludo (Ringtone OFF + Clean) vs Control Panel (BT + 4 Color Signal + Ringtone ON) ---
  function placeInsideControlPanel(cpContainer) {
    if (!cpContainer) {
      cpBox.style.display = "none";
      return;
    }
    if (cpBox.parentElement !== cpContainer) {
      cpContainer.prepend(cpBox);
    }
    cpBox.style.display = "block";
  }

  function findControlPanelContainer() {
    const allEls = Array.from(document.querySelectorAll("div, section, main, aside"));
    for (const el of allEls) {
      if (el === document.body || el === document.documentElement) continue;
      if (el.contains(cpBox) && el.children.length <= 1) continue;
      const t = (el.innerText || "").toLowerCase();
      const r = el.getBoundingClientRect();
      if (
        r.width > 120 &&
        r.height > 120 &&
        (t.includes("control panel") || t.includes("remote phone") || t.includes("controller"))
      ) {
        return el;
      }
    }
    return null;
  }

  function refreshScreenMode() {
    captureTypedPlayerNames();
    const bodyText = (document.body.innerText || "").toLowerCase();
    const isPlayBoard =
      bodyText.includes("turn") ||
      bodyText.includes("tap dice") ||
      bodyText.includes("home 0/") ||
      Boolean(document.querySelector("canvas"));

    currentIsPlayBoard = isPlayBoard;

    // Ludo Play start hote hi ringtone turant band; bahar aate hi chalu
    if (isPlayBoard) {
      stopLudoRingtone();
    } else if (userInteracted) {
      startLudoRingtone();
    }

    // Play Ludo screen par purane BT buttons chhupana
    document.querySelectorAll("button, div, span, a").forEach((el) => {
      if (el.closest("#ludo-cp-panel-box") || el.closest("#ludo-bt-modal-backdrop")) return;
      const t = (el.textContent || "").trim();
      if (/^(BT:\s*Waiting|BT:|Connect Bluetooth|Bluetooth Connect)/i.test(t) && t.length < 28) {
        if (isPlayBoard) {
          el.classList.add("ludo-hidden-board-bt");
        } else {
          el.onclick = function (e) {
            e.preventDefault();
            e.stopPropagation();
            window.__openControlPanelBtModal();
          };
        }
      }
    });

    if (isPlayBoard) {
      cpBox.style.display = "none";
      syncPlayerCountToRemote(false);
      return;
    }

    const cpContainer = findControlPanelContainer();
    placeInsideControlPanel(cpContainer);
  }

  setInterval(refreshScreenMode, 500);
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", refreshScreenMode);
  } else {
    refreshScreenMode();
  }
})();
'''

for root in web_roots:
    for idx_file in glob.glob(os.path.join(root, "**", "index.html"), recursive=True):
        folder = os.path.dirname(idx_file)
        js_out = os.path.join(folder, "ludo-enhancements.js")
        with open(js_out, "w", encoding="utf-8") as f:
            f.write(enhancements_js)

        html = open(idx_file, "r", encoding="utf-8", errors="ignore").read()
        if "ludo-enhancements.js" not in html:
            if "</body>" in html:
                html = html.replace("</body>", '<script src="ludo-enhancements.js"></script>\n</body>', 1)
            else:
                html += '\n<script src="ludo-enhancements.js"></script>\n'
            with open(idx_file, "w", encoding="utf-8") as f:
                f.write(html)
        print("Injected ludo-enhancements.js into:", idx_file)
