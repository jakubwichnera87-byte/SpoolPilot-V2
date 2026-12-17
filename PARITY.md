# Porównanie z wersją 20.0.3

Wydanie wstrzymane do potwierdzenia zgodności. Każdy obszar wymaga sprawdzenia na odpowiednim urządzeniu. Poniższa lista jest wstępna. Test przeglądarkowy na małym ekranie nie potwierdza działania aplikacji Android.

| Obszar | Działa lokalnie | Pozostałe kryteria |
|---|---|---|
| Magazyn | Dodawanie, edycja, usuwanie, pojedyncze ważenie, filtr, planowanie serii w gramach lub metrach, średnica i gęstość | Katalog, pełne profile, serie pomiarów, archiwum, scalanie, kody i etykiety, zakupy i suszenie |
| AMS | Ręczne przypisania A1–D4 oraz EXT, kontrola zajętości | Urządzenia, RFID, blokady, zmiany szpul podczas pracy, ubytki i wznowienie |
| Historia | Ręczne rozliczenie wielu szpul, korekty po ważeniu, materiał i energia, notatki, ulubione, filtry, porównanie okresów i CSV PL | Zapis automatyczny, korekty dla zadań z chmury, okresy, taryfy, serwis |
| Synchronizacja | Kontrola wersji rekordu i powtórzeń rozliczenia | Połączenie telefonu, kolejka offline, scalanie pól, konflikty i odzyskiwanie |
| Drukarki | Brak | Konfiguracja wielu drukarek, MQTT/TLS, FTPS, Cloud, status, temperatura, ETA, warstwy, kontrole zależne od uprawnień, weryfikacja sprzętowa |
| Pliki | Brak | G-code, 3MF, wybór płyty, analiza zmian, podgląd, integracja slicera |
| Dane | Osobny plik SQLite | Migracja z kopii testowych, podgląd importu, kopie i odtwarzanie, ochrona sekretów |
| Dystrybucja | Kod Python i interfejs PL | EN, motywy, instalacja i aktualizacja Windows x64 WebView2, Android 8+ samodzielny i sparowany, widżety, Pi OS arm64, dokumentacja offline i SHA-256 |
