package com.bigfatfish.mobile;

import android.app.DownloadManager;
import android.app.NotificationManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.util.Log;

/**
 * Posts the app-owned, dismissible completion notice exactly when a silent
 * DownloadManager download succeeds.  The system DownloadManager completion
 * row is deliberately not used: several OEM providers re-post a dismissed
 * VISIBLE_NOTIFY_COMPLETED row after reboot.
 */
public class DownloadCompleteReceiver extends BroadcastReceiver {
    private static final String TAG = "BigFatFishDownload";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null || intent == null
                || !DownloadManager.ACTION_DOWNLOAD_COMPLETE.equals(intent.getAction())) {
            return;
        }
        long id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L);
        if (id <= 0L) return;
        DownloadManager downloads = (DownloadManager) context.getSystemService(Context.DOWNLOAD_SERVICE);
        if (downloads == null) return;
        int status = -1;
        String title = "";
        try (Cursor cursor = downloads.query(new DownloadManager.Query().setFilterById(id))) {
            if (cursor == null || !cursor.moveToFirst()) return;
            int statusCol = cursor.getColumnIndex(DownloadManager.COLUMN_STATUS);
            int titleCol = cursor.getColumnIndex(DownloadManager.COLUMN_TITLE);
            if (statusCol >= 0) status = cursor.getInt(statusCol);
            if (titleCol >= 0) title = cursor.getString(titleCol);
        } catch (Throwable error) {
            Log.w(TAG, "cannot query completed download " + id, error);
            return;
        }
        if (status != DownloadManager.STATUS_SUCCESSFUL) return;
        // Only our own model requests carry this title prefix.  Other records
        // in DownloadManager are never turned into app notifications.
        if (title == null) title = "";
        title = title.trim();
        if (!title.startsWith("大肥鱼 · ")) return;
        try {
            Notifications.ensureChannels(context);
            NotificationManager manager =
                    (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
            if (manager != null) {
                manager.notify(Notifications.downloadNotificationId(title),
                        Notifications.buildDownloadComplete(context, id, title));
                Log.d(TAG, "posted completion notice for download " + id);
            }
        } catch (Throwable error) {
            Log.w(TAG, "cannot post completion notification for " + id, error);
        }
    }
}
