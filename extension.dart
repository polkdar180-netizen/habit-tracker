// ЧЕРНОВИК (не проверен): регистрация сервиса. Сверьтесь с кодом, который сгенерирует `flet-pkg create`.
import 'package:flet/flet.dart';
import 'step_counter_service.dart';

class Extension extends FletExtension {
  @override
  FletService? createService(Control control) {
    switch (control.type) {
      case "StepCounterSensor":
        return StepCounterService(control: control);
      default:
        return null;
    }
  }
}
