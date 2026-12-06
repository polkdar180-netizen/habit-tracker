# Как получить APK

> Я (ИИ) не смог собрать APK сам: в моей среде нет интернета, Flutter и Android SDK. Ниже — способы сделать это у себя.
> Сборка **не проверялась**: интерфейс написан по документации Flet и ни разу не запускался на телефоне. Первая сборка может
> потребовать правок — это нормально.

## Способ 1 (проще всего): облако GitHub, ничего не устанавливая
**Подробно, с названиями кнопок — в файле `GITHUB_STEPS.md`.** Коротко:
1. Зарегистрируйтесь на github.com → **New repository** (можно публичный) → создайте пустой репозиторий.
2. Распакуйте `habit_tracker.zip` и загрузите **содержимое папки `habit_tracker`** в репозиторий
   (Add file → Upload files; папка `.github` тоже должна загрузиться — если не видна, включите показ скрытых файлов).
3. Вкладка **Actions** → **Build APK** → **Run workflow**. Подождите 15–40 минут.
4. Откройте завершённый запуск → внизу **Artifacts → tracker-apk** → скачайте zip → внутри `.apk`.
5. Если сборка упала на напоминаниях — запустите ещё раз, сняв галочку **with_notifications** (APK соберётся без
   напоминаний о лекарствах; остальное работает).

## Способ 2: на своём компьютере
Нужно: Python 3.11+, JDK 17, Android Studio (Android SDK). Flutter Flet скачает сам.
```bash
python -m venv .venv
.venv\Scripts\activate                  # Linux/macOS: source .venv/bin/activate
pip install "flet>=0.84,<0.90" flet-geolocator flet-stt flet-android-notifications
python -m unittest discover -s tests    # логика: 352 теста должны пройти
flet run src/main.py                    # СНАЧАЛА проверьте на компьютере: так найдутся ошибки интерфейса

flet build apk -v                       # шаг 1
flet-android-notifications-patch --project-root build/flutter
cd build/flutter && flutter build apk --release      # шаг 2 (нужен для напоминаний)
```
Готовый файл: `build/flutter/build/app/outputs/flutter-apk/app-release.apk` (или `build/apk/`).
Без напоминаний: удалите строку `flet-android-notifications` из `pyproject.toml` и выполните только `flet build apk -v`.

## Установка на телефон
Скопируйте `.apk` на телефон → откройте → разрешите «Установку из неизвестных источников» → «Установить».
На эмуляторе: `adb install -r app-release.apk`. Перед обновлением версии лучше удалить старую.
Для Google Play нужна своя подпись (keystore) — этот APK подписан отладочным ключом и подходит только для ручной установки.

## Что не войдёт в APK
* Шаги при выключенном экране и озвучка — нужны отдельные расширения (`native/README.md`); без них приложение работает,
  но шаги считаются только во время «Прогулки».
* ИИ-помощник: нужен ключ или ваш прокси (`server/proxy.py`); без них вкладка просит настроить.

## Если не собирается
| Симптом | Что делать |
|---|---|
| Ошибка про `ft.…` / неизвестный параметр | Версия Flet другая: попробуйте `pip install "flet==<версия>"` из диапазона 0.84–0.89 и пришлите мне текст ошибки |
| `flet-android-notifications-patch` не найден | Установите пакет `flet-android-notifications` в то же окружение; или соберите без напоминаний |
| Нет Android SDK / лицензии | Android Studio → SDK Manager; `flutter doctor --android-licenses` |
| Приложение вылетает при запуске | `adb logcat` во время запуска, пришлите последние строки с ошибкой |
