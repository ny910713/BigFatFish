package com.bigfatfish.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Handles the "收起" action on the foreground overlay notification. */
public class OverlayActionReceiver extends BroadcastReceiver {
    public static final String ACTION_STOP_OVERLAY =
            "com.bigfatfish.mobile.action.STOP_OVERLAY";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !ACTION_STOP_OVERLAY.equals(intent.getAction())) return;
        context.getSharedPreferences("bf_native", Context.MODE_PRIVATE)
                .edit().putBoolean("overlay_wanted", false).apply();
        if (PetOverlayService.isRunning()) {
            PetOverlayService.requestExit();
        } else {
            context.stopService(new Intent(context, PetOverlayService.class));
        }
    }
}
