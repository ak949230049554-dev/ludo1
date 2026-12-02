package com.ludoroyal.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothServerSocket;
import android.bluetooth.BluetoothSocket;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.getcapacitor.BridgeActivity;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.UUID;

public class MainActivity extends BridgeActivity {

    private static final UUID APP_UUID = UUID.fromString("8ce255c0-200a-11e0-ac64-0800200c9a66");
    private static final String SERVICE_NAME = "LudoRoyalSync";
    private static final int BT_PERMISSION_REQ = 1001;

    private volatile BluetoothServerSocket serverSocket;
    private volatile BluetoothSocket activeSocket;
    private volatile OutputStream outputStream;
    private volatile String connectionState = "DISCONNECTED";
    private volatile String connectedDeviceName = "";

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (getBridge() != null && getBridge().getWebView() != null) {
            getBridge().getWebView().addJavascriptInterface(new AndroidBluetoothBridge(), "AndroidBluetooth");
        }
    }

    @Override
    public void onDestroy() {
        closeSockets();
        super.onDestroy();
    }

    private BluetoothAdapter getBluetoothAdapter() {
        BluetoothManager manager = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
        return manager != null ? manager.getAdapter() : null;
    }

    private boolean hasBluetoothPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            return ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED
                    && ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED;
        }
        return ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    private void requestBluetoothPermissions() {
        List<String> perms = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
                perms.add(Manifest.permission.BLUETOOTH_CONNECT);
            }
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED) {
                perms.add(Manifest.permission.BLUETOOTH_SCAN);
            }
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_ADVERTISE) != PackageManager.PERMISSION_GRANTED) {
                perms.add(Manifest.permission.BLUETOOTH_ADVERTISE);
            }
        } else {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                perms.add(Manifest.permission.ACCESS_FINE_LOCATION);
            }
        }
        if (!perms.isEmpty()) {
            ActivityCompat.requestPermissions(this, perms.toArray(new String[0]), BT_PERMISSION_REQ);
        }
    }

    private void evalJs(final String script) {
        runOnUiThread(() -> {
            if (getBridge() != null && getBridge().getWebView() != null) {
                WebView webView = getBridge().getWebView();
                webView.evaluateJavascript(script, null);
            }
        });
    }

    private void notifyState(String state, String deviceName) {
        connectionState = state;
        connectedDeviceName = deviceName != null ? deviceName : "";
        String js = "window.onBluetoothStateChange && window.onBluetoothStateChange("
                + JSONObject.quote(state) + ", " + JSONObject.quote(connectedDeviceName) + ");";
        evalJs(js);
    }

    private void notifyMessage(String jsonString) {
        String js = "window.onBluetoothMessage && window.onBluetoothMessage("
                + JSONObject.quote(jsonString) + ");";
        evalJs(js);
    }

    private void notifyDevices(String jsonArrayString) {
        String js = "window.onBluetoothDevices && window.onBluetoothDevices("
                + JSONObject.quote(jsonArrayString) + ");";
        evalJs(js);
    }

    private synchronized void closeSockets() {
        try {
            if (outputStream != null) outputStream.close();
        } catch (Exception ignored) {}
        outputStream = null;

        try {
            if (activeSocket != null) activeSocket.close();
        } catch (Exception ignored) {}
        activeSocket = null;

        try {
            if (serverSocket != null) serverSocket.close();
        } catch (Exception ignored) {}
        serverSocket = null;
    }

    @SuppressLint("MissingPermission")
    private void startReadLoop(final BluetoothSocket socket) {
        new Thread(() -> {
            try {
                activeSocket = socket;
                outputStream = socket.getOutputStream();
                String name = socket.getRemoteDevice() != null && socket.getRemoteDevice().getName() != null
                        ? socket.getRemoteDevice().getName()
                        : "Ludo Phone";
                notifyState("CONNECTED", name);

                BufferedReader reader = new BufferedReader(
                        new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8)
                );
                String line;
                while ((line = reader.readLine()) != null) {
                    if (!line.trim().isEmpty()) {
                        notifyMessage(line);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                closeSockets();
                notifyState("DISCONNECTED", "");
            }
        }).start();
    }

    public class AndroidBluetoothBridge {

        @SuppressLint("MissingPermission")
        @JavascriptInterface
        public void startHost() {
            if (!hasBluetoothPermission()) {
                requestBluetoothPermissions();
                return;
            }
            BluetoothAdapter adapter = getBluetoothAdapter();
            if (adapter == null || !adapter.isEnabled()) {
                notifyState("DISCONNECTED", "");
                return;
            }
            closeSockets();
            new Thread(() -> {
                try {
                    serverSocket = adapter.listenUsingRfcommWithServiceRecord(SERVICE_NAME, APP_UUID);
                    notifyState("CONNECTING", "Waiting for Controller...");
                    BluetoothSocket accepted = serverSocket.accept();
                    try {
                        if (serverSocket != null) serverSocket.close();
                    } catch (Exception ignored) {}
                    serverSocket = null;
                    if (accepted != null) {
                        startReadLoop(accepted);
                    }
                } catch (Exception e) {
                    notifyState("DISCONNECTED", "");
                }
            }).start();
        }

        @SuppressLint("MissingPermission")
        @JavascriptInterface
        public String scanDevices() {
            if (!hasBluetoothPermission()) {
                requestBluetoothPermissions();
                return "[]";
            }
            BluetoothAdapter adapter = getBluetoothAdapter();
            if (adapter == null || !adapter.isEnabled()) {
                return "[]";
            }
            JSONArray array = new JSONArray();
            try {
                Set<BluetoothDevice> paired = adapter.getBondedDevices();
                if (paired != null) {
                    for (BluetoothDevice device : paired) {
                        JSONObject obj = new JSONObject();
                        obj.put("name", device.getName() != null ? device.getName() : "Android Device");
                        obj.put("address", device.getAddress());
                        array.put(obj);
                    }
                }
            } catch (Exception ignored) {}
            String json = array.toString();
            notifyDevices(json);
            return json;
        }

        @SuppressLint("MissingPermission")
        @JavascriptInterface
        public void connectDevice(final String address) {
            if (!hasBluetoothPermission()) {
                requestBluetoothPermissions();
                return;
            }
            BluetoothAdapter adapter = getBluetoothAdapter();
            if (adapter == null || !adapter.isEnabled() || address == null || address.isEmpty()) {
                notifyState("DISCONNECTED", "");
                return;
            }
            closeSockets();
            notifyState("CONNECTING", address);
            new Thread(() -> {
                try {
                    BluetoothDevice device = adapter.getRemoteDevice(address);
                    BluetoothSocket socket = device.createRfcommSocketToServiceRecord(APP_UUID);
                    adapter.cancelDiscovery();
                    socket.connect();
                    startReadLoop(socket);
                } catch (Exception e) {
                    closeSockets();
                    notifyState("DISCONNECTED", "");
                }
            }).start();
        }

        @JavascriptInterface
        public void disconnect() {
            closeSockets();
            notifyState("DISCONNECTED", "");
        }

        @JavascriptInterface
        public void sendMessage(final String jsonString) {
            if (jsonString == null || outputStream == null) return;
            new Thread(() -> {
                try {
                    OutputStream os = outputStream;
                    if (os != null) {
                        byte[] data = (jsonString + "\n").getBytes(StandardCharsets.UTF_8);
                        synchronized (os) {
                            os.write(data);
                            os.flush();
                        }
                    }
                } catch (Exception e) {
                    closeSockets();
                    notifyState("DISCONNECTED", "");
                }
            }).start();
        }

        @JavascriptInterface
        public String getConnectionState() {
            return connectionState;
        }
    }
}
