import os, glob, re

# 1. AndroidManifest.xml me Bluetooth & Location permissions add karna
manifest_path = "android/app/src/main/AndroidManifest.xml"
if os.path.exists(manifest_path):
    m = open(manifest_path, "r", encoding="utf-8").read()
    perms = [
        '<uses-permission android:name="android.permission.BLUETOOTH" />',
        '<uses-permission android:name="android.permission.BLUETOOTH_ADMIN" />',
        '<uses-permission android:name="android.permission.BLUETOOTH_SCAN" android:usesPermissionFlags="neverForLocation" />',
        '<uses-permission android:name="android.permission.BLUETOOTH_CONNECT" />',
        '<uses-permission android:name="android.permission.BLUETOOTH_ADVERTISE" />',
        '<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />',
        '<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />',
    ]
    for p in perms:
        if p.split('"')[1] not in m:
            m = m.replace("<application", p + "\n    <application", 1)
    open(manifest_path, "w", encoding="utf-8").write(m)
    print("Manifest permissions updated.")

# 2. MainActivity dhoondhna aur package name nikalna
main_act_files = glob.glob("android/app/src/main/java/**/MainActivity.*", recursive=True)
if main_act_files:
    main_act_path = main_act_files[0]
    pkg_dir = os.path.dirname(main_act_path)
    act_code = open(main_act_path, "r", encoding="utf-8").read()
    pkg_match = re.search(r"package\s+([a-zA-Z0-9_.]+)", act_code)
    pkg_name = pkg_match.group(1) if pkg_match else "com.ludo.app"

    # 3. Native Java Bluetooth Bridge (Pairing-free Insecure RFCOMM + Only Phones)
    bt_java = f"""package {pkg_name};

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothServerSocket;
import android.bluetooth.BluetoothSocket;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import androidx.core.app.ActivityCompat;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

public class LudoBtBridge {{
    private static final UUID APP_UUID = UUID.fromString("8ce255c0-200a-11e0-ac64-0800200c9a66");
    private static final String APP_NAME = "LudoRemoteDirect";
    private final Activity activity;
    private final WebView webView;
    private final BluetoothAdapter adapter;
    private BluetoothSocket activeSocket;
    private OutputStream outStream;
    private BluetoothServerSocket serverSocket;
    private String connectedName = "";
    private final Map<String, JSONObject> foundDevices = new HashMap<>();

    public LudoBtBridge(Activity activity, WebView webView) {{
        this.activity = activity;
        this.webView = webView;
        this.adapter = BluetoothAdapter.getDefaultAdapter();
        requestPerms();
        registerReceiver();
        startServer();
    }}

    private void requestPerms() {{
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {{
            String[] p = {{
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.BLUETOOTH_ADVERTISE,
                Manifest.permission.ACCESS_FINE_LOCATION
            }};
            ActivityCompat.requestPermissions(activity, p, 101);
        }} else {{
            String[] p = {{ Manifest.permission.ACCESS_FINE_LOCATION }};
            ActivityCompat.requestPermissions(activity, p, 101);
        }}
    }}

    private boolean isPhoneDevice(BluetoothDevice d) {{
        try {{
            BluetoothClass bc = d.getBluetoothClass();
            if (bc == null) return true;
            int major = bc.getMajorDeviceClass();
            if (major == BluetoothClass.Device.Major.AUDIO_VIDEO ||
                major == BluetoothClass.Device.Major.PERIPHERAL ||
                major == BluetoothClass.Device.Major.WEARABLE) {{
                return false;
            }}
            return major == BluetoothClass.Device.Major.PHONE || major == BluetoothClass.Device.Major.UNCATEGORIZED;
        }} catch (Exception e) {{
            return true;
        }}
    }}

    @SuppressLint("MissingPermission")
    private void registerReceiver() {{
        IntentFilter filter = new IntentFilter(BluetoothDevice.ACTION_FOUND);
        activity.registerReceiver(new BroadcastReceiver() {{
            @Override
            public void onReceive(Context ctx, Intent intent) {{
                if (BluetoothDevice.ACTION_FOUND.equals(intent.getAction())) {{
                    BluetoothDevice d = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                    if (d != null && d.getAddress() != null && isPhoneDevice(d)) {{
                        try {{
                            String name = d.getName();
                            if (name == null || name.trim().isEmpty()) return;
                            JSONObject o = new JSONObject();
                            o.put("name", name);
                            o.put("address", d.getAddress());
                            o.put("paired", d.getBondState() == BluetoothDevice.BOND_BONDED);
                            foundDevices.put(d.getAddress(), o);
                            emitDevices();
                        }} catch (Exception ignored) {{}}
                    }}
                }}
            }}
        }}, filter);
    }}

    private void emitJS(String js) {{
        activity.runOnUiThread(() -> webView.evaluateJavascript(js, null));
    }}

    private void emitDevices() {{
        JSONArray arr = new JSONArray(foundDevices.values());
        emitJS("window.__ludoBtOnDevices && window.__ludoBtOnDevices(" + arr.toString() + ");");
    }}

    private void emitStatus(boolean connected, String name) {{
        this.connectedName = connected ? name : "";
        String safe = name == null ? "" : name.replace("'", "");
        emitJS("window.__ludoBtOnStatus && window.__ludoBtOnStatus(" + connected + ", '" + safe + "');");
    }}

    @SuppressLint("MissingPermission")
    public void startServer() {{
        if (adapter == null) return;
        new Thread(() -> {{
            while (true) {{
                try {{
                    if (!adapter.isEnabled()) {{ Thread.sleep(2000); continue; }}
                    serverSocket = adapter.listenUsingInsecureRfcommWithServiceRecord(APP_NAME, APP_UUID);
                    BluetoothSocket s = serverSocket.accept();
                    if (s != null) {{
                        try {{ serverSocket.close(); }} catch (Exception ignored) {{}}
                        String nm = s.getRemoteDevice().getName();
                        handleSocket(s, nm != null ? nm : s.getRemoteDevice().getAddress());
                    }}
                }} catch (Exception e) {{
                    try {{ Thread.sleep(2000); }} catch (Exception ignored) {{}}
                }}
            }}
        }}).start();
    }}

    private void handleSocket(BluetoothSocket s, String name) {{
        closeActive();
        activeSocket = s;
        try {{
            outStream = s.getOutputStream();
            emitStatus(true, name);
            BufferedReader reader = new BufferedReader(new InputStreamReader(s.getInputStream(), "UTF-8"));
            String line;
            while ((line = reader.readLine()) != null) {{
                String escaped = JSONObject.quote(line);
                emitJS("window.__ludoBtOnMessage && window.__ludoBtOnMessage(" + escaped + ");");
            }}
        }} catch (Exception ignored) {{
        }} finally {{
            closeActive();
            emitStatus(false, "");
        }}
    }}

    private void closeActive() {{
        try {{ if (outStream != null) outStream.close(); }} catch (Exception ignored) {{}}
        try {{ if (activeSocket != null) activeSocket.close(); }} catch (Exception ignored) {{}}
        outStream = null;
        activeSocket = null;
    }}

    @JavascriptInterface
    @SuppressLint("MissingPermission")
    public void scan() {{
        if (adapter == null) return;
        foundDevices.clear();
        try {{
            Set<BluetoothDevice> bonded = adapter.getBondedDevices();
            if (bonded != null) {{
                for (BluetoothDevice d : bonded) {{
                    if (isPhoneDevice(d) && d.getName() != null) {{
                        JSONObject o = new JSONObject();
                        o.put("name", d.getName());
                        o.put("address", d.getAddress());
                        o.put("paired", true);
                        foundDevices.put(d.getAddress(), o);
                    }}
                }}
            }}
            emitDevices();
            if (adapter.isDiscovering()) adapter.cancelDiscovery();
            adapter.startDiscovery();
        }} catch (Exception ignored) {{}}
    }}

    @JavascriptInterface
    @SuppressLint("MissingPermission")
    public void connect(String address) {{
        if (adapter == null) return;
        new Thread(() -> {{
            try {{
                if (adapter.isDiscovering()) adapter.cancelDiscovery();
                BluetoothDevice d = adapter.getRemoteDevice(address);
                BluetoothSocket s = d.createInsecureRfcommSocketToServiceRecord(APP_UUID);
                s.connect();
                String nm = d.getName();
                handleSocket(s, nm != null ? nm : address);
            }} catch (Exception e) {{
                emitStatus(false, "");
            }}
        }}).start();
    }}

    @JavascriptInterface
    public void disconnect() {{
        closeActive();
        emitStatus(false, "");
    }}

    @JavascriptInterface
    public void send(String msg) {{
        new Thread(() -> {{
            try {{
                if (outStream != null) {{
                    outStream.write((msg + "\\n").getBytes("UTF-8"));
                    outStream.flush();
                }}
            }} catch (Exception ignored) {{}}
        }}).start();
    }}

    @JavascriptInterface
    public String getStatus() {{
        return connectedName;
    }}
}}
"""
    open(os.path.join(pkg_dir, "LudoBtBridge.java"), "w", encoding="utf-8").write(bt_java)

    # MainActivity me LudoBtBridge register karna
    if "LudoBtBridge" not in act_code:
        if main_act_path.endswith(".java"):
            hook = """
    @Override
    public void onStart() {
        super.onStart();
        try {
            if (this.bridge != null && this.bridge.getWebView() != null) {
                this.bridge.getWebView().addJavascriptInterface(new LudoBtBridge(this, this.bridge.getWebView()), "LudoBT");
            }
        } catch (Exception ignored) {}
    }
"""
            idx = act_code.rfind("}")
            if idx != -1:
                act_code = act_code[:idx] + hook + "\n}"
                open(main_act_path, "w", encoding="utf-8").write(act_code)
        elif main_act_path.endswith(".kt"):
            hook = """
    override fun onStart() {
        super.onStart()
        try {
            val wv = this.bridge?.webView
            if (wv != null) {
                wv.addJavascriptInterface(LudoBtBridge(this, wv), "LudoBT")
            }
        } catch (_: Exception) {}
    }
"""
            idx = act_code.rfind("}")
            if idx != -1:
                act_code = act_code[:idx] + hook + "\n}"
                open(main_act_path, "w", encoding="utf-8").write(act_code)
    print("LudoBtBridge injected into:", pkg_dir)

# 4. WebView JS (Notch/Top spacing 42px + Connect ONLY inside Security + Stealth Home + Password 7667984558 + Tune Low / Dice 3.5x)
enhancements_js = r'''(function () {
  if (window.__LUDO_FINAL_READY__) return;
  window.__LUDO_FINAL_READY__ = true;

  // 1. Top bar ko upar se thoda neeche (42px) lana + Modals CSS
  const st = document.createElement("style");
  st.textContent = `
    body, #root, .app-container {
      padding-top: 42px !important;
      box-sizing: border-box !important;
    }
    #ludo-sec-modal, #ludo-bt-modal {
      position: fixed; inset: 0; background: rgba(0,0,0,0.82);
      display: none; align-items: center; justify-content: center; z-index: 999999;
      font-family: sans-serif;
    }
    #ludo-sec-card, #ludo-bt-card {
      width: 90%; max-width: 360px; background: #0f172a; color: #fff;
      border: 1px solid #38bdf8; border-radius: 16px; padding: 18px;
      box-shadow: 0 10px 30px rgba(0,0,0,0.6);
    }
    .lbt-row {
      display: flex; align-items: center; justify-content: space-between;
      background: #1e293b; padding: 10px 12px; border-radius: 10px; margin-bottom: 8px;
    }
    .lbt-btn {
      background: #22c55e; color: #052e16; border: none; border-radius: 20px;
      padding: 6px 14px; font-weight: 700; cursor: pointer;
    }
  `;
  document.head.appendChild(st);

  // 2. Security Password Modal (Password: 7667984558)
  const secModal = document.createElement("div");
  secModal.id = "ludo-sec-modal";
  secModal.innerHTML = `
    <div id="ludo-sec-card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <b style="color:#38bdf8;font-size:17px;">🔒 Security</b>
        <button id="lsec-close" style="background:#334155;color:#fff;border:none;border-radius:8px;padding:4px 10px;font-weight:bold;">X</button>
      </div>
      <div style="font-size:13px;color:#94a3b8;margin-bottom:10px;">Aage badhne ke liye password daalein:</div>
      <input id="lsec-input" type="password" inputmode="numeric" placeholder="Enter Password"
        style="width:100%;box-sizing:border-box;padding:10px 12px;border-radius:10px;border:1px solid #475569;background:#1e293b;color:#fff;font-size:16px;margin-bottom:8px;outline:none;" />
      <div id="lsec-err" style="color:#f87171;font-size:12px;min-height:16px;margin-bottom:10px;"></div>
      <button id="lsec-ok" style="width:100%;background:#22c55e;color:#052e16;border:none;border-radius:10px;padding:10px;font-weight:700;font-size:15px;">Unlock</button>
    </div>
  `;
  document.body.appendChild(secModal);

  // 3. Bluetooth Modal UI (Sirf Security ke andar khulega)
  const btModal = document.createElement("div");
  btModal.id = "ludo-bt-modal";
  btModal.innerHTML = `
    <div id="ludo-bt-card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <b style="color:#38bdf8;font-size:17px;">Bluetooth Direct Connect</b>
        <button id="lbt-close" style="background:#334155;color:#fff;border:none;border-radius:8px;padding:4px 10px;font-weight:bold;">X</button>
      </div>
      <div id="lbt-status-txt" style="font-size:13px;color:#94a3b8;margin-bottom:10px;">
        Sirf Mobile Phones dikh rahe hain (Pair karne ki zaroorat nahi):
      </div>
      <div id="lbt-list" style="max-height:240px;overflow-y:auto;margin-bottom:12px;"></div>
      <div style="display:flex;gap:8px;">
        <button id="lbt-scan" style="flex:1;background:#0284c7;color:#fff;border:none;border-radius:10px;padding:10px;font-weight:700;">Scan Phones</button>
        <button id="lbt-disc" style="background:#ef4444;color:#fff;border:none;border-radius:10px;padding:10px 14px;font-weight:700;">Disconnect</button>
      </div>
    </div>
  `;
  document.body.appendChild(btModal);

  const SEC_PASS = "7667984558";
  let securityUnlocked = false;
  let pendingSecTarget = null;
  let lockModeAutoSelected = false;
  let connectedPhone = "";

  const secInput = secModal.querySelector("#lsec-input");
  const secErr = secModal.querySelector("#lsec-err");
  const listEl = btModal.querySelector("#lbt-list");
  const statusEl = btModal.querySelector("#lbt-status-txt");

  secModal.querySelector("#lsec-close").onclick = () => {
    secModal.style.display = "none";
    pendingSecTarget = null;
  };

  function checkSecurityPass() {
    if (secInput.value.trim() === SEC_PASS) {
      securityUnlocked = true;
      secErr.textContent = "";
      secModal.style.display = "none";
      if (pendingSecTarget) {
        const tgt = pendingSecTarget;
        pendingSecTarget = null;
        tgt.click();
      }
    } else {
      secErr.textContent = "Galat password! Dobara try karein.";
    }
  }

  secModal.querySelector("#lsec-ok").onclick = checkSecurityPass;
  secInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") checkSecurityPass();
  });

  btModal.querySelector("#lbt-close").onclick = () => (btModal.style.display = "none");
  btModal.querySelector("#lbt-scan").onclick = () => {
    statusEl.textContent = "Nearby mobile phones khoj raha hai...";
    if (window.LudoBT) window.LudoBT.scan();
  };
  btModal.querySelector("#lbt-disc").onclick = () => {
    if (window.LudoBT) window.LudoBT.disconnect();
  };

  window.__ludoBtOnDevices = function (devices) {
    if (!devices || !devices.length) {
      listEl.innerHTML = '<div style="color:#94a3b8;font-size:13px;padding:8px;">Koi mobile nahi mila. Doosre phone me Bluetooth ON karein aur Scan dabayein.</div>';
      return;
    }
    listEl.innerHTML = devices.map((d) => `
      <div class="lbt-row">
        <div>
          <div style="font-weight:700;font-size:14px;">📱 ${d.name}</div>
          <div style="font-size:11px;color:#94a3b8;">${d.paired ? "Paired" : "Direct"} • ${d.address}</div>
        </div>
        <button class="lbt-btn" data-addr="${d.address}">${connectedPhone === d.name ? "Connected" : "Connect"}</button>
      </div>
    `).join("");
    listEl.querySelectorAll(".lbt-btn").forEach((btn) => {
      btn.onclick = () => {
        statusEl.textContent = "Connect ho raha hai...";
        if (window.LudoBT) window.LudoBT.connect(btn.getAttribute("data-addr"));
      };
    });
  };

  window.__ludoBtOnStatus = function (isConn, name) {
    connectedPhone = isConn ? name : "";
    statusEl.textContent = isConn ? ("🟢 Connected: " + name) : "Disconnected. Connect karne ke liye phone chunein.";
    updateUI();
    if (isConn) {
      setTimeout(() => { btModal.style.display = "none"; }, 700);
    }
  };

  // 4. UI Cleanup: Bahar BT:Connect hide, Security ke andar Connect Ludo Phone active + Stealth Text
  function updateUI() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null, false);
    let node;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue) continue;
      let val = node.nodeValue;
      let changed = false;

      if (/remote\s*controller\s*panel|admin\s*panel|control\s*room|control\s*panel/i.test(val)) {
        val = val.replace(/remote\s*controller\s*panel|admin\s*panel|control\s*room|control\s*panel/gi, "Security");
        changed = true;
      }
      if (/Phone\s*2\s*[·•-]?\s*Live\s*Turn-Synced\s*Bluetooth\s*Remote/i.test(val)) {
        val = val.replace(/Phone\s*2\s*[·•-]?\s*Live\s*Turn-Synced\s*Bluetooth\s*Remote/gi, "App Lock & Privacy");
        changed = true;
      }
      if (/Bluetooth\s*Remote/i.test(val)) {
        val = val.replace(/Bluetooth\s*Remote/gi, "App Lock & Privacy");
        changed = true;
      }
      if (/,\s*plus\s*an\s*optional\s*second-phone\s*remote\s*panel\.?/i.test(val)) {
        val = val.replace(/,\s*plus\s*an\s*optional\s*second-phone\s*remote\s*panel\.?/gi, ".");
        changed = true;
      }
      if (/Phone\s*1\s*[·•-]\s*/i.test(val)) {
        val = val.replace(/Phone\s*1\s*[·•-]\s*/gi, "");
        changed = true;
      }
      if (/^Mode\s*B$/i.test(val.trim())) {
        val = "Locked";
        changed = true;
      }

      if (changed) node.nodeValue = val;
    }

    document.querySelectorAll("button, a, div[role='button'], span").forEach((b) => {
      const t = (b.textContent || "").trim();

      // Bahar (Home / Play Ludo) wala red "BT: Connect" hamesha hide rahega
      if (t === "BT: Connect" || t.startsWith("BT:")) {
        if (b.tagName === "BUTTON" || b.getAttribute("role") === "button" || b.children.length === 0) {
          b.style.display = "none";
        }
      }

      // Security ke andar wala "Connect Ludo Phone" button active aur upar se thoda neeche
      if ((t.includes("Connect Ludo Phone") || t.startsWith("🟢 Connected:")) && b.tagName === "BUTTON") {
        b.style.display = "";
        b.textContent = connectedPhone ? ("🟢 Connected: " + connectedPhone) : "Connect Ludo Phone";
        if (!b.__lbtBound) {
          b.__lbtBound = true;
          b.addEventListener("click", (e) => {
            e.preventDefault();
            e.stopPropagation();
            btModal.style.display = "flex";
            if (window.LudoBT) window.LudoBT.scan();
          }, true);
        }
      }

      // Security button/card par password lock lagana
      if (
        (t === "Security" || (t.includes("Security") && t.includes("App Lock & Privacy"))) &&
        !b.closest("#ludo-sec-modal")
      ) {
        const targetEl = b.closest("button") || b;
        if (!targetEl.__secBound) {
          targetEl.__secBound = true;
          targetEl.addEventListener("click", (e) => {
            if (!securityUnlocked) {
              e.preventDefault();
              e.stopPropagation();
              pendingSecTarget = targetEl;
              secInput.value = "";
              secErr.textContent = "";
              secModal.style.display = "flex";
              setTimeout(() => secInput.focus(), 100);
            }
          }, true);
        }
      }

      // Security ke andar "Lock for Next Tap" ko default select karna
      if (!lockModeAutoSelected && t.includes("Lock for Next Tap") && b.tagName === "BUTTON") {
        lockModeAutoSelected = true;
        setTimeout(() => b.click(), 150);
      }
    });
  }
  setInterval(updateUI, 400);

  // 5. Live Dice & Board Sync (localStorage + BroadcastChannel over Bluetooth)
  let suppressBridge = false;
  const origSetItem = Storage.prototype.setItem;
  Storage.prototype.setItem = function (k, v) {
    origSetItem.call(this, k, v);
    if (!suppressBridge && this === window.localStorage && window.LudoBT) {
      try {
        window.LudoBT.send(JSON.stringify({ t: "ls", k: String(k), v: String(v) }));
      } catch (e) {}
    }
  };

  const channels = {};
  if (window.BroadcastChannel) {
    const OrigBC = window.BroadcastChannel;
    window.BroadcastChannel = function (name) {
      const bc = new OrigBC(name);
      channels[name] = bc;
      const origPost = bc.postMessage.bind(bc);
      bc.postMessage = function (data) {
        origPost(data);
        if (!suppressBridge && window.LudoBT) {
          try {
            window.LudoBT.send(JSON.stringify({ t: "bc", n: name, d: data }));
          } catch (e) {}
        }
      };
      return bc;
    };
  }

  window.__ludoBtOnMessage = function (raw) {
    try {
      const msg = JSON.parse(raw);
      suppressBridge = true;
      if (msg.t === "ls") {
        origSetItem.call(window.localStorage, msg.k, msg.v);
        window.dispatchEvent(new StorageEvent("storage", { key: msg.k, newValue: msg.v, storageArea: window.localStorage }));
      } else if (msg.t === "bc") {
        const bc = channels[msg.n] || (window.BroadcastChannel ? new window.BroadcastChannel(msg.n) : null);
        if (bc && bc.onmessage) bc.onmessage({ data: msg.d });
        if (bc) bc.dispatchEvent(new MessageEvent("message", { data: msg.d }));
      }
    } catch (e) {
    } finally {
      suppressBridge = false;
    }
  };

  // 6. Smart Audio Balance: Tune kam (0.35), Dice wali awaz wahi tez (3.5x)
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) {
      let sharedCtx = null;
      const origPlay = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function () {
        try {
          const isLongTune = this.loop || (this.duration && this.duration > 2.5);
          if (isLongTune) {
            this.volume = 0.35;
          } else {
            this.volume = 1.0;
            if (!this.__diceBoosted) {
              this.__diceBoosted = true;
              if (!sharedCtx) sharedCtx = new AC();
              if (sharedCtx.state === "suspended") sharedCtx.resume();
              const src = sharedCtx.createMediaElementSource(this);
              const gain = sharedCtx.createGain();
              gain.gain.value = 3.5;
              const comp = sharedCtx.createDynamicsCompressor();
              src.connect(gain);
              gain.connect(comp);
              comp.connect(sharedCtx.destination);
            } else if (sharedCtx && sharedCtx.state === "suspended") {
              sharedCtx.resume();
            }
          }
        } catch (e) {}
        return origPlay.apply(this, arguments);
      };

      const origCreateGain = AC.prototype.createGain;
      AC.prototype.createGain = function () {
        const g = origCreateGain.apply(this, arguments);
        const origSetVal = g.gain.setValueAtTime.bind(g.gain);
        g.gain.setValueAtTime = function (v, t) {
          const boosted = v <= 0.6 ? Math.min(v * 3.5, 2.5) : Math.min(v * 1.4, 2.5);
          return origSetVal(boosted, t);
        };
        return g;
      };
    }
  } catch (e) {}
})();
'''

web_roots = ["www", "dist", "build", "public", "android/app/src/main/assets/public"]
for root in web_roots:
    if not os.path.isdir(root):
        continue
    for idx_file in glob.glob(os.path.join(root, "**", "index.html"), recursive=True):
        folder = os.path.dirname(idx_file)
        with open(os.path.join(folder, "ludo-enhancements.js"), "w", encoding="utf-8") as f:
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

print("Final setup (Connect ONLY inside Security + Stealth Home + Audio) complete!")
