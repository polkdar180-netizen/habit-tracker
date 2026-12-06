# Трекер активности (Flet) — три языка, пол, шаги, вода, лекарства, погода, ИИ-помощник, голос, режим болезни

Тесты (Flet и сеть не нужны):   python -m unittest discover -s tests -v      # 352 теста
Установка:   pip install "flet>=0.84,<0.90" flet-geolocator flet-android-notifications flet-stt     (Python 3.11+)
Запуск:      flet run src/main.py
APK (из-за уведомлений сборка двухшаговая):
    flet build apk -v
    flet-android-notifications-patch --project-root build/flutter
    cd build/flutter && flutter build apk --release

Языки: қазақша / русский / English (выбор при первом запуске и в Профиле). Каталоги: src/habits/locales/.
  Новая строка: пишете по-русски в tr("…") и добавляете перевод в locales/kk.py и en.py — тест не пропустит неполный каталог.
  Казахские переводы сделаны без носителя языка — их нужно проверить.

ИИ-помощник: НЕ кладите ключ Anthropic в публикуемое приложение. Запустите прокси:
    ANTHROPIC_API_KEY=... APP_TOKENS=мой-токен python server/proxy.py        (за HTTPS!)
и в приложении («Профиль → Настройки помощника») укажите адрес прокси и токен.

Шаги весь день и озвучка ответов: native/README.md (нужны небольшие расширения Flutter)
Отчёт: docs/REPORT.md · Макеты (38): docs/mockups.html
