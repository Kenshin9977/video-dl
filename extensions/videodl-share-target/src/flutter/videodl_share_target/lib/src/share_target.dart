import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// Hands the text shared to the app over to Python as a `text` event.
///
/// The Android plugin (ShareTargetPlugin) keeps what arrives before anyone listens,
/// such as the link that launched the app, and gives it back on `listen`. What
/// arrives after that, while the app is open, it sends here as a `text` call.
class ShareTargetService extends FletService {
  ShareTargetService({required super.control});

  static const _channel = MethodChannel("videodl_share_target");

  bool get _supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  void init() {
    super.init();
    if (!_supported) return;
    _channel.setMethodCallHandler(_onCall);
    _channel.invokeMethod<String>("listen").then(_deliver).catchError((e) {
      debugPrint("ShareTarget(${control.id}): listen failed: $e");
    });
  }

  Future<dynamic> _onCall(MethodCall call) async {
    if (call.method == "text") {
      _deliver(call.arguments as String?);
    }
  }

  void _deliver(String? text) {
    if (text != null && text.isNotEmpty) {
      control.triggerEvent("text", text);
    }
  }

  @override
  void dispose() {
    if (_supported) {
      _channel.setMethodCallHandler(null);
      _channel.invokeMethod("stop");
    }
    super.dispose();
  }
}
