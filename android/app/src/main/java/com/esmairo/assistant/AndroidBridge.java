package com.esmairo.assistant;

import android.app.Activity;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.content.Intent;
import android.content.res.AssetManager;
import android.media.AudioManager;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;
import org.vosk.Model;
import org.vosk.Recognizer;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** Native operations exposed to the shared Python core through Chaquopy. */
public final class AndroidBridge {
    private static final String MODEL_ID = "vosk-model-small-fa-0.42";
    private static final Pattern PACKAGE = Pattern.compile("[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)+");
    private static final Map<String, Model> MODELS = new HashMap<>();

    private AndroidBridge() {}

    private static void checkPackage(String packageName) {
        if (packageName == null || !PACKAGE.matcher(packageName).matches()) {
            throw new IllegalArgumentException("invalid Android package name");
        }
        // Keep this list aligned with ANDROID_APPS in android_platform.py.
        String[] allowed = {
                "org.telegram.messenger", "com.instagram.android", "com.google.android.youtube",
                "com.whatsapp", "com.google.android.gmail", "com.linkedin.android"
        };
        boolean found = false;
        for (String item : allowed) {
            found |= item.equals(packageName);
        }
        if (!found) {
            throw new SecurityException("application is not allow-listed");
        }
    }

    public static void openApp(Context context, String packageName) {
        checkPackage(packageName);
        Intent intent = context.getPackageManager().getLaunchIntentForPackage(packageName);
        if (intent == null) {
            throw new IllegalStateException("application is not installed or has no launcher");
        }
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        context.startActivity(intent);
    }

    public static void setVolume(Context context, int volume) {
        AudioManager audio = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        if (audio == null) {
            throw new IllegalStateException("audio service unavailable");
        }
        int value = Math.max(0, Math.min(15, volume));
        audio.setStreamVolume(AudioManager.STREAM_MUSIC, value, 0);
    }

    public static void lockDevice(Context context) {
        DevicePolicyManager manager =
                (DevicePolicyManager) context.getSystemService(Context.DEVICE_POLICY_SERVICE);
        if (manager == null || !manager.isAdminActive(new android.content.ComponentName(
                context, EsmairoDeviceAdmin.class))) {
            throw new SecurityException("secure lock requires an enabled ESMAIRO device-admin receiver");
        }
        manager.lockNow();
    }

    /** Unpack the pinned model from app assets into private app storage. */
    public static synchronized String modelPath(Context context) throws IOException {
        File root = new File(context.getFilesDir(), MODEL_ID);
        if (new File(root, "am/final.mdl").isFile()) {
            return root.getAbsolutePath();
        }
        File temporary = new File(context.getFilesDir(), MODEL_ID + ".tmp");
        deleteRecursively(temporary);
        if (!temporary.mkdirs()) {
            throw new IOException("could not create model directory");
        }
        try {
            copyAssets(context.getAssets(), "models/" + MODEL_ID, temporary);
            if (!new File(temporary, "am/final.mdl").isFile()) {
                throw new IOException("model asset is incomplete");
            }
            if (root.exists()) {
                deleteRecursively(root);
            }
            if (!temporary.renameTo(root)) {
                throw new IOException("could not activate model directory");
            }
            return root.getAbsolutePath();
        } finally {
            deleteRecursively(temporary);
        }
    }

    private static void copyAssets(AssetManager assets, String source, File destination)
            throws IOException {
        String[] children = assets.list(source);
        if (children == null) {
            throw new IOException("missing model asset: " + source);
        }
        if (children.length == 0) {
            try (InputStream input = assets.open(source);
                 FileOutputStream output = new FileOutputStream(destination)) {
                byte[] buffer = new byte[16384];
                int count;
                while ((count = input.read(buffer)) >= 0) {
                    output.write(buffer, 0, count);
                }
            }
            return;
        }
        if (!destination.mkdirs() && !destination.isDirectory()) {
            throw new IOException("could not create asset directory");
        }
        for (String child : children) {
            if (child.isEmpty() || child.contains("..") || child.contains("/")
                    || child.contains("\\") || child.contains(":")) {
                throw new IOException("unsafe model asset name");
            }
            copyAssets(assets, source + "/" + child, new File(destination, child));
        }
    }

    private static void deleteRecursively(File file) {
        if (!file.exists()) return;
        File[] children = file.listFiles();
        if (children != null) {
            for (File child : children) deleteRecursively(child);
        }
        // This path is only the app-private model/temp directory.
        file.delete();
    }

    private static synchronized Model model(String path) throws IOException {
        Model cached = MODELS.get(path);
        if (cached == null) {
            cached = new Model(path);
            MODELS.put(path, cached);
        }
        return cached;
    }

    private static void addResult(JSONObject segment, StringBuilder text, double[] confidence) {
        try {
            String value = segment.optString("text", "").trim();
            if (!value.isEmpty()) {
                if (text.length() > 0) text.append(' ');
                text.append(value);
            }
            JSONArray words = segment.optJSONArray("result");
            if (words != null) {
                for (int i = 0; i < words.length(); i++) {
                    JSONObject word = words.optJSONObject(i);
                    if (word != null) {
                        confidence[0] += word.optDouble("conf", 0.0);
                        confidence[1]++;
                    }
                }
            }
        } catch (RuntimeException ignored) {
            // A malformed optional confidence field must not turn into a
            // successful action; the transcript remains available to Python.
        }
    }

    /** Recognize mono PCM16 at 16 kHz using the official on-device Vosk AAR. */
    public static String recognize(String modelPath, byte[] pcm, float sampleRate) {
        if (pcm == null || sampleRate != 16000.0f) {
            return error("ASR requires mono PCM16 at 16 kHz");
        }
        try {
            Model model = model(modelPath);
            try (Recognizer recognizer = new Recognizer(model, sampleRate)) {
                recognizer.setWords(true);
                StringBuilder text = new StringBuilder();
                double[] confidence = {0.0, 0.0};
                int chunk = 8000;
                for (int offset = 0; offset < pcm.length; offset += chunk) {
                    int length = Math.min(chunk, pcm.length - offset);
                    byte[] part = new byte[length];
                    System.arraycopy(pcm, offset, part, 0, length);
                    if (recognizer.acceptWaveForm(part, length)) {
                        addResult(new JSONObject(recognizer.getResult()), text, confidence);
                    }
                }
                addResult(new JSONObject(recognizer.getFinalResult()), text, confidence);
                JSONObject result = new JSONObject();
                result.put("text", text.toString());
                if (confidence[1] == 0) {
                    result.put("confidence", JSONObject.NULL);
                } else {
                    result.put("confidence", confidence[0] / confidence[1]);
                }
                return result.toString();
            }
        } catch (Exception exc) {
            return error(exc.getClass().getSimpleName() + ": " + exc.getMessage());
        }
    }

    private static String error(String message) {
        try {
            return new JSONObject().put("error", message == null ? "unknown ASR error" : message).toString();
        } catch (Exception impossible) {
            return "{\"error\":\"ASR error\"}";
        }
    }
}
