import 'package:flet/flet.dart';

import 'share_target.dart';

class Extension extends FletExtension {
  @override
  FletService? createService(Control control) {
    switch (control.type) {
      case "ShareTarget":
        return ShareTargetService(control: control);
      default:
        return null;
    }
  }
}
