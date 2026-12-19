package com.bigfatfish.mobile;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Matrix;
import android.media.ExifInterface;
import android.net.Uri;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** Reads, compresses and preserves picked photos for local preview and vision requests. */
final class AnalysisImageReader {
    private static final int MAX_ANALYSIS_SIDE = 1600;
    private static final int MAX_THUMB_SIDE = 220;

    static final class Prepared {
        String name = "";
        String mime = "image/jpeg";
        String ref = "";
        String thumbDataUri = "";
        String previewDataUri = "";
        int width;
        int height;
        long bytes;
    }

    private AnalysisImageReader() {
    }

    static Prepared prepare(Context context, Uri uri, String name, File directory, String token,
                            boolean includePreview) throws IOException {
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开图片");
            BitmapFactory.decodeStream(input, null, bounds);
        }
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) {
            throw new IOException("无法识别图片格式");
        }
        int orientation = readOrientation(context, uri);
        int sample = 1;
        while (bounds.outWidth / sample > MAX_ANALYSIS_SIDE * 2
                || bounds.outHeight / sample > MAX_ANALYSIS_SIDE * 2) {
            sample *= 2;
        }
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = sample;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        Bitmap decoded;
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开图片");
            decoded = BitmapFactory.decodeStream(input, null, options);
        }
        if (decoded == null) throw new IOException("图片解码失败");
        Bitmap upright = applyOrientation(decoded, orientation);
        if (upright != decoded) decoded.recycle();
        int width = upright.getWidth();
        int height = upright.getHeight();
        float scale = Math.min(1f, (float) MAX_ANALYSIS_SIDE / Math.max(width, height));
        Bitmap scaled = upright;
        if (scale < 1f) {
            scaled = Bitmap.createScaledBitmap(upright,
                    Math.max(1, Math.round(width * scale)),
                    Math.max(1, Math.round(height * scale)), true);
            upright.recycle();
        }
        Bitmap flattened = flattenOnWhite(scaled);
        if (flattened != scaled) scaled.recycle();

        if (!directory.exists() && !directory.mkdirs()) {
            throw new IOException("无法创建图片缓存目录");
        }
        File output = new File(directory, "img_" + token + ".jpg");
        try (FileOutputStream stream = new FileOutputStream(output)) {
            if (!flattened.compress(Bitmap.CompressFormat.JPEG, 85, stream)) {
                throw new IOException("图片压缩失败");
            }
        }
        Prepared prepared = new Prepared();
        prepared.name = name == null ? "" : name;
        prepared.ref = output.getAbsolutePath();
        prepared.width = flattened.getWidth();
        prepared.height = flattened.getHeight();
        prepared.bytes = output.length();
        prepared.thumbDataUri = makeThumb(flattened);
        if (includePreview) {
            // The confirmation screen shows this image large, so use the
            // analysis-sized copy instead of the 220px chat thumbnail.
            prepared.previewDataUri = makePreview(flattened);
        }
        flattened.recycle();
        return prepared;
    }

    private static String makeThumb(Bitmap source) {
        return makeJpegDataUri(source, MAX_THUMB_SIDE, 72);
    }

    private static String makePreview(Bitmap source) {
        return makeJpegDataUri(source, MAX_ANALYSIS_SIDE, 85);
    }

    private static String makeJpegDataUri(Bitmap source, int maxSide, int quality) {
        int width = source.getWidth();
        int height = source.getHeight();
        float scale = Math.min(1f, (float) maxSide / Math.max(width, height));
        Bitmap thumb = scale < 1f
                ? Bitmap.createScaledBitmap(source,
                Math.max(1, Math.round(width * scale)),
                Math.max(1, Math.round(height * scale)), true)
                : source;
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        thumb.compress(Bitmap.CompressFormat.JPEG, quality, bytes);
        if (thumb != source) thumb.recycle();
        return "data:image/jpeg;base64," + Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP);
    }

    private static Bitmap flattenOnWhite(Bitmap source) {
        Bitmap out = Bitmap.createBitmap(source.getWidth(), source.getHeight(),
                Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(out);
        canvas.drawColor(Color.WHITE);
        canvas.drawBitmap(source, 0f, 0f, null);
        return out;
    }

    private static int readOrientation(Context context, Uri uri) {
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) return ExifInterface.ORIENTATION_NORMAL;
            ExifInterface exif = new ExifInterface(input);
            return exif.getAttributeInt(ExifInterface.TAG_ORIENTATION,
                    ExifInterface.ORIENTATION_NORMAL);
        } catch (Throwable ignored) {
            return ExifInterface.ORIENTATION_NORMAL;
        }
    }

    private static Bitmap applyOrientation(Bitmap source, int orientation) {
        Matrix matrix = new Matrix();
        switch (orientation) {
            case ExifInterface.ORIENTATION_FLIP_HORIZONTAL:
                matrix.setScale(-1f, 1f);
                break;
            case ExifInterface.ORIENTATION_ROTATE_180:
                matrix.setRotate(180f);
                break;
            case ExifInterface.ORIENTATION_FLIP_VERTICAL:
                matrix.setRotate(180f);
                matrix.postScale(-1f, 1f);
                break;
            case ExifInterface.ORIENTATION_TRANSPOSE:
                matrix.setRotate(90f);
                matrix.postScale(-1f, 1f);
                break;
            case ExifInterface.ORIENTATION_ROTATE_90:
                matrix.setRotate(90f);
                break;
            case ExifInterface.ORIENTATION_TRANSVERSE:
                matrix.setRotate(270f);
                matrix.postScale(-1f, 1f);
                break;
            case ExifInterface.ORIENTATION_ROTATE_270:
                matrix.setRotate(270f);
                break;
            default:
                return source;
        }
        try {
            Bitmap rotated = Bitmap.createBitmap(source, 0, 0,
                    source.getWidth(), source.getHeight(), matrix, true);
            return rotated == null ? source : rotated;
        } catch (Throwable ignored) {
            return source;
        }
    }
}
