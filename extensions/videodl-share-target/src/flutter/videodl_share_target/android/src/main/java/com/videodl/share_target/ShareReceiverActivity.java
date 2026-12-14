package com.videodl.share_target;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Bundle;

/**
 * Receives ACTION_SEND text/plain from the share sheet and forwards it to the app's
 * own activity, in the app's own task.
 *
 * NEW_TASK finds the task the launcher started, as tapping the icon would, and
 * CLEAR_TOP with SINGLE_TOP delivers the text to the activity already running there
 * (onNewIntent) instead of stacking a second one on it. With no task yet, the app
 * starts with this intent, and ShareTargetPlugin reads it at attach.
 */
public class ShareReceiverActivity extends Activity {
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        String text = ShareTargetPlugin.sharedText(getIntent());
        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        ComponentName main = launch != null ? launch.getComponent() : null;
        if (text != null && main != null) {
            Intent forward = new Intent(ShareTargetPlugin.ACTION_SHARED_TEXT);
            forward.setComponent(main);
            forward.putExtra(Intent.EXTRA_TEXT, text);
            forward.addFlags(
                    Intent.FLAG_ACTIVITY_NEW_TASK
                            | Intent.FLAG_ACTIVITY_CLEAR_TOP
                            | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            startActivity(forward);
        }
        finish();
    }
}
