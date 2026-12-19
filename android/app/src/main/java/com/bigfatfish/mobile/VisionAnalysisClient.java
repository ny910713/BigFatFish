package com.bigfatfish.mobile;

import android.content.Context;
import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Sends a multimodal analysis request without moving image base64 through the JS bridge. */
final class VisionAnalysisClient {
    private VisionAnalysisClient() {
    }

    static String analyze(Context context, String payloadJson) throws Exception {
        JSONObject payload = new JSONObject(payloadJson == null ? "{}" : payloadJson);
        String endpoint = payload.optString("endpoint", "").trim();
        String model = payload.optString("model", "").trim();
        if (endpoint.isEmpty() || model.isEmpty()) throw new IOException("在线模型配置不完整");
        int timeoutMs = Math.max(30000, Math.min(900000, payload.optInt("timeoutMs", 180000)));
        String system = payload.optString("system", "");
        String instruction = payload.optString("instruction", "").trim();
        if (instruction.isEmpty()) instruction = "请分析以下内容。";

        JSONArray messages = new JSONArray();
        if (!system.trim().isEmpty()) {
            messages.put(new JSONObject().put("role", "system").put("content", system));
        }
        JSONArray history = payload.optJSONArray("context");
        if (history != null) {
            for (int i = 0; i < history.length(); i += 1) {
                JSONObject item = history.optJSONObject(i);
                if (item == null) continue;
                String text = item.optString("text", "").trim();
                if (text.isEmpty()) continue;
                String role = item.optString("role", "user");
                messages.put(new JSONObject()
                        .put("role", ("pet".equals(role) || "assistant".equals(role)) ? "assistant" : "user")
                        .put("content", shorten(text, 4000)));
            }
        }

        StringBuilder userText = new StringBuilder(instruction);
        JSONArray files = payload.optJSONArray("files");
        if (files != null) {
            for (int i = 0; i < files.length(); i += 1) {
                JSONObject file = files.optJSONObject(i);
                if (file == null) continue;
                String name = file.optString("name", "附件");
                String error = file.optString("error", "");
                userText.append("\n\n【文件：").append(name).append("】\n");
                if (!error.trim().isEmpty()) {
                    userText.append("（读取失败：").append(error).append("）");
                } else {
                    String text = file.optString("text", "");
                    if (text.isEmpty()) userText.append("（没有提取到可读文字，可能是扫描件或旧版格式）");
                    else userText.append(text);
                    if (file.optBoolean("truncated", false)) userText.append("\n（文件内容已截断）");
                }
            }
        }
        if (userText.length() > 45000) {
            userText.setLength(45000);
            userText.append("\n（内容过长，已截断）");
        }
        JSONArray content = new JSONArray();
        content.put(new JSONObject().put("type", "text").put("text", userText.toString()));

        JSONArray images = payload.optJSONArray("images");
        if (images != null) {
            File cacheRoot = new File(context.getCacheDir(), "analysis_images").getCanonicalFile();
            for (int i = 0; i < images.length(); i += 1) {
                JSONObject image = images.optJSONObject(i);
                if (image == null) continue;
                String ref = image.optString("ref", "");
                File file = new File(ref).getCanonicalFile();
                String rootPath = cacheRoot.getPath();
                if (!file.getPath().startsWith(rootPath + File.separator)) {
                    throw new IOException("无效的图片附件");
                }
                if (!file.isFile()) throw new IOException("图片缓存已失效，请重新选择");
                String mime = image.optString("mime", "image/jpeg");
                if (!mime.startsWith("image/")) mime = "image/jpeg";
                String data = Base64.encodeToString(readFile(file), Base64.NO_WRAP);
                content.put(new JSONObject()
                        .put("type", "image_url")
                        .put("image_url", new JSONObject().put("url", "data:" + mime + ";base64," + data)));
            }
        }
        messages.put(new JSONObject().put("role", "user").put("content", content));

        JSONObject body = new JSONObject();
        body.put("model", model);
        body.put("messages", messages);
        body.put("temperature", payload.optDouble("temperature", 0.4));
        body.put("max_tokens", Math.max(64, Math.min(4096, payload.optInt("maxTokens", 1200))));
        body.put("stream", false);

        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(endpoint).openConnection();
            connection.setRequestMethod("POST");
            connection.setConnectTimeout(Math.min(timeoutMs, 30000));
            connection.setReadTimeout(timeoutMs);
            connection.setUseCaches(false);
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setRequestProperty("Accept", "application/json");
            String apiKey = payload.optString("apiKey", "").trim();
            if (!apiKey.isEmpty()) connection.setRequestProperty("Authorization", "Bearer " + apiKey);
            byte[] requestBytes = body.toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(requestBytes);
            }
            int status = connection.getResponseCode();
            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream() : connection.getErrorStream();
            String response = readStream(stream);
            if (status < 200 || status >= 300) {
                throw new IOException("HTTP " + status + ": " + shortText(apiError(response), 300));
            }
            JSONObject parsed = new JSONObject(response);
            JSONArray choices = parsed.optJSONArray("choices");
            if (choices == null || choices.length() == 0) {
                throw new IOException("模型没有返回可用内容");
            }
            JSONObject choice = choices.optJSONObject(0);
            JSONObject message = choice == null ? null : choice.optJSONObject("message");
            if (message == null) throw new IOException("模型没有返回可用内容");
            Object contentValue = message.opt("content");
            String reply = "";
            if (contentValue instanceof String) {
                reply = (String) contentValue;
            } else if (contentValue instanceof JSONArray) {
                JSONArray parts = (JSONArray) contentValue;
                StringBuilder joined = new StringBuilder();
                for (int i = 0; i < parts.length(); i += 1) {
                    Object part = parts.opt(i);
                    if (part instanceof String) joined.append(part);
                    else if (part instanceof JSONObject) {
                        JSONObject partObject = (JSONObject) part;
                        joined.append(partObject.optString("text", partObject.optString("content", "")));
                    }
                }
                reply = joined.toString();
            }
            reply = reply.trim();
            if (reply.isEmpty()) throw new IOException("模型没有返回可用内容");
            return reply;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static byte[] readFile(File file) throws IOException {
        try (InputStream input = new FileInputStream(file)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) out.write(buffer, 0, read);
            return out.toByteArray();
        }
    }

    private static String readStream(InputStream input) throws IOException {
        if (input == null) return "";
        try (InputStream stream = input) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = stream.read(buffer)) != -1) out.write(buffer, 0, read);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private static String apiError(String body) {
        if (body == null || body.trim().isEmpty()) return "请求失败";
        try {
            JSONObject parsed = new JSONObject(body);
            Object error = parsed.opt("error");
            if (error instanceof String) return (String) error;
            if (error instanceof JSONObject) {
                JSONObject object = (JSONObject) error;
                if (!object.optString("message").isEmpty()) return object.optString("message");
            }
            if (!parsed.optString("message").isEmpty()) return parsed.optString("message");
            if (!parsed.optString("detail").isEmpty()) return parsed.optString("detail");
        } catch (Throwable ignored) {
        }
        return body;
    }

    private static String shorten(String text, int limit) {
        String value = String.valueOf(text == null ? "" : text);
        return value.length() <= limit ? value : value.substring(0, limit);
    }

    private static String shortText(String text, int limit) {
        String value = String.valueOf(text == null ? "" : text).replaceAll("\\s+", " ").trim();
        return value.length() <= limit ? value : value.substring(0, limit) + "…";
    }
}
