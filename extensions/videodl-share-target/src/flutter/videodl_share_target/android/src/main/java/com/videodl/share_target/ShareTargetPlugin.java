package com.videodl.share_target;

import android.content.Intent;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import io.flutter.embedding.engine.plugins.FlutterPlugin;
import io.flutter.embedding.engine.plugins.activity.ActivityAware;
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding;
import io.flutter.plugin.common.MethodCall;
import io.flutter.plugin.common.MethodChannel;
import io.flutter.plugin.common.PluginRegistry;

/**
 * Passes the text shared to the app to the ShareTarget service in Dart.
 *
 * The text that launched the app arrives long before Python has built its page, so
 * it is kept until the service asks for it ("listen"). Text shared while the app is
 * open arrives through onNewIntent and goes straight to the service ("text").
 */
public class ShareTargetPlugin
        implements FlutterPlugin, ActivityAware, MethodChannel.MethodCallHandler,
                PluginRegistry.NewIntentListener {

    /** The action ShareReceiverActivity forwards the shared text with. */
    static final String ACTION_SHARED_TEXT = "com.videodl.share_target.SHARED_TEXT";

    private MethodChannel channel;
    private ActivityPluginBinding activity;
    private String pending;
    private boolean listening;

    /** The text of a share, or null if the intent is not one. */
    @Nullable
    static String sharedText(@Nullable Intent intent) {
        if (intent == null) {
            return null;
        }
        String action = intent.getAction();
        if (!Intent.ACTION_SEND.equals(action) && !ACTION_SHARED_TEXT.equals(action)) {
            return null;
        }
        CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        return text == null || text.length() == 0 ? null : text.toString();
    }

    @Override
    public void onAttachedToEngine(@NonNull FlutterPluginBinding binding) {
        channel = new MethodChannel(binding.getBinaryMessenger(), "videodl_share_target");
        channel.setMethodCallHandler(this);
    }

    @Override
    public void onDetachedFromEngine(@NonNull FlutterPluginBinding binding) {
        channel.setMethodCallHandler(null);
        channel = null;
    }

    @Override
    public void onAttachedToActivity(@NonNull ActivityPluginBinding binding) {
        attach(binding);
        Intent intent = binding.getActivity().getIntent();
        // Reopened from Recents, after Android killed the process: the activity gets
        // the intent that first started it back, and that link was already handled.
        if (intent != null && (intent.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) == 0) {
            deliver(sharedText(intent));
        }
    }

    @Override
    public void onReattachedToActivityForConfigChanges(@NonNull ActivityPluginBinding binding) {
        // Same activity, rotated or resized: its intent was handled on the first attach.
        attach(binding);
    }

    @Override
    public void onDetachedFromActivityForConfigChanges() {
        detach();
    }

    @Override
    public void onDetachedFromActivity() {
        detach();
    }

    @Override
    public boolean onNewIntent(@NonNull Intent intent) {
        String text = sharedText(intent);
        if (text == null) {
            return false;
        }
        deliver(text);
        return true;
    }

    @Override
    public void onMethodCall(@NonNull MethodCall call, @NonNull MethodChannel.Result result) {
        switch (call.method) {
            case "listen":
                listening = true;
                String text = pending;
                pending = null;
                result.success(text);
                break;
            case "stop":
                listening = false;
                result.success(null);
                break;
            default:
                result.notImplemented();
        }
    }

    private void attach(ActivityPluginBinding binding) {
        activity = binding;
        binding.addOnNewIntentListener(this);
    }

    private void detach() {
        if (activity != null) {
            activity.removeOnNewIntentListener(this);
            activity = null;
        }
    }

    private void deliver(@Nullable String text) {
        if (text == null) {
            return;
        }
        if (listening && channel != null) {
            channel.invokeMethod("text", text);
        } else {
            pending = text;
        }
    }
}
