# SpoolPilot V2 dla Androida

Minimalny poziom API to 26 (Android 8). Wersję samodzielną sprawdzono na emulatorze Androida 14. Wymaga aktualnego Android System WebView. Osobny identyfikator `dev.spoolpilot.v2.preview` izoluje ją od innych wydań. Brak uprawnienia INTERNET jest celowy. Widok ładuje zasoby z APK, a prywatny interfejs uruchamia operacje na bazie SQLite w procesie aplikacji.

## Zakres prób

Dodaj szpulę, oszacuj serię i rozlicz wydruk. Zamknij aplikację, uruchom ją ponownie i sprawdź stan oraz historię. Eksport CSV korzysta z systemowego okna zapisu. Plik CSV obejmuje wybrane wydruki. Nie zawiera pełnej kopii bazy.

APK z CI ma podpis debugowania generowany na maszynie wykonującej kompilację. Kolejne kompilacje mogą mieć inny klucz. Do czasu wdrożenia trwałego podpisu używaj wyłącznie danych testowych. Odinstalowanie usuwa bazę. W tej wersji nie ma jeszcze parowania, synchronizacji, widżetów ani monitoringu LAN. Analiza plików działa na komputerze.

## Kompilacja

Użyj JDK 17, Gradle 8.9, Pythona 3.11 i Android SDK 35. Z głównego katalogu repozytorium wykonaj:

```sh
gradle -p android syncCore
gradle -p android assembleDebug
gradle -p android connectedDebugAndroidTest
```

Ostatnie polecenie wymaga emulatora lub urządzenia testowego z pustą bazą. Test sprawdza widok WebView, dodanie szpuli i rozliczenie 125 g, a następnie odtwarza aktywność i sprawdza stan 875 g oraz obecność wydruku w historii.
