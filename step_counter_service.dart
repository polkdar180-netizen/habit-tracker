// ЧЕРНОВИК (не проверен). Зависимости pubspec.yaml: pedometer, permission_handler (версии — см. pub.dev).
import 'package:flet/flet.dart';
import 'package:pedometer/pedometer.dart';
import 'package:permission_handler/permission_handler.dart';

class StepCounterService extends FletService {
  StepCounterService({required super.control});

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_onMethod);
  }

  Future<dynamic> _onMethod(String name, dynamic args) async {
    switch (name) {
      case "request_permission":
        final status = await Permission.activityRecognition.request();
        return status.isGranted;
      case "get_steps_since_boot":
        // Шаги с момента перезагрузки: аппаратный датчик считает и при закрытом приложении.
        final event = await Pedometer.stepCountStream.first.timeout(const Duration(seconds: 8));
        return event.steps;
      default:
        throw Exception("Unknown StepCounterSensor method: $name");
    }
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_onMethod);
    super.dispose();
  }
}
