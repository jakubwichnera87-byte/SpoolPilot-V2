# Porównanie z wersją 20.0.3

Wydanie wstrzymane do potwierdzenia zgodności. Każdy obszar wymaga sprawdzenia na odpowiednim urządzeniu. Poniższa lista jest wstępna. Test przeglądarkowy na małym ekranie nie potwierdza działania aplikacji Android.

| Obszar | Działa lokalnie | Pozostałe kryteria |
|---|---|---|
| Magazyn | Dodawanie, edycja, usuwanie, wyliczenie tary pełnej szpuli, ważenie pojedyncze i seryjne z prognozą, filtr, planowanie serii w gramach lub metrach, lokalny katalog z własnych szpul, EAN, notatki, masa etykietowa, średnica, gęstość, Flow Ratio i PA K, archiwum, etykiety QR, zakupy i suszenie | Wbudowany katalog producentów, potwierdzenie pól profilu z eksportu, scalanie, skanowanie na żywo |
| AMS | Ręczne przypisania A1–D4 oraz EXT, kontrola zajętości, blokady przypisań, propozycje RFID z potwierdzeniem, temperatura, poziom wilgotności oraz prognoza zapasu w jednym module, dziennik zmian podajników LAN ze wznowieniem po restarcie dla trwałych identyfikatorów | Urządzenia, automatyka RFID, katalog nazw kolorów, wydruki bez trwałego identyfikatora i niepełne sekwencje raportów |
| Historia | Zapis zakończonego zadania Cloud z JSON z ochroną ważenia i korektą, zatwierdzanie zadań LAN z ochroną przed powtórzeniem, ręczne rozliczenie wielu szpul, wiązanie nieprzypisanych wpisów z uwzględnieniem wcześniejszych odliczeń, korekty po ważeniu, seryjna naprawa zawyżonego zużycia po sprawdzeniu kopii, materiał i energia (stała, G12 i G12w), notatki, ulubione, symulacja powtórek z doborem zamienników, filtry, porównanie okresów, CSV PL i serwis z ręcznym licznikiem | Zapis automatyczny, synchronizacja z kontem Bambu, okresy, import ustawień taryf, odczyt godzin z urządzenia i potwierdzenie progów serwisowych |
| Synchronizacja | Kontrola wersji, ochrona przed ponownym rozliczeniem i kolejka lokalizacji i ważeń z synchronizacją TLS, odrębne uprawnienia telefonu i obsługa konfliktów lokalizacji | Kolejka pozostałych operacji, scalanie pól, konflikty i odzyskiwanie |
| Drukarki | Eksperymentalny odczyt MQTT/TLS, status, temperatura, ETA, warstwy i AMS na symulatorze, cztery widżety Androida przez sparowany serwer | Konfiguracja wielu drukarek, FTPS, Cloud, kontrole zależne od uprawnień, weryfikacja sprzętowa |
| Pliki | Odczyt metadanych G-code i 3MF, wybór płyty, podgląd ścieżek XY warstwy i przejazdów, zmiany narzędzi, rozliczenie warstw i wymian szpul, szacunek strat AMS, przekazanie masy do planera | Obsługa pominiętych obiektów, weryfikacja rozszerzeń G-code, edycja, integracja slicera, transfer do drukarki |
| Dane | SQLite, częściowa migracja 20.0.3 z podglądem w ustawieniach i weryfikacją kosztów i powiązań szpul, kopia JSON V2 i odtwarzanie z podglądem i kontrolą kopii obecnej bazy przed zastąpieniem | Pełna migracja i weryfikacja rzeczywistych kopii, ochrona sekretów |
| Dystrybucja | Kod Python i interfejs PL, motyw systemowy, jasny i ciemny, kompilacja pakietów testowych Windows i Pi w CI | EN, weryfikacja pozostałych motywów, instalacja i aktualizacja Windows 10/11 x64 WebView2, Android 8+ samodzielny i sparowany, widżety na urządzeniu, Pi OS arm64, dokumentacja offline i SHA-256 |

## Testy przenośności

[Przebieg dla 0f8240c](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/50044369455) zakończył się powodzeniem na Windows Server 2022 x64, Ubuntu 24.04 x64 i Ubuntu 24.04 ARM64. Obejmuje testy Pythona, JavaScript oraz interfejsu w Chromium z tymczasową bazą. Wymagają osobnego sprawdzenia instalacja i aktualizacja na Windows 10/11, WebView2, Raspberry Pi OS na urządzeniu, Android i połączenia z drukarką.

[Android 14 na emulatorze x86_64](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/50049047190) przeszedł test tworzenia szpuli, rozliczenia wydruku i ponownego utworzenia aktywności. Aplikacja używa własnej bazy i interfejsu WebView. Pozostają testy na fizycznych telefonach ARM, w tym Android 8, podpis aktualizacji, parowanie i synchronizacja, widżety i obsługa drukarki.
