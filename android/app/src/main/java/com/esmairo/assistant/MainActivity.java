package com.esmairo.assistant;

import android.Manifest;
import android.app.Activity;
import android.app.admin.DevicePolicyManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.UUID;

/** Small native front end; all security decisions remain in esmairo_core. */
public class MainActivity extends Activity {
    private static final int RECORD_REQUEST = 41;
    private static final int PICK_OWNER_WAV = 42;
    private static final int PICK_NEGATIVE_WAV = 43;
    private PyObject assistantModule;
    private TextView statusView;
    private EditText commandView;
    private EditText ownerIdView;
    private String storePath;
    private String sessionId;
    private boolean recording;
    private final ArrayList<String> ownerWavs = new ArrayList<>();
    private final ArrayList<String> negativeWavs = new ArrayList<>();

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int padding = (int) (16 * getResources().getDisplayMetrics().density);
        layout.setPadding(padding, padding, padding, padding);

        TextView title = new TextView(this);
        title.setText("ESMAIRO");
        title.setTextSize(24);
        layout.addView(title);

        statusView = new TextView(this);
        statusView.setText("در حال آماده‌سازی هسته آفلاین…");
        layout.addView(statusView);

        ownerIdView = new EditText(this);
        ownerIdView.setHint("شناسه صاحب دستگاه");
        layout.addView(ownerIdView);

        Button pickOwner = new Button(this);
        pickOwner.setText("انتخاب نمونه‌های متنوع صاحب دستگاه");
        pickOwner.setOnClickListener(view -> pickWavs(PICK_OWNER_WAV));
        layout.addView(pickOwner);

        Button pickNegative = new Button(this);
        pickNegative.setText("انتخاب نمونه صدای فرد دیگر");
        pickNegative.setOnClickListener(view -> pickWavs(PICK_NEGATIVE_WAV));
        layout.addView(pickNegative);

        Button enroll = new Button(this);
        enroll.setText("ثبت مدل صاحب دستگاه و حذف نمونه‌های موقت");
        enroll.setOnClickListener(view -> enrollOwner());
        layout.addView(enroll);

        Button record = new Button(this);
        record.setText("شروع گفتار با «اسمایرو»");
        record.setOnClickListener(view -> requestRecording());
        layout.addView(record);

        commandView = new EditText(this);
        commandView.setHint("فرمان فارسی پس از تأیید صاحب دستگاه");
        layout.addView(commandView);

        Button execute = new Button(this);
        execute.setText("اجرای فرمان در نشست تأییدشده");
        execute.setOnClickListener(view -> executeText());
        layout.addView(execute);

        Button unlock = new Button(this);
        unlock.setText("فعال‌سازی قفل امن دستگاه");
        unlock.setOnClickListener(view -> requestDeviceAdmin());
        layout.addView(unlock);

        ScrollView scroll = new ScrollView(this);
        TextView output = new TextView(this);
        output.setId(1001);
        output.setTextIsSelectable(true);
        scroll.addView(output);
        layout.addView(scroll, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1.0f));
        setContentView(layout);

        try {
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(getApplicationContext()));
            }
            Python python = Python.getInstance();
            assistantModule = python.getModule("esmairo_core.android_platform");
            storePath = new File(getFilesDir(), "esmairo").getAbsolutePath();
            String result = assistantModule.callAttr("initialize", getApplicationContext(), storePath)
                    .toString();
            show(result);
        } catch (Exception exc) {
            show(errorJson(exc));
        }
    }

    private void pickWavs(int requestCode) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("audio/*");
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(Intent.createChooser(intent, "انتخاب نمونه WAV"), requestCode);
    }

    @Override
    protected synchronized void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_OWNER_WAV && requestCode != PICK_NEGATIVE_WAV) return;
        if (resultCode != RESULT_OK || data == null) return;
        ArrayList<String> destination = requestCode == PICK_OWNER_WAV ? ownerWavs : negativeWavs;
        for (String path : destination) new File(path).delete();
        destination.clear();
        ArrayList<String> copied = new ArrayList<>();
        try {
            if (data.getClipData() != null) {
                for (int i = 0; i < data.getClipData().getItemCount(); i++) {
                    copied.add(copyToPrivateCache(data.getClipData().getItemAt(i).getUri()));
                }
            } else if (data.getData() != null) {
                copied.add(copyToPrivateCache(data.getData()));
            }
            destination.addAll(copied);
            show("نمونه‌های انتخاب‌شده: " + destination.size());
        } catch (Exception exc) {
            for (String path : copied) new File(path).delete();
            destination.clear();
            show(errorJson(exc));
        }
    }

    private String copyToPrivateCache(Uri uri) throws Exception {
        File directory = new File(getCacheDir(), "enrollment");
        if (!directory.mkdirs() && !directory.isDirectory()) {
            throw new IllegalStateException("could not create enrollment cache");
        }
        File output = new File(directory, "sample-" + UUID.randomUUID() + ".wav");
        try (InputStream input = getContentResolver().openInputStream(uri);
             FileOutputStream stream = new FileOutputStream(output)) {
            if (input == null) throw new IllegalStateException("could not read selected WAV");
            byte[] buffer = new byte[16384];
            int count;
            while ((count = input.read(buffer)) >= 0) stream.write(buffer, 0, count);
        }
        return output.getAbsolutePath();
    }

    private synchronized void enrollOwner() {
        final String ownerId = ownerIdView.getText().toString().trim();
        if (ownerId.isEmpty() || ownerWavs.isEmpty() || negativeWavs.isEmpty()) {
            show("شناسه، نمونه‌های صاحب و نمونه فرد دیگر لازم هستند");
            return;
        }
        if (assistantModule == null || storePath == null) {
            show(errorJson(new IllegalStateException("Python is not initialized")));
            return;
        }
        final String[] ownerSamples;
        final String[] negativeSamples;
        synchronized (this) {
            ownerSamples = ownerWavs.toArray(new String[0]);
            negativeSamples = negativeWavs.toArray(new String[0]);
        }
        new Thread(() -> {
            try {
                String enrolled = assistantModule.callAttr("enroll_files", storePath, ownerId,
                        ownerSamples, negativeSamples, new String[0]).toString();
                String initialized = assistantModule.callAttr("initialize",
                        getApplicationContext(), storePath).toString();
                runOnUiThread(() -> show(enrolled + "\n" + initialized));
            } catch (Exception exc) {
                runOnUiThread(() -> show(errorJson(exc)));
            } finally {
                deleteEnrollmentSamples();
            }
        }, "esmairo-enrollment").start();
    }

    private synchronized void deleteEnrollmentSamples() {
        for (String path : ownerWavs) new File(path).delete();
        for (String path : negativeWavs) new File(path).delete();
        ownerWavs.clear();
        negativeWavs.clear();
    }

    @Override
    protected void onDestroy() {
        deleteEnrollmentSamples();
        super.onDestroy();
    }

    private void requestRecording() {
        if (recording) return;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, RECORD_REQUEST);
            return;
        }
        startRecording();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(requestCode, permissions, grants);
        if (requestCode == RECORD_REQUEST && grants.length > 0
                && grants[0] == PackageManager.PERMISSION_GRANTED) {
            startRecording();
        } else if (requestCode == RECORD_REQUEST) {
            show("{" + "\"error\":\"microphone permission denied\"}");
        }
    }

    private void startRecording() {
        int rate = 16000;
        int buffer = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT);
        if (buffer <= 0) {
            show("{" + "\"error\":\"microphone is unavailable\"}");
            return;
        }
        AudioRecord recorder = new AudioRecord(MediaRecorder.AudioSource.MIC, rate,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, buffer);
        if (recorder.getState() != AudioRecord.STATE_INITIALIZED) {
            recorder.release();
            show("{" + "\"error\":\"microphone could not be initialized\"}");
            return;
        }
        recording = true;
        statusView.setText("در حال ضبط؛ عبارت فعال‌سازی و فرمان را بگویید…");
        new Thread(() -> {
            ByteArrayOutputStream pcm = new ByteArrayOutputStream();
            byte[] chunk = new byte[Math.max(buffer, 3200)];
            long end = System.currentTimeMillis() + 6000;
            try {
                recorder.startRecording();
                while (System.currentTimeMillis() < end) {
                    int count = recorder.read(chunk, 0, chunk.length);
                    if (count > 0) pcm.write(chunk, 0, count);
                }
            } catch (Exception exc) {
                runOnUiThread(() -> show(errorJson(exc)));
                return;
            } finally {
                try {
                    recorder.stop();
                } catch (IllegalStateException ignored) {
                    // startRecording() itself may have failed.
                }
                recorder.release();
                recording = false;
            }
            try {
                if (assistantModule == null) throw new IllegalStateException("Python is not initialized");
                String result = assistantModule.callAttr("process_audio", pcm.toByteArray(), rate)
                        .toString();
                runOnUiThread(() -> {
                    show(result);
                    String updated = sessionFromJson(result);
                    if (updated != null) sessionId = updated.isEmpty() ? null : updated;
                });
            } catch (Exception exc) {
                runOnUiThread(() -> show(errorJson(exc)));
            }
        }, "esmairo-audio").start();
    }

    private void executeText() {
        if (sessionId == null || sessionId.isEmpty()) {
            show("{" + "\"error\":\"an owner-verified audio session is required\"}");
            return;
        }
        final String command = commandView.getText().toString();
        final String activeSession = sessionId;
        new Thread(() -> {
            try {
                String result = assistantModule.callAttr("execute_text", command, activeSession).toString();
                runOnUiThread(() -> {
                    show(result);
                    String updated = sessionFromJson(result);
                    if (updated != null) sessionId = updated.isEmpty() ? null : updated;
                });
            } catch (Exception exc) {
                runOnUiThread(() -> show(errorJson(exc)));
            }
        }, "esmairo-command").start();
    }

    private String sessionFromJson(String json) {
        // Parse only the opaque session identifier; never log or display raw
        // account/message results from the shared core.
        try {
            JSONObject object = new JSONObject(json);
            if (!object.has("session_id")) return null;
            if (object.isNull("session_id")) return "";
            return object.getString("session_id");
        } catch (Exception exc) {
            return null;
        }
    }

    private void requestDeviceAdmin() {
        DevicePolicyManager manager =
                (DevicePolicyManager) getSystemService(Context.DEVICE_POLICY_SERVICE);
        ComponentName admin = new ComponentName(this, EsmairoDeviceAdmin.class);
        if (manager != null && !manager.isAdminActive(admin)) {
            Intent intent = new Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN);
            intent.putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN, admin);
            intent.putExtra(DevicePolicyManager.EXTRA_ADD_EXPLANATION,
                    "برای قفل کردن دستگاه پس از تأیید صاحب ESMAIRO");
            startActivity(intent);
        } else {
            Toast.makeText(this, "دستگاه‌مدیر فعال است", Toast.LENGTH_SHORT).show();
        }
    }

    private void show(String value) {
        TextView output = findViewById(1001);
        if (output != null) output.setText(value);
    }

    private static String errorJson(Exception exc) {
        return "{\"error\":\"" + exc.getClass().getSimpleName() + "\"}";
    }
}
