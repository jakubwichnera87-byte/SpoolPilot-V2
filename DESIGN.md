# SpoolPilot V2 od zera

Projekt zaczyna się od decyzji osoby obsługującej drukarkę. Każda decyzja ma własne dane wejściowe i mierzalny wynik. Dokumentacja 20.0.3 pomaga określić przypadki zgodności i granice migracji. Kod, historia Git i układ ekranów poprzedniej aplikacji pozostają poza projektem.

## Decyzje użytkownika

1. Czy mam materiał na całą serię? Plan łączy liczbę egzemplarzy z ilością dostępną na poszczególnych szpulach, z uwzględnieniem rezerwy.
2. Co dzieje się przy maszynie? Odczyty mają źródło, czas i zakres ważności. Plan, bieżące oszacowanie i potwierdzony pomiar to osobne wartości.
3. Ile zużyłem? Jedno rozliczenie spina materiały wielu szpul z kosztem energii. Korekta zachowuje historyczne ceny i respektuje późniejsze pomiary.
4. Co zmienić w następnej serii? Zbiór wybranych wydruków wyznacza podsumowanie, porównanie i zawartość eksportu.

## Granice systemu

Lokalny magazyn zapisuje ruchy w transakcjach SQLite. Interfejs korzysta z HTTP. Analiza historii używa lokalnego kalendarza osoby oglądającej wyniki. W kolejnych etapach adaptery drukarek, synchronizacja i import będą osobnymi warstwami. Dane pochodzące z innych wersji wymagają jawnego mapowania, podglądu i weryfikacji przed zapisem w nowym formacie.

## Weryfikacja

Każdy przypadek zgodności opisujemy przez dane początkowe, działanie i oczekiwany wynik. Testy powstają w tym repozytorium. Scenariusze zależne od urządzeń wymagają potwierdzenia na sprzęcie przed wydaniem.
