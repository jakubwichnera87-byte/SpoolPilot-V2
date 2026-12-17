# Porównanie z wersją 20.0.3

Wydanie wstrzymane do potwierdzenia zgodności. Każdy obszar wymaga sprawdzenia na odpowiednim urządzeniu. Poniższa lista jest wstępna. [Scenariusze sprzętowe i wyniki oczekiwane](DEVICE_TESTS.md). Test przeglądarkowy na małym ekranie nie potwierdza działania aplikacji Android.

| Obszar | Działa lokalnie | Pozostałe kryteria |
|---|---|---|
| Magazyn | Dodawanie, edycja, usuwanie, wyliczenie tary pełnej szpuli, ważenie pojedyncze i seryjne z prognozą, ostrzeżenia o niedoborze i ryzyku na podstawie odchylenia masy, scalanie aktywnych duplikatów po ważeniu, filtr, planowanie serii w gramach lub metrach, lokalny katalog z własnych szpul i osiem kolorów Bambu Lab, EAN, notatki, masa etykietowa, średnica, gęstość, Flow Ratio i PA K, archiwum, etykiety QR i odczyt obrazu na żywo w Chromium z symulowanym aparatem, zakupy mieszane z częściowym odbiorem, progi zapasu, ewidencja pełnych i skróconych cykli suszenia oraz przypomnienia o kontroli | Rozszerzenie katalogu producentów, potwierdzenie pól profilu z eksportu, skanowanie na urządzeniu |
| AMS | Ręczne przypisania A1–D4 oraz EXT, kontrola zajętości, blokady przypisań, propozycje RFID z potwierdzeniem, nazwy kolorów z palety i przybliżone opisy RGB, temperatura, poziom wilgotności oraz prognoza zapasu w jednym module, dziennik zmian podajników LAN ze wznowieniem po restarcie dla trwałych identyfikatorów | Urządzenia, automatyka RFID, pełna paleta nazw kolorów, wydruki bez trwałego identyfikatora i niepełne sekwencje raportów |
| Historia | Zapis zakończonego zadania Cloud z pliku lub pobranej listy z ochroną ważenia i korektą, zatwierdzanie zadań LAN z ochroną przed powtórzeniem, ręczne rozliczenie wielu szpul, wiązanie nieprzypisanych wpisów z uwzględnieniem wcześniejszych odliczeń, korekty po ważeniu, seryjna naprawa zawyżonego zużycia po sprawdzeniu kopii, materiał i energia (stała, G12 i G12w), notatki, ulubione, symulacja powtórek z doborem zamienników, filtry, porównanie okresów kalendarzowych z uwzględnieniem zmian czasu, CSV PL i serwis z ręcznym licznikiem | Zapis automatyczny, synchronizacja z rzeczywistym kontem Bambu, import ustawień taryf wielostrefowych, odczyt godzin z urządzenia i potwierdzenie progów serwisowych |
| Synchronizacja | Porównanie zmian profilu, ceny, lokalizacji i notatki w dwóch oknach z ponownym przeglądem szkicu, kontrola wersji, ochrona przed ponownym rozliczeniem i niezależna kolejka lokalizacji, notatek i ważeń tej samej szpuli z synchronizacją TLS, odrębne uprawnienia telefonu i obsługa konfliktów lokalizacji i notatek, raport przerwanej synchronizacji z potwierdzeniami operacji | Kolejka pozostałych operacji, konflikty innych pól i odzyskiwanie |
| Drukarki | Logowanie regionalne Cloud, weryfikacja i lista drukarek na symulatorze API, eksperymentalny odczyt MQTT/TLS, status, temperatura, ETA, warstwy i AMS na symulatorze, sesja LAN z lokalnym magazynem Androida i opcjonalną usługą z powiadomieniem, cztery widżety przez LAN lub sparowany serwer | Długotrwała praca w tle na urządzeniu, konfiguracja wielu drukarek, testy FTPS i Cloud ze sprzętem, kontrole zależne od uprawnień, weryfikacja sprzętowa |
| Pliki | Lista i pobieranie przez FTPS na symulatorze TLS, odczyt metadanych G-code i 3MF, wybór płyty, podgląd ścieżek XY warstwy i przejazdów, zmiany narzędzi, rozliczenie warstw i wymian szpul, lokalna korekta pominiętych obiektów od wskazanej warstwy, szacunek strat AMS, przekazanie masy do planera | Odczyt pominięć z urządzenia, weryfikacja rozszerzeń G-code, edycja, integracja slicera, transfer do drukarki |
| Dane | SQLite, ochrona przed ponownym rozliczeniem identyfikatorów Cloud z importu przez LAN, częściowa migracja 20.0.3 z ceną filamentu, stawką za kWh i mocą drukarki, z podglądem w ustawieniach i weryfikacją kosztów i powiązań szpul, kopia JSON V2 i odtwarzanie z podglądem i kontrolą kopii obecnej bazy przed zastąpieniem | Pełna migracja i weryfikacja rzeczywistych kopii, ochrona sekretów |
| Dystrybucja | Kod Python i interfejs PL, motyw systemowy, jasny i ciemny, okno WebView2 na Windows Server 2022 i kompilacja testowego instalatora, APK i pakietu ARM64 w CI, weryfikacja pobranych pakietów SHA-256 | EN, weryfikacja pozostałych motywów, instalacja i aktualizacja Windows 10/11 x64 WebView2, Android 8+ samodzielny i sparowany, widżety na urządzeniu, Pi OS arm64, pełna dokumentacja offline oraz podpisy wydawcy |

## Kontrola migracji

Na danych przykładowych z 20.0.3 sprawdzono import do pustej bazy, eksport kopii V2 i odtworzenie w drugiej bazie. Porównanie skrótów danych obu baz V2 zakończyło się zgodnością. Wyniki dotyczą pól obsługiwanych przez importer.

| Zestaw | Aktywne (g) | Archiwum (g) | Wydruki (g) | Braki kosztu materiału / energii |
|---|---:|---:|---:|---:|
| [Historia](https://github.com/jakubwichnera87-byte/SpoolPilot/blob/v20.0.3/tests/fixtures/history_range.json) | 0 | 0 | 97,03 | 1 / 3 |
| [Podgląd kopii](https://github.com/jakubwichnera87-byte/SpoolPilot/blob/v20.0.3/tests/fixtures/backup_preview.json) | 876,55 | 6 | 12,5 | 1 / 1 |
| [Uzupełnianie zapasów](https://github.com/jakubwichnera87-byte/SpoolPilot/blob/v20.0.3/tests/fixtures/restock.json) | 309 | 750 | 0 | 0 / 0 |

Test syntetyczny `python check_migration_scale.py` generuje 1000 szpul, 10 000 wydruków i 20 000 powiązań zużycia w tymczasowym katalogu. Po migracji i odtworzeniu kopii V2 sprawdza każdą parę wydruk–szpula, masy, koszty, skrót danych oraz integralność SQLite. Test wymaga osobnego uzupełnienia o prywatny eksport użytkownika.

## Testy przenośności

[Test instalatora i WebView2](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/50093883225) uruchomił okno na Windows Server 2022 x64. W zainstalowanym pakiecie potwierdzono odczyt masy po ponownym uruchomieniu i przejście do historii. Windows 10 i 11, aktualizacja między wersjami, interaktywne logowanie LAN i rzeczywista drukarka wymagają osobnego sprawdzenia.

[Przebieg dla 0f8240c](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/50044369455) zakończył się powodzeniem na Windows Server 2022 x64, Ubuntu 24.04 x64 i Ubuntu 24.04 ARM64. Obejmuje testy Pythona, JavaScript oraz interfejsu w Chromium z tymczasową bazą. Wymagają osobnego sprawdzenia instalacja i aktualizacja na Windows 10/11, WebView2, Raspberry Pi OS na urządzeniu, Android i połączenia z drukarką.

[Android 14 na emulatorze x86_64](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/50049047190) przeszedł test tworzenia szpuli, rozliczenia wydruku i ponownego utworzenia aktywności. Aplikacja używa własnej bazy i interfejsu WebView. Pozostają testy na fizycznych telefonach ARM, w tym Android 8, podpis aktualizacji, parowanie i synchronizacja, widżety i obsługa drukarki.
