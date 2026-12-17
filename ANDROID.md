# SpoolPilot V2 dla Androida

Minimalny poziom API to 26 (Android 8). Wersję samodzielną sprawdzono na emulatorze Androida 14. Wymaga aktualnego Android System WebView. Osobny identyfikator `dev.spoolpilot.v2.preview` izoluje ją od innych wydań. Uprawnienie INTERNET służy połączeniu TLS z wybranym serwerem. Widok ładuje zasoby z APK, a prywatny interfejs uruchamia operacje na bazie SQLite w procesie aplikacji.

## Zakres prób

Dodaj szpulę, oszacuj serię i rozlicz wydruk. Zamknij aplikację, uruchom ją ponownie i sprawdź stan oraz historię. Eksport CSV korzysta z systemowego okna zapisu. Plik CSV obejmuje wybrane wydruki. Nie zawiera pełnej kopii bazy.

APK z CI ma podpis debugowania generowany na maszynie wykonującej kompilację. Kolejne kompilacje mogą mieć inny klucz. Do czasu wdrożenia trwałego podpisu używaj wyłącznie danych testowych. Odinstalowanie usuwa bazę. W tej wersji nie ma jeszcze synchronizacji zmian, widżetów ani monitoringu LAN. Analiza plików działa na komputerze.

## Kompilacja

Użyj JDK 17, Gradle 8.9, Pythona 3.11 i Android SDK 35. Z głównego katalogu repozytorium wykonaj:

```sh
gradle -p android syncCore
gradle -p android assembleDebug
gradle -p android connectedDebugAndroidTest
```

Ostatnie polecenie wymaga emulatora lub urządzenia testowego z pustą bazą. Test sprawdza widok WebView, dodanie szpuli i rozliczenie 125 g, a następnie odtwarza aktywność i sprawdza stan 875 g oraz obecność wydruku w historii.

## Podgląd serwera

Na komputerze przygotuj certyfikat serwera i klucz prywatny. Przykład w powłoce Bash dla nowego, prywatnego katalogu poza repozytorium i przykładowego IP komputera:

```sh
umask 077
mkdir "$HOME/spoolpilot-tls" && openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj /CN=SpoolPilot-V2 -keyout "$HOME/spoolpilot-tls/server.key" -out "$HOME/spoolpilot-tls/server.pem"
python3 server.py --share 192.168.1.50 --cert "$HOME/spoolpilot-tls/server.pem" --key "$HOME/spoolpilot-tls/server.key"
```

Użyj prywatnego IPv4 komputera lub Pi. Nie udostępniaj portu 8443 w internecie. Przeglądarkę administracyjną otwórz lokalnie. W sekcji „Parowanie telefonu” wybierz „Utwórz link”. Przekaż go prywatnie na telefon. W aplikacji rozwiń „Magazyn serwera”, wklej link i wybierz „Połącz”. Link zawiera odcisk certyfikatu i jednorazowy sekret, wygasa po pięciu minutach. Każdy nowy link unieważnia poprzedni niewykorzystany link.

„Odśwież” pobiera aktualny stan aktywnych szpul. Zmiany lokalne telefonu pozostają w oddzielnej bazie. „Zapomnij” usuwa zapisany dostęp na telefonie. „Cofnij wszystkie dostępy” w panelu komputera lub restart serwera unieważnia sesje po stronie serwera. Dane już wyświetlone na telefonie pozostają widoczne do odświeżenia lub zamknięcia panelu.
