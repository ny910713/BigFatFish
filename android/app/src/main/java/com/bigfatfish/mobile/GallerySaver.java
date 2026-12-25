package com.bigfatfish.mobile;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;

import java.io.IOException;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.Base64;

/** Decode an already generated image data URL and publish it through MediaStore. */
public final class GallerySaver {
    private static final long MAX_ENCODED_CHARS = 48L * 1024L * 1024L;

    private GallerySaver() {
    }

    public static final class SavedImage {
        public final byte[] bytes;
        public final String mime;
        public final String extension;

        SavedImage(byte[] bytes, String mime, String extension) {
            this.bytes = bytes;
            this.mime = mime;
            this.extension = extension;
        }
    }

    public static SavedImage decodeDataUrl(String value) {
        String dataUrl = value == null ? "" : value.trim();
        if (!dataUrl.regionMatches(true, 0, "data:image/", 0, 11)) {
            throw new IllegalArgumentException("图片数据格式不正确");
        }
        int comma = dataUrl.indexOf(',');
        if (comma <= 5) throw new IllegalArgumentException("图片数据为空");
        String header = dataUrl.substring(5, comma).toLowerCase(Locale.US);
        if (!header.contains(";base64")) {
            // Generated PC images are always emitted as base64 data URLs.
            throw new IllegalArgumentException("图片未使用 Base64 数据");
        }
        String mime = header.split(";", 2)[0].trim();
        String extension;
        if ("image/png".equals(mime)) extension = "png";
        else if ("image/jpeg".equals(mime) || "image/jpg".equals(mime)) {
            mime = "image/jpeg";
            extension = "jpg";
        } else if ("image/webp".equals(mime)) extension = "webp";
        else if ("image/gif".equals(mime)) extension = "gif";
        else throw new IllegalArgumentException("暂不支持保存这种图片格式");
        String encoded = dataUrl.substring(comma + 1);
        if (encoded.isEmpty()) throw new IllegalArgumentException("图片数据为空");
        if (encoded.length() > MAX_ENCODED_CHARS) {
            throw new IllegalArgumentException("图片过大，无法保存");
        }
        final byte[] bytes;
        try {
            bytes = Base64.getDecoder().decode(encoded.replaceAll("\\s+", ""));
        } catch (Throwable error) {
            throw new IllegalArgumentException("图片数据损坏，无法解码");
        }
        if (bytes == null || bytes.length == 0) {
            throw new IllegalArgumentException("图片数据为空");
        }
        return new SavedImage(bytes, mime, extension);
    }

    /**
     * Insert into the shared Pictures collection as an app-owned media item.
     * On Android 10+ (the app minimum) this needs no broad storage permission;
     * the requested gallery permission is still enforced by MainActivity as
     * the user-facing authorization flow.
     */
    public static String save(Context context, SavedImage image) throws IOException {
        if (context == null || image == null || image.bytes.length == 0) {
            throw new IOException("图片为空");
        }
        ContentResolver resolver = context.getContentResolver();
        String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss_SSS", Locale.US).format(new Date());
        String displayName = "大肥鱼表情_" + stamp + "." + image.extension;
        ContentValues values = new ContentValues();
        values.put(MediaStore.Images.Media.DISPLAY_NAME, displayName);
        values.put(MediaStore.Images.Media.MIME_TYPE, image.mime);
        values.put(MediaStore.Images.Media.RELATIVE_PATH,
                Environment.DIRECTORY_PICTURES + "/BigFatFish");
        values.put(MediaStore.Images.Media.IS_PENDING, 1);
        Uri item = null;
        try {
            item = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
            if (item == null) throw new IOException("系统相册不可写");
            try (OutputStream output = resolver.openOutputStream(item, "w")) {
                if (output == null) throw new IOException("无法写入相册");
                output.write(image.bytes);
                output.flush();
            }
            ContentValues ready = new ContentValues();
            ready.put(MediaStore.Images.Media.IS_PENDING, 0);
            if (resolver.update(item, ready, null, null) <= 0) {
                throw new IOException("无法完成图片保存");
            }
            return displayName;
        } catch (IOException error) {
            if (item != null) {
                try { resolver.delete(item, null, null); } catch (Throwable ignored) {}
            }
            throw error;
        } catch (Throwable error) {
            if (item != null) {
                try { resolver.delete(item, null, null); } catch (Throwable ignored) {}
            }
            throw new IOException("写入系统相册失败");
        }
    }
}
