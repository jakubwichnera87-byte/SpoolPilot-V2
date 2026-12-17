# SpoolPilot V2

Niezależna implementacja w budowie. Założenia opisuje [projekt V2](DESIGN.md). Punktem odniesienia przy weryfikacji zgodności jest [dokumentacja 20.0.3](https://github.com/jakubwichnera87-byte/SpoolPilot/blob/v20.0.3/docs/DOCUMENTATION_EN.md). [Stan zgodności](PARITY.md).

## Uruchomienie lokalne

Python 3.12 z SQLite. W katalogu projektu uruchom `python3 server.py` i otwórz http://127.0.0.1:8090. Na Windows użyj `py -3.12 server.py`. Serwer nasłuchuje tylko na interfejsie lokalnym. Zakończ przez Ctrl+C.

Domyślna baza to `~/.spoolpilot-v2.sqlite`. Zmienna SPOOL_DB pozwala wybrać inną ścieżkę. Użyj nowego pliku i danych testowych. Schemat jest rozwojowy. Zachowaj osobną instalację i kopię zapasową 20.0.3.

Szpulę dodasz przez formularz w magazynie. Możesz podać pozostałą masę netto bezpośrednio lub wpisać masę brutto i tarę. Rezerwa dotyczy całej szpuli. Przypisanie podajnika służy ewidencji lokalnej. Po wydruku wpisz faktyczne zużycie łącznie z odpadem. Zapis odejmuje materiał także dla nieudanego wydruku.

## Testy

- `python3 -m unittest -v` uruchamia testy bez zewnętrznych zależności.
- Zainstaluj Playwright przez `python3 -m pip install playwright==1.58.0` i `python3 -m playwright install chromium`. Wykonaj `python3 smoke.py`. Test wybiera systemowy Chromium, jeśli jest dostępny. Zmienna SPOOL_BROWSER ustawiona na `bundled` wymusza wersję Playwright. Test używa osobnej bazy tymczasowej.

## Rozliczenie kilku szpul

Wybierz główną szpulę i rozwiń „Inne szpule w tym wydruku”. Wprowadź gramy dla każdej użytej szpuli. Zapis obejmuje wszystkie szpule jednocześnie, a energię liczy raz. Korekta w historii korzysta z cen z dnia zapisu.

Ręczna zmiana pozostałej masy ustanawia nowy punkt odniesienia. Gdy waga wskazuje dokładnie tyle, ile pokazuje magazyn, wpisz masę brutto lub zaznacz potwierdzenie ważenia. Korekta wcześniejszego rozliczenia zmieni wtedy tylko historię tej szpuli. Kolejność ustala zapis lokalny, dlatego zapisuj wydruk przed ważeniem. Pierwsze wpisy rozwojowe V2 bez identyfikatorów szpul pozostają tylko do odczytu.

## Analiza serii

Przy rozliczaniu możesz wpisać nazwę drukarki, dodać notatkę i oznaczyć wydruk gwiazdką. W historii zmienisz te pola przez „Opis wydruku”. Nazwa drukarki jest na razie wpisywana ręcznie.

Wybierz zakres dat, aby porównać wyniki z poprzednim okresem o tej samej liczbie dni. Daty uwzględniają cały dzień w lokalnej strefie urządzenia. Oba okresy korzystają z tych samych filtrów. CSV obejmuje wyłącznie bieżący wybór. Brakujące koszty wyłączają wyliczenie różnicy.

Testy logiki analizy i eksportu uruchom przez `node analysis.test.mjs` (sprawdzono na Node.js 24).

## Plan serii

W magazynie wybierz jednostkę i podaj zużycie jednej kopii razem z odpadem, liczbę sztuk i rezerwę w gramach na każdej szpuli. Zaznacz „Do serii” przy zgodnych szpulach. Wyszukiwanie nie usuwa wyboru. Przed drukowaniem sprawdź listę identyfikatorów, kolory oraz profile.

Dla metrów wpisz średnicę i gęstość z karty materiału. Plan zaokrągla zużycie jednej sztuki w górę do pełnego grama. Każda kopia mieści się na jednej szpuli. Plan zaczyna od szpuli o największej liczbie możliwych kopii, by ograniczyć liczbę zmian. Koszt obejmuje materiał dla zaplanowanych sztuk. Rozliczenie rzeczywistego zużycia jest oddzielne.

Testy planera uruchom przez `node planner.test.mjs`.
