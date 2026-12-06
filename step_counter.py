"""ЧЕРНОВИК (не проверен). Python-сторона расширения. Имена — по документации flet-pkg для шаблона Service."""
import flet as ft


@ft.control("StepCounterSensor")
class StepCounterSensor(ft.Service):
    async def request_permission(self) -> bool:
        return bool(await self._invoke_method("request_permission"))

    async def get_steps_since_boot(self) -> int:
        return int(await self._invoke_method("get_steps_since_boot"))
