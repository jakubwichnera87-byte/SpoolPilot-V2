# SpoolPilot V2

Niezależna implementacja w budowie. Założenia opisuje [projekt V2](DESIGN.md). Punktem odniesienia przy weryfikacji zgodności jest [dokumentacja 20.0.3](https://github.com/jakubwichnera87-byte/SpoolPilot/blob/v20.0.3/docs/DOCUMENTATION_EN.md). [Stan zgodności](PARITY.md).

## Uruchomienie lokalne

Python 3.12 z SQLite. W katalogu projektu uruchom `python3 server.py` i otwórz http://127.0.0.1:8090. Na Windows użyj `py -3.12 server.py`. Serwer nasłuchuje tylko na interfejsie lokalnym. Zakończ przez Ctrl+C.

Domyślna baza to `~/.spoolpilot-v2.sqlite`. Zmienna SPOOL_DB pozwala wybrać inną ścieżkę. Użyj nowego pliku i danych testowych. Schemat jest rozwojowy. Zachowaj osobną instalację i kopię zapasową 20.0.3.

Szpulę dodasz przez formularz w magazynie. Możesz podać pozostałą masę netto bezpośrednio lub wpisać masę brutto i tarę. Rezerwa dotyczy całej szpuli. Przypisanie podajnika służy ewidencji lokalnej. Po wydruku wpisz faktyczne zużycie łącznie z odpadem. Zapis odejmuje materiał także dla nieudanego wydruku.

## Szukanie szpul

Kliknij lokalizację na karcie, aby ograniczyć wyniki do jednej półki. „Bez lokalizacji” pokazuje szpule bez przypisanego miejsca. Filtr wpływa na licznik, masę, wartość, listę ważeń i zestaw etykiet. Możesz dodatkowo wpisać materiał, markę, wariant, kod EAN lub kolor. Wyszukiwarka rozpoznaje kody RGB, nazwy z lokalnej palety i przybliżone rodziny kolorów, np. „zielony” lub „ciemny niebieski”. Przybliżenie służy wyłącznie do wyszukiwania. Pełny numer SP wpisany ręcznie lub odczytany z etykiety usuwa filtr półki i szuka w bieżącym widoku magazynu lub archiwum.

## Jednoczesna edycja szpuli

Przy edycji nazwy, lokalizacji, notatki, EAN, koloru, materiału, wariantu, ceny, średnicy, gęstości, masy z etykiety, Flow Ratio lub PA K aplikacja wysyła zmienione pola z ich poprzednimi wartościami. Zmiana półki w drugim oknie pozostaje zachowana przy zapisie notatki. Gdy ktoś edytuje to samo pole, formularz pokaże obie wartości. „Wczytaj wersję serwera i odrzuć szkic” zastępuje cały formularz. „Zachowaj moje zmiany” nakłada szkic na ostatnio pobraną wersję szpuli. Przejrzyj formularz i wybierz „Zapisz”. Kolejna rozbieżność zatrzyma zapis ponownie.

Edycje obejmujące zmianę masy netto, tary, ważenie, przypisanie AMS, jego blokadę lub usunięcie powiązania RFID nadal wymagają zgodnej wersji całej szpuli. Sparowany telefon używa oddzielnej kolejki lokalizacji, notatek i ważeń. Każde z tych uprawnień nadaje się osobno przy tworzeniu linku. Zgoda na notatki udostępnia telefonowi treść notatek wszystkich aktywnych szpul.

## Testy

`python3 check_continuity.py` odtwarza serię wydruków z przerwaniem połączenia, pauzą, powtórzonymi raportami oraz odtworzeniem kopii po każdym rozliczeniu. Dłuższy test uruchom z opcjami `--cycles 30 --interval 14.85`. Każdy cykl ma 64 warstwy, a odstęp jest w sekundach. Symulator korzysta z tymczasowej bazy i dwóch szpul testowych.

- `python3 -m unittest -v` uruchamia testy bez zewnętrznych zależności.
- Zainstaluj Playwright przez `python3 -m pip install playwright==1.58.0` i `python3 -m playwright install chromium`. Wykonaj `python3 smoke.py`. Test wybiera systemowy Chromium, jeśli jest dostępny. Zmienna SPOOL_BROWSER ustawiona na `bundled` wymusza wersję Playwright. Test używa osobnej bazy tymczasowej.

## Rozliczenie kilku szpul

Wybierz główną szpulę i rozwiń „Inne szpule w tym wydruku”. Wprowadź gramy dla każdej użytej szpuli. Zapis obejmuje wszystkie szpule jednocześnie, a energię liczy raz. Korekta w historii korzysta z cen z dnia zapisu.

Dla pełnej szpuli wpisz masę brutto i netto z etykiety, rozwiń „Wyznacz tarę pełnej szpuli” i potwierdź, że filament nie był jeszcze używany. Aplikacja zaokrągla oszacowanie tary do 0,1 g. Przy 921,23 g brutto i 750 g na etykiecie wynikiem jest 171,2 g tary oraz 750,03 g netto. Dokładność zależy od rzeczywistej ilości filamentu. Przy wymianie rdzenia wpisz znaną tarę nowego rdzenia i aktualną masę brutto. Przy dodawaniu szpuli z masą brutto pomiar staje się punktem odniesienia.

Ręczna zmiana pozostałej masy ustanawia nowy punkt odniesienia. Gdy waga wskazuje dokładnie tyle, ile pokazuje magazyn, wpisz masę brutto lub zaznacz potwierdzenie ważenia. Korekta wcześniejszego rozliczenia zmieni wtedy tylko historię tej szpuli. Kolejność ustala zapis lokalny, dlatego zapisuj wydruk przed ważeniem. Pierwsze wpisy rozwojowe V2 bez identyfikatorów szpul pozostają tylko do odczytu.

## Analiza serii

Przy rozliczaniu możesz wpisać nazwę drukarki, dodać notatkę i oznaczyć wydruk gwiazdką. W historii zmienisz te pola przez „Opis wydruku”. Nazwa drukarki jest na razie wpisywana ręcznie.

Wpisz obie daty lub wybierz dzisiaj, ostatnie siedem dni, bieżący miesiąc, poprzedni miesiąc albo bieżący rok. Bieżące okresy kończą się dzisiaj. Rozwiń „Porównaj z poprzednim okresem”, aby zobaczyć liczbę wydruków i niepowodzeń, zużycie filamentu, czas, energię i koszty w dwóch kolejnych okresach o tej samej liczbie dni kalendarzowych. Daty uwzględniają cały dzień w lokalnej strefie urządzenia. Oba okresy korzystają z tych samych filtrów. CSV obejmuje wyłącznie bieżący wybór. Brakujące koszty wyłączają wyliczenie różnicy. CSV używa średnika i przecinka dziesiętnego. Kolumna „Rodzaj daty” wskazuje pochodzenie daty. Wpisy bez daty są widoczne po usunięciu obu granic zakresu.

Testy logiki analizy i eksportu uruchom przez `node analysis.test.mjs` (sprawdzono na Node.js 24).

## Plan serii

W zakładce „Planer” wybierz jednostkę i podaj zużycie jednej kopii razem z odpadem, liczbę sztuk i rezerwę w gramach na każdej szpuli. Zaznacz „Do serii” przy zgodnych szpulach. Wyszukiwanie nie usuwa wyboru. Przed drukowaniem sprawdź listę identyfikatorów, kolory oraz profile.

Dla metrów wpisz średnicę i gęstość z karty materiału. Plan zaokrągla zużycie jednej sztuki w górę do pełnego grama. Każda kopia mieści się na jednej szpuli. Plan zaczyna od szpuli o największej liczbie możliwych kopii, by ograniczyć liczbę zmian. Koszt obejmuje materiał dla zaplanowanych sztuk. Rozliczenie rzeczywistego zużycia jest oddzielne.

Testy planera uruchom przez `node planner.test.mjs`.

## Próbny import z 20.0.3

Numery szpul, drukarek i zadań serwisowych w powiązaniach muszą być liczbami całkowitymi JSON. Wartości logiczne, tekstowe i ułamkowe w tych powiązaniach oraz powtórzony numer drukarki na liście zatrzymują import. Brakująca nazwa powiązanej drukarki zwiększa licznik braków. Historia korzysta z nazwy z listy drukarek lub bieżącej konfiguracji o zgodnym numerze. Połączenia i dane dostępowe skonfiguruj osobno.

W podglądzie wpisz numer z pola `id` szpuli w eksporcie, także ujemny. Odczytasz odpowiadający mu numer SP w planowanej bazie V2. Dotyczy to również eksportu z samym archiwum. CLI zwraca mapę `spool_ids` i liczbę zmienionych numerów `renumbered`. Zestawienie dotyczy konkretnego importu do pustej bazy. Przed rozliczeniem wydruku sprawdź oznaczenia fizycznych szpul i wydrukuj nowe etykiety, jeżeli stare wskazują inny wpis.

W ustawieniach wybierz „Import z wersji 20.0.3” i wskaż własny eksport JSON do 16 MiB. Podgląd tworzy tymczasową bazę w pamięci, pokazuje liczniki i nie zmienia lokalnego magazynu. Przed potwierdzeniem sprawdź braki i zachowaj oryginał. Zapis obsługiwanych danych jest możliwy tylko w pustej bazie. Jeśli magazyn był już używany, możesz wyświetlić raport. Nie kasuj istniejących danych, aby odblokować import. Na komputerze możesz utworzyć osobną bazę poniższym poleceniem.

Pracuj na prywatnej kopii eksportu JSON poza katalogiem projektu. Nie publikuj pliku, bo może zawierać dane logowania. Najpierw uruchom podgląd w pamięci, następnie wskaż **nowy** plik docelowy. Poniższe polecenia działają w powłoce Bash.

```sh
python3 migrate.py ~/eksport.json
python3 migrate.py ~/eksport.json --new-db ~/proba-v2.sqlite
SPOOL_DB=~/proba-v2.sqlite python3 server.py
```

Porównaj liczbę aktywnych i archiwalnych szpul, przypisania oraz stan kilku szpul po ważeniu. W historii sprawdź liczbę wydruków i ich koszty. Zachowaj oryginalną bazę i eksport do pełnej weryfikacji. Istniejący plik docelowy pozostaje chroniony przed nadpisaniem.

Importer mapuje podstawowe dane szpul, pozostałą masę do 0,01 g, tarę, kolory, lokalizacje, ceny, archiwum, podajniki A1–D4 i EXT oraz podsumowania wydruków. Nadaje nowe identyfikatory. Historia nie odejmuje filamentu ponownie. Dla poprawnych rozliczeń wieloszpulowych dostępna jest korekta opisana poniżej. Daty bez strefy traktowane są jako UTC. Anulowane wydruki trafiają do grupy nieudanych.

- `missing_price` oznacza liczbę szpul bez ceny. Uzupełnij cenę przed rozliczeniem, bo domyślnie wynosi 0. Brakująca tara również wynosi 0.
- `unknown_color` wskazuje liczbę zastępczych szarych oznaczeń. `missing_links` liczy nierozpoznane powiązania.
- `creation_dates` liczy wpisy, dla których można było odczytać tylko datę utworzenia. W historii widać wtedy oznaczenie „Utworzono”. Taki wpis pozwala tylko na korekty historyczne. `undated` liczy wpisy bez żadnej prawidłowej daty. `missing_cost` oznacza niepełne koszty historyczne.
- `repeated_cloud_ids` liczy kolejne wystąpienia tego samego identyfikatora Cloud w eksporcie. Import zachowuje wszystkie wpisy i ich koszty, więc sprawdź je przy porównaniu sum. Identyfikator Cloud zapisany jako skrót blokuje ponowne rozliczenie przez Cloud oraz nowy raport LAN z takim samym numerem zadania. Porównanie z historią 20.0.3 działa niezależnie od numeru seryjnego drukarki. Dla przebiegów LAN już oczekujących w starszej bazie V2 rozpoznanie wymaga kolejnego raportu z drukarki. Sprawdź je ręcznie przed rozliczeniem.
- `invalid_weigh_dates` liczy podane, ale nieczytelne daty ważenia. Przy takim wpisie przypisanie wydruku z importu do szpuli jest możliwe tylko w historii. Dla spóźnionych raportów Cloud o zakończeniu sprzed importu V2 chroni masę tej szpuli. Format 13 zachowuje czas importu jako granicę ochrony. Nie jest to pomiar. Starsze kopie V2 nie zawierają tej informacji.
- `unsupported_sections` liczy pominięte sekcje główne, bez pól wewnętrznych. Importer obsługuje progi zapasu, odstępy kontroli po suszeniu i trzy wartości domyślne kosztów. Licznik `skipped_settings` obejmuje pozostałe oraz nieprawidłowe ustawienia. Logowanie i konfiguracja urządzeń pozostają poza zakresem.

Przy braku podziału na podajniki importer przypisuje pełną masę do pojedynczego `spool_id` i zlicza taki wpis w `single_spool`. Pole `history_spool_id` przy pustym `spool_id` oznacza przypisanie wyłącznie historyczne. Przy mieszanym przypisaniu jednej szpuli w tym samym wydruku ochrona obejmuje całą tę szpulę. Wynik `success` jest traktowany jako udany, a `unfinished` i `cancelled` jako nieudane.

Podgląd oraz pole `verified` raportu wiersza poleceń pokazują masę szpul aktywnych i archiwalnych, sumę zużycia wydruków oraz osobne sumy znanych kosztów materiału i energii. Braki są liczone oddzielnie od wartości zerowych. Importer porównuje z eksportem każdą masę netto, cenę szpuli i przypisanie do archiwum, a dla wydruków sprawdza masę, wynik i oba koszty. Gdy cena szpuli jest nieznana, kontrola uwzględnia wartość zastępczą 0. Zgodność tych pól nie oznacza przeniesienia wszystkich sekcji. Sprawdź również pominięcia i ostrzeżenia.

Przy odtwarzaniu lub zastępowaniu bazy V2 aplikacja porównuje skrót danych zapisanych w transakcji ze skrótem danych sprawdzonych w podglądzie. W razie różnicy wycofuje zapis. Importer z wiersza poleceń weryfikuje zawartość nowej bazy po skopiowaniu.

Raport importu rozdziela wydruki na trzy grupy.

- `editable_jobs` pozwala skorygować zużycie poszczególnych szpul. Suma mas w `slot_breakdown` musi odpowiadać masie wydruku. Koszt materiału obliczony z cen za kg musi zgadzać się z `cost_pln` do grosza. Importer najpierw sprawdza cenę pozycji, a następnie cenę szpuli. Powtarzające się wpisy tej samej szpuli sumuje.
- `readonly_jobs` pokazuje podział, gdy brakuje ceny lub wynik obliczeń nie zgadza się z zapisanym kosztem. Korekta zużycia jest wtedy zablokowana.
- `summary_only` zachowuje podsumowanie, gdy brakuje podziału, mas lub powiązań, suma jest niespójna albo wydruk obejmuje ponad 100 szpul.

`history_only_lines` zlicza pozycje, dla których korekta pozostawia masę w magazynie bez zmian. Dotyczy to ważenia po wydruku lub w chwili zakończenia, błędnej daty ważenia i braku rozpoznanej daty zakończenia. Jeśli w eksporcie brakuje `last_weighed_at`, importer zakłada brak ważenia. Przed korektą sprawdź stan fizyczny. Zapisanie nowego pomiaru w V2 chroni tę szpulę przy korektach wcześniejszych wydruków.

Jeżeli wydruk z importu ma masę, ale brakuje mu rozliczenia na szpule, w Historii wybierz „Powiąż zużycie ze szpulą”. Rozdziel całą masę pomiędzy wybrane szpule. Domyślna opcja uzupełnia tylko historię. Jeśli masz pewność, że w magazynie brakuje odliczenia, wybierz „Odejmij brakującą masę” i wpisz masę wcześniej odjętą dla tej szpuli. Z zużycia 12,5 g po odjęciu wcześniej 10 g pozostaje do odjęcia 2,5 g. Sprawdź podsumowanie przed potwierdzeniem. Przypisanie jest jednorazowe i zachowuje zapisany koszt wydruku. Brak daty wydruku, późniejsze ważenie lub archiwizacja blokują odjęcie.

Archiwizacja zwalnia podajnik. Zaznacz „Pokaż archiwum”, aby przywrócić szpulę. Po przywróceniu wybierz podajnik ponownie.

Jeśli brakuje `remaining_g`, importer wylicza masę z `label_weight` i `weight_used`. Licznik `derived_mass` podaje liczbę takich szpul. Ujemny wynik lub brak danych do obliczeń przerywa import przed utworzeniem bazy. Importer odczytuje także `ean_barcode`, `notes` oraz opcjonalne `diameter_mm`, `density_g_cm3`, `flow_ratio` i `pa_k`. Nazwy pól kalibracyjnych wymagają potwierdzenia na pełnym eksporcie 20.0.3.

## Katalog z własnych szpul

Wybierz „Dodaj szpulę” i rozwiń katalog. Wyszukaj aktywną lub archiwalną szpulę po nazwie, materiale, EAN albo identyfikatorze SP. Możesz użyć samej tary, koloru lub pełnego profilu wraz z ceną. Przy pełnym profilu sprawdź masę z etykiety, a gdy jej brakuje, wpisz masę netto. Wzorzec pomija miejsce przechowywania, podajnik, prywatną notatkę i bieżący stan zużycia. Przy odbiorze zakupu kod kreskowy trzeba sprawdzić na nowym opakowaniu i wpisać osobno.

Flow Ratio i PA K zapisują parametry kalibracji. Nie zmieniają rozliczeń masy. Sprawdź ich zastosowanie dla konkretnej drukarki i dyszy. Kopie JSON V2 w formacie 11 zawierają odstępy kontroli po suszeniu, skład zamówień, notatki zakupowe, progi zapasu, daty ważenia i skróty identyfikatorów zadań Cloud z migracji, dziennik zadań LAN, warianty materiałów, blokady podajników, skróty RFID, dane energii, dane serwisu, pola profilu, prywatne notatki oraz reguły korekty importowanych rozliczeń. Aplikacja odczytuje także wcześniejsze formaty od 1 do 10.

## Eksperymentalny odczyt Bambu LAN

Obsługiwane jest jedno urządzenie. Serwer odczytuje raporty MQTT przez TLS na porcie 8883 i prosi o pełny stan po subskrypcji lub przy braku aktualnych danych. Nie uruchamia wydruków i nie steruje ruchem ani grzaniem. Sama telemetria nie zmienia zapasu. Dla jednoznacznego planu FTPS można wcześniej zatwierdzić rozliczenie po FINISH.

W Ustawieniach otwórz „Połączenie Bambu LAN i Cloud”. Podaj lokalny adres IPv4, numer seryjny i kod LAN. Przy pierwszym połączeniu V2 pobierze publiczny certyfikat drukarki bez wysyłania jej kodu. Porównaj odcisk SHA-256 z niezależnym, zaufanym źródłem. Jeśli nie możesz potwierdzić tożsamości drukarki, anuluj. Można też wskazać wcześniej zweryfikowany plik PEM.

Opcja „Zapamiętaj na tym urządzeniu” zapisuje jeden profil dopiero po udanej subskrypcji MQTT. Po restarcie kliknij „Połącz zapisaną drukarkę”. Rozłączenie zachowuje profil. „Usuń zapisane połączenie” kasuje go. Osobny plik obok bazy nie wchodzi do kopii JSON. Windows chroni dane przez DPAPI bieżącego użytkownika, Android przez Keystore. Na Linuksie instaluj `requirements-pi.txt` dla AES-GCM. Oddzielny klucz znajduje się w prywatnym katalogu `spoolpilot-v2` w XDG_CONFIG_HOME (domyślnie ~/.config). Osoba z dostępem do tego konta i obu plików może odszyfrować profil.

Opcjonalne uruchomienie przez zmienne środowiskowe wymaga certyfikatu z pliku. Przygotuj plik PEM zawierający wyłącznie publiczny certyfikat konkretnej drukarki. Zweryfikuj jego odcisk SHA-256 niezależnie w zaufanej sieci przed podaniem kodu LAN. Nie używaj pliku z kluczem prywatnym. Urządzenie po wymianie certyfikatu wymaga ponownego potwierdzenia tożsamości. Przykład w powłoce Bash z przykładowym adresem i numerem seryjnym:

```sh
python3 -m pip install -r requirements-pi.txt
export SPOOL_HOST=192.168.1.50
export SPOOL_SERIAL=NUMERSERYJNY
export SPOOL_CERT="$HOME/drukarka.pem"
python3 server.py
```

Wpisz kod LAN w terminalu po wyświetleniu pytania. Kod pozostaje w pamięci klienta MQTT. Nie wpisuj go w poleceniach, zgłoszeniach ani dokumentacji. Otwórz http://127.0.0.1:8090 i porównaj pomiary z ekranem drukarki. Panel odświeża się co trzy sekundy. Każdy odczyt wygasa po 30 sekundach bez aktualizacji danego pola. Wartości AMS pochodzą z raportu urządzenia i są oddzielone od ręcznych przypisań w magazynie.

Godzina na widżecie wskazuje odbiór ostatniego pomiaru przez telefon lub serwer. Sam identyfikator zadania i potwierdzenie polecenia nie odświeżają pomiaru. Podczas drukowania panel i duży widżet podają orientacyjną godzinę końca w lokalnej strefie czasowej. Po pauzie prognoza pojawi się ponownie, gdy drukarka zgłosi pozostały czas po wznowieniu.

Dla wydruków z trwałym identyfikatorem zadania serwer zapisuje postęp i zmiany podajników razem z przypisaniami szpul z magazynu. Po restarcie łączy raporty tej samej drukarki i zadania. Brak identyfikatora, brak raportu zakończenia lub ponowne użycie identyfikatora przez drukarkę mogą uniemożliwić rozliczenie przez dziennik. Czasy oznaczają odbiór raportów. Kopia zawiera nazwę zadania i skrót identyfikatorów drukarki i zadania.

W Historii wybierz zadania LAN do sprawdzenia. Otwórz wydruk w planerze, podaj masę lub wczytaj płytę i sprawdź warstwy zmian. W trakcie pracy wybierz „Odśwież dane LAN”, aby zobaczyć prognozę dla ostatniej odebranej warstwy. Zakres obejmuje stan na początku i końcu warstwy. Przy zmianie podajnika sprawdź ponownie proponowany podział. Prognoza zakłada, że wybrane szpule nie zostały ponownie zważone w trakcie druku. Po zakończeniu lub przerwaniu zadania odśwież dane i sprawdź rozliczenie. Przy brakach w raportach lub kilku narzędziach uzupełnij podział ręcznie. Dopiero zatwierdzenie rozliczenia zmienia magazyn. Dla szpul zważonych po odebraniu zakończenia aplikacja uzupełnia tylko historię. Przy pomiarach z telefonu uwzględnia czas potwierdzenia ważenia, nawet jeżeli kolejka dotarła dopiero po zakończeniu zadania. Przy równej milisekundzie rozstrzyga kolejność zapisu w bazie. Powtórzenie zapisu tego samego zadania LAN nie nalicza zużycia ponownie. Osobne wpisy ręczne nie są łączone z dziennikiem.

Do testu lokalnego użyj `python3 check_lan.py -v` z zainstalowanymi OpenSSL oraz zależnościami LAN. Test używa tymczasowych certyfikatów i symulowanego brokera na localhost. Zgodność z rzeczywistymi certyfikatami i firmware wymaga weryfikacji sprzętowej.

## Automatyczny odczyt planu płyty

Gdy drukarka podaje identyfikator zadania i liczbę warstw, monitor LAN szuka pociętego pliku wskazanego przez urządzenie. Jeżeli raport wymienia tylko płytę wewnątrz projektu, monitor sprawdza nazwy odpowiadające tytułowi w katalogu `/cache`. Przy braku danych ponawia próbę po 90 sekundach po kolejnym raporcie. Operacja odbywa się w tle. Osobna kopia jest zamykana po analizie, więc ręcznie otwarty plik pozostaje dostępny.

W widoku drukarki zobaczysz masę całej płyty po sprawdzeniu liczby warstw i numeru płyty w projekcie wielopłytowym. Masa jest prognozą z pliku. Nie wywołuje odliczenia. Po zmianie zadania wyniki poprzedniego odczytu wygasają. Brak identyfikatora, niepełny raport, inna liczba warstw lub brak dostępu do pliku mogą uniemożliwić odczyt.

Po kolejnym raporcie o wydruku z trwałym ID dziennik LAN zachowuje masę, liczbę warstw i numer płyty. Dane przetrwają restart oraz odtworzenie kopii. Odczyt przechodzi także z ostatnim raportem zakończenia, jeśli aplikacja zdążyła pobrać plik. Dziennik nie przechowuje jego treści. Otwórz w planerze zadanie LAN. Po udanym wydruku z jednym potwierdzonym narzędziem i jedną szpulą od pierwszej warstwy planer podpowie masę. Konflikt odczytów, późniejsze ważenie lub pominięcie obiektu blokują podpowiedź. Sprawdź podział, zanim zatwierdzisz rozliczenie. Historia zachowuje plan i końcowe rozliczenie osobno.

### Zgoda na rozliczenie jednego zadania

W Historii otwórz planer LAN. Jeśli od pierwszej warstwy widać tę samą szpulę, a z FTPS pochodzi plan dla jednego narzędzia, sprawdź numer SP, podajnik i masę. Wybierz „Zatwierdź odjęcie po zakończeniu”. Możesz wycofać zgodę, dopóki wydruk trwa. Rozliczenie obejmuje masę z płyty bez dodatkowych korekt. Koszt prądu pozostaje nieznany.

Po wyłączeniu obu grzałek na ostatniej warstwie pulpit i widżet mogą pokazać „Chłodzenie”. Wtedy zapas pozostaje bez zmian. Dopiero komunikat FINISH i potwierdzona ostatnia warstwa uruchamiają zapis. Anulowanie, wykryta zmiana podajnika lub szpuli, ważenie, pominięcie obiektu lub konflikt planu pozostawiają zadanie do sprawdzenia. Po ponownym otwarciu sprawdź Historię.

Zgoda obowiązuje w jednej bazie. Przetrwa restart aplikacji, ale nie wchodzi do eksportu JSON. Monitor na wybranym urządzeniu musi odebrać raport końcowy. Jeśli wyłączysz PC, jego zgoda nie przejdzie na telefon. Przy pracy bez PC prowadź zapis na Raspberry Pi lub w samodzielnej aplikacji Android z bezpośrednim połączeniem LAN. Android może przerwać pracę w tle.

Dla pliku z kompletnym zapisem ekstruzji V2 pokazuje szacunkowe zużycie na początku i na końcu bieżącej warstwy. Dla każdego materiału dzieli masę z planu proporcjonalnie do ruchu filamentu w kolejnych warstwach po uwzględnieniu retrakcji. Nie przelicza procentu czasu na gramy. Startowe płukanie i zmiana przepływu mogą zmienić wynik. Po otrzymaniu informacji o pominięciu obiektu monitor ukrywa wyliczenie warstw i zostawia pierwotny plan.

Przy pracy z Raspberry Pi włącz udostępnianie stanu drukarki podczas parowania telefonu. Android może wtedy wyświetlić plan odebrany z Pi, także po wyłączeniu PC. Bez tej zgody dane o wydruku pozostają lokalne. Widżet nie otrzymuje ścieżki pliku, tytułu ani identyfikatora zadania.

## Pliki drukarki przez FTPS

Włącz monitorowanie przed wysłaniem zadania z Bambu Studio. Niektóre wersje oprogramowania przekazują przez MQTT komunikat `project_file`. V2 wykorzystuje go jako wskazówkę do odczytu pliku z drukarki przez FTPS. Wymaga zgodnego identyfikatora zadania, numeru płyty i obsługiwanej lokalizacji. Jeśli komunikat zawiera sumę MD5, porównuje ją z pobranym plikiem. Nie uruchamia polecenia z komunikatu. Odrzuca adresy sieciowe w tym polu. Przy braku wskazówki pozostaje dotychczasowe wyszukiwanie na podstawie raportu drukarki. [Opis komunikatu w HaspelSync](https://github.com/Rdiger-36/HaspelSync/blob/main/src/mqtt.js#L460-L498).

Przy odczycie z pamięci podręcznej nazwa projektu może mieć inne znaki niż plik na karcie. Na przykład drukarka może zapisać „Uchwyt / lewy” jako „Uchwyt 2f lewy.gcode.3mf”. V2 sprawdza też numer płyty przesłany jako tekst. Kiedy pasują oba archiwa z końcówką `.3mf` oraz `.gcode.3mf`, wybierz właściwy plik w planerze. Źródła opisujące nazwy plików to [Home Assistant Bambu Lab](https://github.com/greghesp/ha-bambulab/blob/main/custom_components/bambu_lab/pybambu/models.py#L1437-L1445) i [HaspelSync](https://github.com/Rdiger-36/HaspelSync/blob/main/src/mqtt.js#L788-L797).

Jeśli drukarka odrzuci logowanie albo zmieni się jej certyfikat, automatyczny odczyt FTPS zostanie wstrzymany do ponownego połączenia. Zweryfikuj dane tej drukarki. Błąd dostępu do pliku po zalogowaniu może wynikać z uprawnień lub niedostępności pliku. Zmiana trybu LAN Only nie jest częścią procedury odczytu.

Skonfiguruj Bambu LAN na komputerze, Pi lub w samodzielnej aplikacji Android. W planerze rozwiń „Sprawdź G-code lub 3MF”, następnie „Pobierz z drukarki przez FTPS”. Wybierz katalog główny, `/cache` lub `/model`. Kliknij „Pokaż pliki”, wybierz nazwę i kliknij „Pobierz i sprawdź”. Przy kilku płytach wybierz właściwą. Dostępność katalogów i plików zależy od firmware i miejsca przechowywania wydruku.

V2 używa implicit FTPS na porcie 990, trybu pasywnego, loginu `bblp` i kodu z bieżącej konfiguracji LAN. Oba kanały TLS muszą przedstawić certyfikat skonfigurowanej drukarki. V2 pobiera listę i odczytuje G-code lub 3MF do 64 MiB. Jeżeli serwer zwraca rozmiar, aplikacja sprawdza długość pobranego pliku. Pliki na drukarce pozostają bez zmian.

Proces przechowuje jedną tymczasową kopię. „Zamknij kopię” zwalnia plik. Kopia wygasa po 15 minutach od ostatniego odczytu i jest usuwana także przy zamknięciu sesji LAN. Wybór nowego pliku w innej karcie może wymagać ponownego pobrania. Test `python3 check_ftps.py -v` uruchamia lokalny symulator z tymczasowymi certyfikatami OpenSSL.

## Propozycja po cięciu na tym samym komputerze

W wersji testowej na Windows wskaż w ustawieniach skryptu po cięciu pełną ścieżkę do `SpoolPilot-V2.exe` z katalogu aplikacji. To serwer z obsługą pliku jako argumentu. Jeśli slicer nie obsługuje tego sposobu wywołania, przetestuj przekazanie pliku ręcznie. Z działającym Pythonem w katalogu projektu możesz użyć poniższych poleceń.

```sh
python3 server.py "Uchwyt.gcode"
python3 server.py "Obudowa.gcode.3mf" --plate 2 --name "Górna pokrywa"
```

Program odczytuje jeden pocięty plik lokalnie. Nie modyfikuje G-code i nie uruchamia druku. Wybiera nazwę z `--name`, zmiennej `SLIC3R_PP_OUTPUT_NAME` lub nazwy pliku. Nazwa zadania musi odpowiadać nazwie po odrzuceniu końcówki .gcode, .3mf lub .gcode.3mf. Wielkość liter nie ma znaczenia. Tymczasowe nazwy typu plate_1 i projekty o wielu płytach bez wskazania płyty wymagają ręcznej weryfikacji. Nieobsługiwane dane powodują zakończenie z błędem, co może zatrzymać eksport w slicerze. Testuj na kopii.

Jeśli FTPS odrzuci logowanie lub w Cloud zabraknie masy, V2 może pokazać na pulpicie „Bambu Studio · lokalny plan”. Warunkiem jest wcześniejsze przekazanie pliku z programu do cięcia. Plan musi wskazywać jeden używany materiał, zgodny ze szpulą i odczytem aktywnego podajnika. V2 sprawdza nazwę, liczbę warstw, kolejność czasową oraz numer płyty, jeśli zawiera go archiwum. Obserwacja musi obejmować pierwszą warstwę. Program pomija powtarzające się zadania, niezgodne pliki oraz niepełne przypisania. Przy potwierdzonym parowaniu z dostępem do telemetrii telefon może pobrać prognozę przed wyłączeniem komputera. Do rozliczenia wymagane jest zatwierdzenie.

Na tym samym koncie i w tej samej bazie uruchom śledzenie LAN. Po wybraniu zadania w planerze sprawdź numer płyty, warstwy i szpulę przed użyciem propozycji. Dziennik proponuje wyłącznie pojedyncze narzędzie i jeden podajnik od pierwszej warstwy. Plan FTPS ma pierwszeństwo. Powtórzona nazwa z identyczną liczbą warstw, różne pliki lub wcześniejszy wydruk mogą zablokować podpowiedź. Zgodność nazwy i liczby warstw nie potwierdza tożsamości zadania.

Lista zawiera maksymalnie 128 propozycji i działa przez sześć godzin od cięcia. W SQLite zapisuje skróty nazwy i treści, masę, warstwy, płytę i czas. Starsze rekordy są usuwane przy kolejnym dodaniu. Kopia JSON nie przenosi propozycji. Zamknięcie PC nie wysyła ich do Pi. Żeby śledzić postęp przy wyłączonym PC, uruchom monitor LAN z FTPS bezpośrednio na Pi.

## Planowanie z pliku

W planerze rozwiń „Sprawdź G-code lub 3MF”. Wybierz tekstowy G-code lub pocięty projekt z plikami `Metadata/plate_N.gcode`. Jeśli projekt ma kilka płyt, wskaż jedną. Limit pliku wejściowego i rozpakowanej płyty wynosi po 64 MiB. Plik przesłany z lokalnej przeglądarki serwer analizuje w pamięci. Nie wysyła go do drukarki.

Analiza korzysta z komentarzy slicera `filament used [g]`, `total filament used [g]`, liczników warstw i jawnych komend T0–T63. Pokazuje maksymalnie 100 pierwszych zmian. Rozszerzenia producenta i makra mogą zmieniać rzeczywistą kolejność. Przed drukiem sprawdź wybraną płytę, mapowanie narzędzi i masy w slicerze.

Rozwiń „Podgląd ścieżek XY” i podaj numer warstwy od 1. Przy każdej zmianie warstwy aplikacja ponownie odczytuje plik i sprawdza skrót wybranego G-code. Kolory rozróżniają narzędzia, a opcja „Pokaż przejazdy bez ekstruzji” dodaje ruchy jałowe. Przycisk „Przyjmij zatrzymanie na warstwie” ustawia granicę rozliczenia w planerze. Sprawdź, czy wliczyć całą warstwę.

Widok obejmuje do 12 000 ruchów jednej warstwy, odcinki G0/G1 i łuki G2/G3 w płaszczyźnie XY z przesunięciem środka I/J. Ruchy o nieznanym początku i nieobsługiwane łuki mogą zostać pominięte. Wartości zakresu XY są orientacyjne. Makra, zmiany układu współrzędnych i komendy producenta mogą zmieniać rzeczywistą ścieżkę. Podgląd nie weryfikuje kolizji. Limit rysunku nie ogranicza sumowania ekstruzji.

Przycisk „Użyj w planie” przenosi zużycie jednej płyty do pola „Na kopię”. Jeśli płyta zawiera kilka modeli, liczba sztuk oznacza wtedy liczbę powtórzeń całej płyty. Przy podziale na narzędzia planuj każdą pozycję osobno. Po wybraniu innego pliku przenieś nowe wartości ponownie.

## Testowe pakiety CI

GitHub Actions przechowuje artefakty rozwojowe przez siedem dni. Pobierz archiwum swojej platformy z zakończonego przebiegu, rozpakuj je i porównaj SHA-256 pakietu z dołączonym plikiem SHA256SUMS.txt. Instalator Windows nie ma podpisu wydawcy. APK ma podpis debugowania. Korzystaj z oddzielnego konta testowego lub maszyny wirtualnej. Nie zastępuj działającej instalacji 20.0.3.

W [V2 tests](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/workflows/tests.yml) po wspólnym sprawdzeniu wszystkich platform powstaje również `SpoolPilot-V2-Test-Kit`. Zestaw zawiera trzy pakiety z jednego commitu, wspólny manifest, opis kompilacji BUILD.txt i [scenariusze testów sprzętowych](DEVICE_TESTS.md). Zestaw jest przeznaczony do prób przed wydaniem. Wyniki automatyczne nie potwierdzają działania na fizycznej drukarce.

### Windows x64

Sprawdź plik przez `Get-FileHash .\SpoolPilot-V2-Dev-Windows-x64.exe`. Instalator działa na koncie użytkownika. Skrót w menu Start uruchamia SpoolPilotDesktop.exe. Okno wymaga .NET Framework 4.8 i Microsoft Edge WebView2 Runtime. Serwer lokalny używa portu 8090 i kończy pracę przy zamknięciu okna. Przed aktualizacją lub odinstalowaniem zamknij aplikację. Po skonfigurowaniu zmiennych SPOOL_HOST, SPOOL_SERIAL i SPOOL_CERT przed uruchomieniem okna wpisz kod LAN w polu maskowanym. Program przekazuje go do procesu serwera przez prywatny potok. Do udostępniania telefonu lub pracy bez WebView2 użyj w terminalu `SpoolPilot-V2.exe --browser` z odpowiednimi opcjami. Zakończ ten serwer przez Ctrl+C. Dane są w profilu użytkownika poza katalogiem instalacji.

### Raspberry Pi OS 64-bit

Potrzebujesz Pythona 3.11 lub nowszego z SQLite. W nowym katalogu wykonaj:

```sh
sha256sum -c SHA256SUMS.txt
tar -xzf SpoolPilot-V2-Dev-Pi-arm64.tar.gz
python3 SpoolPilot-V2/server.py
```

Pakiet zawiera klienta MQTT. Interfejs nasłuchuje na adresie lokalnym. Z innego komputera możesz użyć istniejącego bezpiecznego połączenia SSH z przekierowaniem lokalnym, np. `ssh -N -L 8090:127.0.0.1:8090 użytkownik@adres-pi`. Przy przekierowaniu użyj tego samego portu po obu stronach, aby zgadzał się nagłówek Host. Dla domyślnego serwera otwórz http://127.0.0.1:8090.

## Android

[Instrukcja aplikacji samodzielnej](ANDROID.md) opisuje obsługiwane funkcje, testy oraz ograniczenia podpisu deweloperskiego. APK i SHA-256 są dostępne przez siedem dni w artefaktach [V2 tests](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/workflows/tests.yml) lub ręcznego przebiegu [Android standalone](https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/workflows/android.yml).

## Etykiety QR

Przefiltruj magazyn do 100 szpul i rozwiń „Etykiety i odczyt QR”. Wybierz A4 (33 etykiety, trzy kolumny po 11) lub rolkę 50 × 25 mm. Zapisz samodzielny plik HTML. Otwórz go w przeglądarce i drukuj przy 100% skali bez nagłówków i stopek. Najpierw sprawdź jedną etykietę na docelowej drukarce.

Aby skanować na żywo, wybierz „Skanuj aparatem” i pokaż całą etykietę. Funkcja wymaga dostępu do aparatu w aplikacji Android lub w obsługiwanej przeglądarce na localhost albo HTTPS. Obraz pozostaje na urządzeniu. Skanowanie kończy się po rozpoznaniu numeru, zamknięciu panelu, zmianie widoku, ukryciu strony lub po minucie. Możesz też wybrać zdjęcie bez uprawnień do aparatu.

Kod zawiera identyfikator szpuli w bieżącej bazie, np. `SP-1`. Odczyt zdjęcia lub wpisanie pełnego identyfikatora w wyszukiwarkę ustawia dokładny filtr. Po imporcie z innej wersji lub przełączeniu magazynu sprawdź zgodność identyfikatorów. Numer lokalny może odnosić się do innej szpuli w innej bazie.

Grafika i dekodowanie działają lokalnie. Plik `web/qr.mjs` zawiera qrcode-generator 2.0.4 (MIT) i jsQR 1.4.0 (Apache 2.0) wraz z licencjami. Odtworzenie pakietu wymaga `npm ci` oraz `node build.mjs` w katalogu `packaging_tools/qr`. Skrypt `python3 check_labels.py` używa Playwright i PyMuPDF do sprawdzenia wymiarów i liczby stron wydruku.

## Zakupy i suszenie

Rozwiń „Zakupy i suszenie” na karcie szpuli. Wpisz masę netto pojedynczego opakowania i liczbę sztuk. Podaj, ile z nich to wkłady. Możesz dopisać notatkę, np. nazwę sklepu. W Warsztacie rozwiń „Progi niskiego zapasu”. Zapisz osobno próg dla pojedynczej szpuli, domyślną rezerwę materiału lub wartość dla konkretnego materiału. Wartość 0 wyłącza dany próg. System sumuje wyłącznie aktywne szpule. Wartość równa progowi nie powoduje ostrzeżenia. Lista zakupów jest lokalna. Żadne zamówienie nie trafia do sklepu.

Przy odbiorze podaj rzeczywistą liczbę opakowań, masę jednej sztuki, cenę za kg, tarę i lokalizację. Każde odebrane opakowanie tworzy oddzielną szpulę bez przypisania do podajnika. Reszta pozostaje na liście. Wpisz osobno tarę pełnej szpuli i rdzenia użytego do wkładu. Dla różnych cen lub mas przyjmuj partie oddzielnie. Przykładowo dla dwóch szpul i trzech wkładów wpisz łącznie 5 opakowań, w tym 3 wkłady. Przy odbiorze jednej sztuki każdego rodzaju wpisz 2 oraz 1. Na liście zostanie jedna szpula i dwa wkłady. Jednorazowo przyjmiesz maksymalnie 100 sztuk.

Minutnik przechowuje godzinę rozpoczęcia, planowany czas i wpisaną temperaturę. Przed włączeniem suszarki sprawdź instrukcje producentów urządzenia, filamentu i szpuli. Minutnik służy wyłącznie do ewidencji. Po upływie czasu sprawdź urządzenie i potwierdź zakończenie lub anuluj cykl. Aplikacja nie wysyła powiadomień w tle.

Karta szpuli pokazuje orientacyjne parametry dla rozpoznanego materiału. Sprawdź je dla konkretnego produktu i wpisz ręcznie. Po zakończeniu historia pokazuje pełne minuty, maksymalnie do czasu zaplanowanego. Zakończenie po 75 minutach ze 120 zapisuje 75 minut i wskazuje 45 minut do uzupełnienia. Anulowanie oraz skrócony cykl nie przesuwają daty ostatniego pełnego cyklu. Przy późnym potwierdzeniu termin kolejnej kontroli liczony jest od planowanego końca.

W Warsztacie rozwiń „Odstępy między kontrolami”. Domyślnie przypomnienia pojawiają się po 3, 7 lub 30 dobach zależnie od grupy materiałów. Ustawienie 0 wyłącza przypomnienie dla grupy. Po otwarciu Warsztatu lub wybraniu szpuli w Planerze sprawdź komunikat. Termin jest wskazówką do kontroli, wilgotność filamentu wymaga osobnego sprawdzenia. Migracja odczytuje `dry_days_pa_tpu`, `dry_days_petg_abs` i `dry_days_pla` z sekcji `settings`.

Import JSON obsługuje też zakończone cykle powiązane ze szpulą i pozycje zakupowe z rozpoznanym źródłem. Dla cykli pole `dried_at` traktowane jest jako czas zakończenia. Importer przenosi także zakupy bez podanego źródła, gdy znany jest materiał. Przy odbiorze sprawdź nazwę, cenę, kolor i tarę. Nieznany kolor zastępuje szary. Błędne powiązania i cykle bez daty trafiają do licznika `skipped_supply`. Obsługiwane pola obejmują `is_refill`, `qty`, `refill_qty`, `spool_qty`, `label_weight`, `note` oraz `settings.material_reserves_g` i `settings.low_spool_threshold_g`.

## Scalanie duplikatów szpuli

Przed połączeniem sprawdź, czy oba wpisy opisują tę samą fizyczną szpulę. Zakończ druk, zsynchronizuj telefony i zrób kopię JSON. W Magazynie przy co najmniej dwóch aktywnych wpisach rozwiń „Scal duplikaty szpuli”.

1. Wskaż wpis, którego numer SP, profil, tarę i cenę chcesz zachować. Wybierz drugi wpis do usunięcia. Jego etykieta QR straci ważność.
2. Zważ szpulę z rdzeniem i wpisz masę brutto. Sprawdź podgląd. Nowy zapas odpowiada ważeniu po odjęciu tary pierwszego wpisu. Przykładowo 491 g brutto i 100 g tary daje 391 g netto.
3. Potwierdź po sprawdzeniu obu numerów. Wpisy zachowują historyczne nazwy i ceny w wydrukach. Aplikacja przenosi powiązania historii, ważeń, podajników, suszenia i zakupów, łączy notatki oraz uzupełnia brakujący wariant, półkę i kod kreskowy. Po scaleniu sprawdź przypisanie AMS i wydrukuj etykietę z zachowanym numerem.

Sprzeczne dane materiału, koloru, wariantu, kodu, podajnika lub RFID, dwa przyjęcia dostawy, udział obu wpisów w jednym wydruku i aktywne suszenie blokują scalanie. Po zmianie bazy wykonaj podgląd ponownie. Cofnięcie operacji wymaga przywrócenia kopii.

## Kopia i odtwarzanie V2

1. Zakończ rozliczanie wydruków i zsynchronizuj oczekujące zmiany telefonu. Na urządzeniu przechowującym dane otwórz zakładkę „Ustawienia”, rozwiń „Kopia danych V2” i wybierz „Pobierz kopię JSON”.
2. Wskaż zapisany plik w polu podglądu. V2 sprawdza sumę SHA-256 oraz próbuje odtworzyć dane w pamięci. Porównaj liczbę szpul, wpisów w archiwum, wydruków, cykli i pozycji zakupowych. Suma pomaga wykryć uszkodzenie pliku. Korzystaj wyłącznie z własnych kopii.
3. Na komputerze uruchom serwer z nową ścieżką bazy, np. `SPOOL_DB="$HOME/proba-odzyskania.sqlite" python3 server.py` w Bash. Na Androidzie użyj czystej instalacji na urządzeniu testowym. Wskaż kopię i wybierz „Odtwórz w pustej bazie”. Program ponownie sprawdzi pustą bazę przed zapisem. Nie kasuj dotychczasowych danych w celu zwolnienia miejsca na import.
4. Porównaj szpule, powiązania, ceny, historię i ostatnie pomiary z oryginałem. Sprawdź stan minutników na urządzeniu, ponieważ kopia zawiera też cykle będące w toku. Po odtworzeniu utwórz nowe powiązanie telefonu z nową bazą.

Podgląd importu wskazuje bazę docelową, liczbę aktywnych szpul, ich łączną masę netto, ulubione wydruki, otwarte zakupy oraz niezakończone zadania LAN. Przy włączonym monitorze LAN odtworzenie i import z 20.0.3 wymagają świeżego raportu gotowości lub zakończenia. Utrata połączenia i ręczne wyłączenie monitora nie usuwają blokady aktywnego wydruku. Podłącz ponownie tę samą drukarkę i poczekaj na potwierdzenie zakończenia, błędu lub gotowości. Raport z innej drukarki i sam pomiar temperatury nie wystarczą. Następnie ponownie wybierz plik. Po odebraniu stanu przygotowania, druku lub pauzy rejestrator LAN zapisuje w lokalnej bazie skrót identyfikatora drukarki. Przy braku potwierdzenia blokada odtwarzania i scalania szpul pozostaje po restarcie, także bez numeru zadania. Taki wydruk nadal wymaga ręcznego rozliczenia. Znacznik pozostaje w kopii SQLite, lecz nie w przenośnym eksporcie JSON. W przypadku błędu rejestratora sprawdź stan urządzenia przed każdą operacją na danych. Zmiana stanu drukarki po otwarciu podglądu może wymagać powtórnej weryfikacji. Import 20.0.3 wymaga pustej bazy docelowej.

### Zastąpienie używanej bazy kopią V2

Zakończ suszenie i rozlicz zadania. Używaj jednej instancji serwera dla danego pliku. Zsynchronizuj wszystkie telefony. Serwer nie widzi oczekujących zmian na odłączonym urządzeniu. Zapisz kopię JSON bieżących danych i zachowaj ją osobno.

1. Wskaż kopię V2, którą chcesz odtworzyć. Sprawdź cel i porównaj podsumowania. Na Androidzie operacja dotyczy lokalnej bazy telefonu. Kolejka zdalna pozostaje oddzielna.
2. W sekcji „Zastąp całą bazę lokalną” wskaż zapisaną kopię obecnej bazy. Aplikacja porównuje zawartość tabel i numerację z bieżącym stanem.
3. Wpisz „ZASTĄP” i potwierdź. Cała dotychczasowa zawartość zostanie zastąpiona w jednej transakcji. Po zmianie danych powtórz podgląd i zachowaj aktualną kopię.
4. Odśwież inne otwarte karty i sprawdź znaną masę, najnowszy wydruk i przypisania. Serwer odwołuje zaproszenia i sesje oraz zmienia identyfikator bazy. Sparuj telefony ponownie. Nie usuwaj kopii zabezpieczającej do końca weryfikacji.

### Kopia całej bazy na komputerze lub Pi

Uruchom w osobnym terminalu pod tym samym kontem i z takim samym ustawieniem `SPOOL_DB` jak dla serwera. Podaj nową nazwę pliku.

```bash
python3 server.py --snapshot "SpoolPilot-kopia.sqlite"
```

W instalacji Windows uruchom `SpoolPilot-V2.exe --snapshot "SpoolPilot-kopia.sqlite"` z katalogu programu i wskaż zapisywalny katalog docelowy. Polecenie nie uruchamia serwera. Kopia SQLite obejmuje zatwierdzone dane, w tym zapisane w WAL. Program weryfikuje integralność bazy i odwołania między tabelami, a po zapisaniu wypisuje SHA-256. Istniejący plik nie zostanie zastąpiony. Na Linuksie zapisz na systemie plików obsługującym dowiązania twarde, np. ext4, a następnie skopiuj plik na nośnik. To prywatna, niezaszyfrowana kopia, obejmująca również identyfikator bazy i rejestr operacji synchronizacji. Przed sprawdzeniem kopii wykonaj jej duplikat, ustaw `SPOOL_DB` na duplikat i uruchom osobną instancję bez drukarki i udostępniania telefonu. Formularz w aplikacji przyjmuje wyłącznie JSON.

W ustawieniach dodasz profile drukarek. Każdy zachowuje własne przypisania i blokady podajników. Przed przełączeniem drukarki rozłącz sesję LAN i poczekaj na potwierdzenie zakończenia druku. Jeśli w trakcie awarii zmienił się adres IP, możesz zaktualizować adres tej samej drukarki. Po przywróceniu kopii wpisz ponownie adres i numer seryjny w profilu.

Przy podawaniu z suszarki przez AMS ustaw materiał w drukarce i przypisz do używanego wejścia szpulę z suszarki. Przy rozliczaniu sprawdź każdy odcinek. Sprzeczny odczyt materiału, koloru, odmiany lub identyfikatora RFID wymaga ręcznego wskazania szpuli.

Format SpoolPilot-V2/18 dodaje składniki masy z planera. Można wczytać także starsze kopie V2. Nowa kopia obejmuje lokalną bazę użytkową, łącznie z numeracją szpul, korektami, wpisami zakupowymi i odebranymi dostawami. Limit pliku to 16 MiB. Kopia przechowuje nazwy profili i przypisania podajników. Nie zawiera adresów ani numerów seryjnych z konfiguracji LAN, kluczy TLS, sesji ani zdalnej kopii podręcznej i kolejki telefonu. Dane są niezaszyfrowane, w tym notatki użytkownika. Przechowuj je prywatnie. Import wcześniejszego formatu 20.0.3 opisano osobno.

### Porównanie planu z historią po imporcie

W historii użyj filtra „Kontrola importu”. Przegląd wykrywa rozbieżność materiału, oznaczenie archiwalnego 3MF bez masy planu i zakończone pomyślnie wydruki z zużyciem mniejszym od planu o ponad 0,02 g. Pominięte obiekty lub korekty mogą obniżyć zużycie. Wartości z planu nie zmieniają stanu magazynu. Oznaczenie pliku informuje o stanie w chwili eksportu. Sam plik i ścieżka pozostają poza kopią. Starsze kopie V2 nadal można odczytać, ale bez odtworzenia pominiętych w nich planów.

## Pusta szpula i korekta zużycia

Najpierw rozlicz ostatni wydruk i odłącz szpulę od podajnika. W magazynie rozwiń **Szpula się skończyła** i potwierdź **Zapisz 0 g**. To nowe ważenie. Historia wydruków zachowuje poprzednie masy. Korekty tych wpisów nie zmieniają stanu po ważeniu.

Uczenie wymaga ważenia początkowego, co najmniej 200 g masy bazowej i odchylenia do 10%. Potwierdź, że od ostatniego ważenia zapisano wszystko dla tego samego materiału i wariantu. Wpisy ręczne i starsze wpisy bez rozbicia muszą zawierać wyłącznie surową masę z programu do cięcia. Pomiń uczenie, jeśli część filamentu zużyto poza ewidencją. Wydruki nieudane, rozbieżności po edycji masy z planera, sprzeczne materiały i historia importowana wykluczają próbkę.

Planer zapisuje dla każdej szpuli osobno masę bazową po przeliczeniu gęstości, stałe dodatki na start i płukanie oraz końcową liczbę odliczonych gramów. Uczenie pomija wcześniejszy zapas procentowy. Od masy z ważenia odejmuje stałe dodatki. Sumę tak skorygowanych ważeń dzieli przez sumę mas bazowych, odejmuje jeden i wyraża wynik w procentach. Dzięki temu wcześniejsza korekta nie wpływa ponownie na wyliczenie.

Przykład dla 1000 g netto i 940 g z planera przy 10 g na start i płukanie. Wcześniejsza korekta 3,093% dawała łącznie 979,07 g zużycia. Jeśli szpula fizycznie się skończyła, nowa próbka daje (1000 − 10) / 940 − 1, czyli około 5,319%. Przy wielu próbkach dłuższe serie mają większy wpływ. Korekta zapisów w historii może wykluczyć wcześniejszą próbkę. W planerze włącz korektę zamiast zwykłego zapasu. Sprawdź, czy masa z pliku nie obejmuje już startu i płukania. Metoda dotyczy przedwczesnego wyczerpania szpuli i nie wykrywa zawyżonych odliczeń.

## Ważenie seryjne

W magazynie zawęź wyniki, np. do jednej półki. Wybierz „Ważenie seryjne”. Kolejka obejmuje widoczne aktywne szpule poza tymi, dla których działa minutnik suszenia. Sprawdź identyfikator i tarę. Wyjmij szpulę z podajnika i zważ ją bez akcesoriów. Wpisz masę brutto w gramach. Podgląd pokazuje masę netto i różnicę względem bieżącego stanu magazynu.

„Potwierdź pomiar” od razu zapisuje jeden wynik, także gdy masa się nie zmieniła. Późniejsze korekty wcześniejszych wydruków zachowają ten pomiar. „Pomiń” pozostawia stan szpuli bez zmian. „Zakończ” przerywa serię i zachowuje potwierdzone wyniki. Jeśli stan szpuli zmienił się w międzyczasie, zakończ serię i sprawdź jej dane przed kolejnym ważeniem.

Po pierwszym pomiarze podgląd wylicza prognozę z ostatniej zapisanej masy netto pomniejszonej o późniejsze zużycie z historii. Odchylenie to wynik nowego ważenia minus prognoza. Ręczna zmiana masy netto w edycji szpuli również ustawia punkt odniesienia. Wcześniejsze wydruki skorygowane po ważeniu nie zmieniają prognozy.

### Ryzyko wyczerpania szpuli

W planie serii, symulacji powtórki oraz prognozie trwającego wydruku LAN V2 ostrzega, gdy przewidywany zapas spada do 5 g lub poniżej. Jeśli bezwzględne odchylenie ostatniego ważenia od prognozy jest większe, wyznacza próg dla tej szpuli. Potrzebne są dwa ostatnie zapisy masy i dodatnie zużycie pomiędzy nimi. Wyliczenie uwzględnia aktualne korekty rozliczeń i pomija pozycje dotyczące tylko historii. Sprawdź zmianę tary lub ręczną zmianę masy, bo mogą zawyżyć próg.

Przy ujemnej prognozie V2 podaje niedobór w gramach. Dla jednej wybranej szpuli porównuje z jej masą zapotrzebowanie całej serii. Rezerwa ustawiona w planerze nadal ogranicza liczbę kopii. Ostrzeżenie nie powiększa rezerwy i nie zmienia rozliczenia.

## Serwis drukarek

W zakładce „Warsztat” rozwiń „Serwis drukarek”. Dodaj urządzenie pod własną nazwą i wpisz łączną liczbę godzin pracy z jego licznika. Dla każdej czynności podaj interwał oraz stan licznika przy ostatnim przeglądzie. Jeśli chcesz rozpocząć harmonogram od dzisiaj, pozostaw bieżący odczyt.

V2 oblicza termin na podstawie wpisanego licznika. Aktualizuj go ręcznie. Ostrzeżenie „Wkrótce” pojawia się po upływie 80% interwału. To próg przyjęty w V2. Po osiągnięciu terminu zadanie ma status „Do wykonania”. Po wykonaniu przeglądu sprawdź stan licznika i potwierdź wpis. Dziennik zachowa datę, odczyt i notatkę. Zmiana interwału zachowuje poprzedni punkt odniesienia.

Import 20.0.3 obsługuje zadania z `maintenance_items` i dziennik z `maintenance_logs`. Do odczytu nazwy i godzin wykorzystuje `printers_list` oraz `printer_config` dla drukarek powiązanych z serwisem. Raport wskazuje brak licznika (`unknown_meters`) i zachowane wpisy bez zadania (`detached_logs`). Sprawdź te pozycje przed użyciem harmonogramu. Numery seryjne i dane połączenia nie są potrzebne do serwisu.

## Energia i czas wydruku

W „Rozlicz wydruk” podaj energię w Wh lub wybierz szacunek ze średniej mocy w watach i czasu w minutach. Ustaw cenę za kWh z umowy. Dla taryfy stałej wpisz czas, jeśli chcesz go śledzić. Wartość 0 w polu czasu oznacza brak pomiaru czasu. Wartość 0 w polu Wh daje zerowy koszt energii.

W Ustawieniach otwórz „Domyślne ceny i moc”. Stawka za kWh, średnia moc i cena kilograma dotyczą nowych wpisów. Zmiany nie przeliczają historii ani istniejących szpul. Ustawienia zapamiętane w formularzu rozliczenia na urządzeniu mają pierwszeństwo przed domyślną taryfą bazy. Planowanie powtórek podpowiada stawkę z bazy i korzysta z zapisanej energii. Jeżeli w historii jest tylko czas druku, możesz oszacować zużycie ze średniej mocy.

Importer 20.0.3 odczytuje z `settings` pola `energy_cost_per_kwh`, `printer_avg_watts` i `default_cost_per_kg`. Dostępna precyzja to 0,0001 zł/kWh, 1 W oraz 0,01 zł/kg. W raporcie sprawdź liczbę przeniesionych ustawień oraz ich wartości. Kopie JSON V2 od wersji 12 zachowują domyślne ceny i moc. Starsze kopie V2 pozostawiają te pola puste.

G12 korzysta z dwóch konfigurowalnych przedziałów niższej stawki. Równe godziny początku i końca wyłączają dany przedział. G12w stosuje niższą stawkę także przez całe soboty i niedziele. Święta przypadające w dni robocze wymagają osobnego sprawdzenia. Rozliczenie przyjmuje koniec w chwili zapisu i równomierne zużycie w każdej minucie. Strefa czasowa pochodzi z urządzenia wyświetlającego formularz. Zapisuj wydruk bezpośrednio po zakończeniu. Dla starszych wydruków z odczytem kosztu można podać rzeczywistą średnią stawkę za kWh jako stałą.

Opcja zapamiętania stawek zapisuje je lokalnie w przeglądarce lub WebView. Historia zachowuje użyte stawki, podział czasu i wynik rozliczenia. Import odczytuje pola `energy_kwh` i `duration_seconds`. W przypadku braków podsumowanie oznacza niepełne dane. CSV zawiera czas, energię, rodzaj taryfy, czas w niższej strefie i koszt energii.

## Kolory Bambu Lab

W formularzu dodawania rozwiń „Kolory Bambu Lab”. Osiem próbek obejmuje wybrane kolory PLA Basic, PLA Matte i PETG HF. Wybór ustawia nazwę, materiał, wariant i kolor. Wpisane wcześniej wartości ceny, tary i masy zostają zachowane.

W odczycie AMS i EXT sprawdź wariant oraz kod RGB. Znak ≈ oznacza opis przybliżony wyliczony z barwy, jasności i nasycenia. Dopasowanie do palety wymaga zgodności materiału, wariantu i koloru. Podobieństwo nazw nie wystarcza do powiązania RFID. Na Androidzie widżet AMS pokazuje nazwę koloru aktywnego podajnika po pobraniu odczytu ze zgodnego serwera.

## Dopasowanie AMS i RFID

Przy aktywnym połączeniu Bambu LAN na komputerze lub Pi otwórz „Dopasuj szpule AMS po RFID” i wybierz „Sprawdź przypisania”. Porównaj propozycję z rzeczywistym położeniem szpuli. Potwierdzenie zmienia lokalne dane. V2 nie steruje podajnikiem.

- Znany znacznik pozwala przypisać szpulę do wolnego podajnika. V2 zachowa jej masę.
- Przy zgodnym materiale i kolorze można powiązać znacznik z ręcznie przypisaną szpulą. Gdy w magazynie jest podobna szpula bez znacznika, najpierw sprawdź jej identyfikator i przypisz ją ręcznie.
- Dla nowego znacznika sprawdź materiał, wpisz cenę i tarę oraz zweryfikuj szacowaną masę. V2 używa masy nominalnej i procentu z raportu. Przy braku wiarygodnej pojemności zakłada 1000 g. Przy braku prawidłowego dodatniego procentu proponuje masę nominalną. Skoryguj tę wartość przed zatwierdzeniem, szczególnie przy pustej szpuli.
- W edycji szpuli możesz zablokować przypisanie lub usunąć powiązanie z RFID. Ręczna zmiana pozostaje możliwa. Archiwizacja zwalnia podajnik i usuwa blokadę, zachowując znacznik przy szpuli.

Po utracie połączenia, zmianie raportu AMS lub zmianie stanu szpul ponów podgląd. V2 obsługuje cztery moduły po cztery pozycje i wyświetla osobny podajnik EXT. Poziom wilgotności 1–5 pochodzi z raportu AMS. Obsługa RFID dotyczy pozycji A1–D4. Na Androidzie użyj [bezpośredniego połączenia LAN](ANDROID.md#bezpośredni-odczyt-bambu-lan) do odczytu AMS w magazynie telefonu.

Importer rozpoznaje `manual_lock` przy przypisaniu i zapisuje skrót `tag_uid`. Liczniki `locked_slots`, `linked_tags` i `skipped_tags` wskazują przeniesione blokady, zapisane znaczniki oraz pominięte identyfikatory, w tym duplikaty. Skrót pozwala skojarzyć znacznik w różnych kopiach. Przechowuj kopie prywatnie.

### Prognoza zapasu AMS

W planerze zaznacz jedną szpulę w AMS i podaj zużycie, liczbę sztuk oraz rezerwę. Gdy wybrana szpula nie wystarczy, V2 pokaże prognozę dla pozostałych pozycji tego samego modułu. Dla każdej szpuli uzupełnij pole „Wariant materiału”, np. Basic lub Matte. Import odczytuje je z pola `subtype`.

Prognoza korzysta z lokalnych przypisań. V2 wymaga zgodności materiału i wariantu, odrzuca różne znane średnice i przyjmuje tolerancję do dwóch jednostek na kanał RGB. Pomija suszone i zarchiwizowane szpule, pozostałe moduły i EXT. To orientacyjny dobór. Przed drukiem sprawdź stan fizyczny, zgodność profili i ustawienie Auto Refill w drukarce. Prognoza nie zmienia kosztu ani planu serii.

## Rozliczenie według warstw

1. W planerze wczytaj plik i wybierz „Rozlicz warstwy i zmiany szpul”. Możesz też rozwinąć „Przerwany wydruk i zmiany szpul” bez pliku i podać ręcznie masę jednego narzędzia oraz liczbę warstw.
2. Wybierz szpulę dla każdego używanego narzędzia. Przy wymianie podaj pierwszą warstwę drukowaną z nowej szpuli. Interfejs numeruje warstwy od 1. Przy przerwaniu porównaj dwa warianty, z ostatnią warstwą i bez niej. W trybie liniowym niezerowy procent postępu zastępuje numer warstwy.
3. Dodatkowy zapas, materiał startowy i straty AMS wpisuj tylko wtedy, gdy nie są już uwzględnione w masie ze slicera. Podaj faktyczną liczbę zmian AMS dla odcinka. Start doliczany jest raz, do pierwszego użytego odcinka. Przy kilku narzędziach na tej samej warstwie decyduje niższy numer narzędzia.
4. Wybierz „Sprawdź rozliczenie”. Zweryfikuj masy, wynik wydruku i koszt energii. W formularzu możesz skorygować wszystkie wartości. Dopiero „Zapisz” rozlicza szpule. Wstępny podział trafia do edytowalnej notatki. Gdy przekracza 1000 znaków, zachowywane jest podsumowanie.

Jeżeli drukarka pominęła model, w sekcji „Pominięte obiekty” podaj pierwszą warstwę w całości pominiętą dla tego modelu. Pozostałe pola zostaw puste. V2 odejmuje ruchy E oznaczonego obiektu od odpowiednich szpul. Udziały liczy względem pełnej ścieżki narzędzia. Sprawdź zmianę masy, podpory i liczbę rzeczywistych zmian AMS przed potwierdzeniem. Funkcja działa lokalnie i nie wysyła poleceń do drukarki.

Wymagane są dane ekstruzji oraz sparowane znaczniki komentarzy `printing object` i `stop printing object` (również z `start` i identyfikatorem) lub `EXCLUDE_OBJECT_START NAME=…` i `EXCLUDE_OBJECT_END`. Powtarzające się nazwy oznaczają ten sam obiekt. Przy niespójnych znacznikach, ponad 128 nazwach lub ponad 100 000 kombinacji obiektu, narzędzia i warstwy opcja jest niedostępna.

Podział według ekstruzji wykorzystuje komendy G0–G3, M82/M83, G90/G91 i G92 oraz odlicza cofnięcia filamentu. Dla każdej płyty i narzędzia rozdziela masę slicera proporcjonalnie do zarejestrowanych przesunięć E na kolejnych warstwach. Bez wystarczających danych dostępny jest szacunek liniowy. Szczególnej kontroli wymagają makra, zmiana szpuli w środku warstwy i pominięte obiekty.

### Linia startowa, zmiana filamentu i wieża

Po wczytaniu pociętego pliku planer rozróżnia dodatni ruch E przed pierwszą warstwą i ruchy podczas układania warstw. Wartość startowa obejmuje wszystkie rozpoznane podania przed pierwszą warstwą. Znaleziona komenda M983 może być warunkowa. Sama obecność komendy nie zwiększa masy.

Przy jednej szpuli i jednym odcinku można potwierdzić start wyliczony z długości, średnicy i gęstości. Gdy w profilu brakuje średnicy, widoczna w podglądzie wartość wynosi 1,75 mm. Gęstość pochodzi ze szpuli, a w razie braku z pliku. Przeliczenie 100 mm przy 1,75 mm i 1,24 g/cm³ daje około 0,298 g. Tylko po potwierdzeniu ta wartość zastąpi ręcznie wpisany dodatek. Sprawdź, czy wydruk rzeczywiście przeszedł etap przygotowania i czy slicer już go nie uwzględnił.

W obrębie warstw oznaczone sekcje `FLUSH_START`, `WIPE_TOWER_START` i `FilamentChangeGCodeStart` z pasującymi zakończeniami wskazują wspólne ruchy. Przy zagnieżdżeniu każdy ruch trafia wyłącznie do najgłębszej sekcji. Planer pokazuje jej udział do wybranej granicy warstwy, zachowuje go po pominięciu obiektu i pyta o potwierdzenie ewentualnych dodatkowych strat AMS. Gdy oznaczenia są niespójne, sprawdź podział ręcznie. Dane z pliku pozostają prognozą.

### Korekty i dokładność

Współczynnik gęstości w podglądzie wynika z porównania profilu szpuli z polem `filament_density` slicera. Przy różnicy do 0,01 g/cm³ pozostaje równy 1. Zakres korekty wynosi 0,8–1,25. Bez wiarygodnej gęstości slicera obliczenia pomijają korektę. Przy braku gęstości szpuli PLA CF przyjęto 1,29 g/cm³. Sprawdź dane producenta przed rozliczeniem.

## Powtórki z historii

W Historii rozwiń „Zaplanuj powtórkę” przy udanym wydruku. Podaj liczbę kopii i średnią stawkę energii. W przypadku taryfy stałej pola domyślnie używają stawki z wpisu. Czas i energia są proporcjonalne do danych historycznych, o ile zostały zapisane. Koszt materiału wynika z aktualnych cen szpul. Aplikacja nie wysyła zlecenia na drukarkę i nie rezerwuje materiału.

Planer sumuje zużycie przypisane do tej samej szpuli. Dla każdej takiej pozycji wymaga jednej szpuli na całą serię. Gdy zabraknie materiału albo oryginalna szpula jest w archiwum lub w trakcie suszenia, planer szuka zamiennika o tym samym materiale, wariancie, kolorze i zapisanej średnicy. Wymaga uzupełnionego wariantu, a zgodność pustych pól średnicy wymaga ręcznego sprawdzenia. Większe pozycje mają pierwszeństwo. Planer wybiera najmniejszą wystarczającą szpulę i pomija szpule już uwzględnione w planie. Sprawdź ustawienia profilu i fizyczne położenie przed drukiem.

## Bambu Cloud w Historii

Eksperymentalna integracja z API Bambu. Testy wykorzystują symulowane odpowiedzi. Zgodność z rzeczywistym kontem i regionalnymi mechanizmami weryfikacji wymaga sprawdzenia.

1. W Historii wybierz „Bambu Cloud · konto lub raport”. Upewnij się, że pracujesz w zaufanej aplikacji V2 lub jej lokalnym interfejsie. Wybierz region konta, wpisz konto i hasło. Zależnie od odpowiedzi usługi wprowadź kod z e-maila lub aplikacji uwierzytelniającej.
2. Wybierz drukarkę po numerze seryjnym i kliknij „Pobierz historię”. Strony obejmują po 20 zadań konta. Lista pokazuje aktywne i zakończone zadania wybranej drukarki. Jeśli strona jest pusta, sprawdź starsze strony. Raport bez ostatecznej masy spróbuj pobrać później.
3. Przy aktywnym zadaniu przypisz szpule i sprawdź procent postępu. V2 może go uzupełnić ze świeżego odczytu MQTT tej samej drukarki i zadania. To wartość z chwili otwarcia. Bez pasujących danych wpisz ją ręcznie. „Oszacuj zapas” rozdziela masę zgodnie z raportem AMS, sumuje powtarzające się szpule i prognozuje zużycie proporcjonalnie do postępu. Wydruk wielokolorowy może zużywać materiały nierównomiernie. Zakładany jest stan sprzed druku. Zadania w toku nie można zatwierdzić.
4. Kliknij zakończone zadanie, przypisz szpule i sprawdź rozliczenie. Samo pobranie nie zmienia magazynu. Dane LAN, historia 20.0.3 i późniejsze ważenia podlegają tym samym kontrolom co przy imporcie z pliku.
5. Jeśli komputer był wyłączony przy zakończeniu, otwórz aktualną stronę historii konta. Gdy numer drukarki i identyfikator zadania są zgodne z otwartym wpisem, sprawdź masę i szpulę. Zaznacz potwierdzenie połączenia i zatwierdź rozliczenie. V2 odrzuci sprzeczne wyniki, starszy raport, raport z pliku i zmiany w trakcie potwierdzania. Kolejny FINISH nie odejmie ponownie filamentu. Osobna blokada odtwarzania kopii nadal wymaga potwierdzenia stanu drukarki po ponownym połączeniu.
6. Kliknij „Zakończ sesję lokalną”. To usuwa dostęp w V2. Nie unieważnia tokenu u dostawcy. Po przeładowaniu strony aplikacja wymaga ponownego logowania.

Możesz też wybrać „Wyślij kod e-mail bez hasła”. Aplikacja prosi o wysyłkę kodu przez `sendemail/code`, również po wyzwaniu e-mail przy logowaniu hasłem. Dla TOTP pobiera cookie CSRF z `/api/csrf` i wysyła kod na `/api/sign-in/tfa`. Połączenia HTTPS trafiają tylko do `api.bambulab.com`, `bambulab.com` lub odpowiednich domen .cn, bez przekierowań.

Po wyborze drukarki kliknij „Obserwuj na żywo przez Bambu Cloud”. V2 sprawdza powiązanie urządzenia z kontem, subskrybuje jego raporty na regionalnym serwerze MQTT przez TLS na porcie 8883 i prosi o pełny stan. Zmiany AMS i postępu widać w panelu. Możesz obserwować jedną drukarkę naraz. MQTT Cloud nie otwiera dostępu do plików FTPS. W trybie LAN Only korzystaj z połączenia lokalnego.

Podczas odbioru MQTT Cloud monitor sprawdza pierwszą stronę zadań Bambu. Przy opóźnieniu danych wykonuje maksymalnie pięć prób na ten sam zestaw identyfikatorów w sesji. Pobiera wyłącznie pasujący plan w toku (status 1 lub 4). Porównuje numer drukarki i identyfikatory zadania, pomija podobne tytuły i odrzuca kilka pasujących raportów. Na starszym firmware samo pole `task_id` pozwala wyświetlić masę, ale rozliczenie wymaga stabilnego identyfikatora. [Sposób rozróżniania zadań w integracji Home Assistant](https://github.com/greghesp/ha-bambulab/blob/main/custom_components/bambu_lab/pybambu/models.py#L4349-L4384).

Przy jednym zgodnym podajniku i potwierdzonym materiale widać prognozę zapasu po wydruku. Dla A2 z 924 g i planu 195,87 g to około 728,13 g. Prognoza nie zmienia stanu magazynu. Po zmianie szpuli, pominięciu obiektu albo niejednoznacznym odczycie sprawdź zużycie w Historii. Przy odczycie FTPS indeks materiału pochodzi z narzędzia o dodatniej masie w G-code. Sprzeczność z materiałem przypisanym do szpuli blokuje wcześniejszą zgodę na automatyczne odjęcie.

Dla kilku narzędzi z rozpoznanymi podajnikami widać osobne masy planu AMS, np. A2 150,15 g i A3 45,72 g. Po zakończeniu wydruku w Historii V2 może wypełnić przypisania szpul na podstawie przebiegu od pierwszej warstwy i zgodnego raportu Cloud. Przy zgodnym podziale aplikacja sprawdza także masę każdej szpuli przed zapisem, nawet gdy obie są z czarnego PLA. Po zamianie rolek liczą się przypisania z chwili wydruku. Przy brakujących danych, zmianie szpuli w podajniku, ważeniu lub pominięciu obiektu sprawdź powiązania ręcznie. Zapis zawsze wymaga zatwierdzenia.

Dostęp do historii przez REST wygasa po 15 minutach, rozpoczęta weryfikacja po 5 minutach. Aktywny klient MQTT przechowuje token w pamięci na potrzeby ponownych połączeń do rozłączenia lub zakończenia procesu. Po odświeżeniu strony możesz rozłączyć monitor w Ustawieniach. Dane logowania nie trafiają do bazy ani kopii JSON. Nie wysyłaj ich w zgłoszeniach.

Przy weryfikacji sposobu komunikacji wykorzystano publiczne opisy i implementacje [Home Assistant Bambu Lab](https://github.com/greghesp/ha-bambulab/blob/main/custom_components/bambu_lab/pybambu/bambu_cloud.py) oraz [Bambuddy](https://github.com/maziggy/bambuddy/blob/main/backend/app/services/bambu_cloud.py). Zachowanie usług może się zmienić.

## Raport wydruku Bambu Cloud z pliku

W Historii rozwiń „Bambu Cloud · konto lub raport” i wybierz plik poniżej sekcji konta. V2 czyta lokalnie pojedynczy obiekt JSON aktywnego lub zakończonego zadania. Funkcja nie loguje się na konto Bambu ani nie pobiera plików z adresów w raporcie. Przykład ze sztucznymi danymi

```json
{
  "id": 123,
  "deviceId": "DEMO01",
  "status": 2,
  "title": "Znacznik",
  "endTime": "2026-01-10T12:30:00+01:00",
  "costTime": 1800,
  "weight": 12.5,
  "amsDetailMapping": [{"ams": 0, "weight": 10}, {"ams": 1, "weight": 2.5}]
}
```

Podaj rzeczywiste przypisania szpul z czasu drukowania. Kilka pozycji może wskazywać tę samą szpulę. Gdy raport zawiera rodzaj filamentu, lista obejmuje szpule pasujące materiałem. Możesz poprawić podział przed zatwierdzeniem, zachowując sumę gramów oraz ilość każdego wskazanego materiału. Jeżeli pola projektu i podajnika wskazują różne materiały, sprawdź wydruk i rozlicz go ręcznie. Brak podziału AMS wymaga ręcznego przypisania całej masy. Aplikacja zaokrągla czas do minut w formularzu. Sprawdź energię i stawkę. Każdą szpulę zważoną w V2 później niż koniec wydruku program uwzględnia wyłącznie w historii. W przypadku zgodnych czasów rozlicza zużycie w magazynie.

Pojedynczy plik ma limit 1 MiB. Ograniczony zestaw pól trafia do lokalnego serwera lub modułu Androida. Wymagane są masa z dokładnością do 0,01 g i data zakończenia ze strefą czasową. V2 rozpoznaje duplikat, gdy zgadzają się identyfikatory drukarki i zadania z raportu Cloud lub LAN. Sprawdź wpisy ręczne, inne identyfikatory i historię przeniesioną ze starszej wersji przed zatwierdzeniem. Przy nowym imporcie z 20.0.3 V2 porównuje także datę `last_weighed_at` z końcem wydruku i blokuje zapis zadania o rozpoznanym `cloud_task_id`. Data z eksportu bez strefy jest interpretowana jako UTC. Importer zachowuje datę ważenia oddzielnie od pomiarów masy, bo obecna masa w magazynie może się różnić od wyniku ostatniego ważenia. Kopie V2 w formatach 1–8 nie zawierają tych dwóch dodatkowych danych migracji.

## Naprawa zawyżonego zużycia

1. W Ustawieniach pobierz kopię JSON V2 i wskaż zapisany plik w polu „Sprawdź własną kopię V2”. Zachowaj go prywatnie.
2. Rozwiń „Napraw zawyżone zużycie”, wybierz aktywną szpulę i od 1 do 100 różnych wydruków z edytowalnym rozliczeniem. Dla każdej pozycji podaj masę z pliku slicera przypadającą na tę szpulę i faktycznie wydrukowane warstwy. Wpisz dodatkowy zapas 0–25% oraz nieuwzględnione straty 0–50 g. Jeśli podział jest niepewny, sprawdź najpierw wydruk w planerze.
3. Wybierz „Pokaż zmiany”. Dla masy 300 g, zapasu 2% i startu 1,5 g wynik wynosi 307,5 g. Porównaj stan przed i po, ostatnie ważenie i koszt materiału całego wydruku. Program przelicza wprowadzone dane i akceptuje tylko obniżenie zużycia. Nie rozpoznaje samodzielnie błędów slicera.
4. Zatwierdź wyłącznie po sprawdzeniu podglądu. V2 porównuje zawartość kopii z aktualnymi danymi szpul, historii, rozliczeń i pomiarów. Zmiana tych danych wymaga ponownego sprawdzenia aktualnej kopii. Zapis obejmuje wszystkie wybrane wydruki w jednej transakcji. Po późniejszym ważeniu korekta aktualizuje tylko historię. Czas, energia i zużycie pozostałych szpul pozostają bez zmian.

## Lokalny raport dla Codex

Na komputerze z V2 uruchom w PowerShell poniższe polecenie, aby zobaczyć raport przed udostępnieniem.

```powershell
$program = Join-Path $env:LOCALAPPDATA 'Programs\SpoolPilot-V2-Dev\SpoolPilot-V2.exe'
& $program --diagnostics
```

Jeśli chcesz używać narzędzia w lokalnym Codex, w tej samej sesji PowerShell wykonaj `codex mcp add spoolpilot-v2 -- "$program" --mcp`. Dla instalacji ze źródeł użyj `codex mcp add spoolpilot-v2 -- python3 "/pełna/ścieżka/SpoolPilot-V2/server.py" --mcp`. Aby usunąć konfigurację, wykonaj `codex mcp remove spoolpilot-v2`.

Narzędzie `spoolpilot_diagnostics` korzysta ze standardowych strumieni procesu według [protokołu MCP](https://modelcontextprotocol.io/specification/2025-11-25). Nie otwiera portu ani nie łączy się z drukarką. Czyta bazę lokalnego użytkownika w trybie tylko do odczytu. Nie przyjmuje parametrów ani zapytań SQL. Raport zawiera status, wersję formatu i liczniki. Pomija tytuły, ścieżki, adresy, identyfikatory, dane logowania i zawartość plików. Narzędzie nie wysyła raportu do innej rozmowy.

- `openRuns` oznacza zadania bez zarejestrowanego wyniku. `pendingReview` liczy zakończone zadania czekające na rozliczenie.
- `massMismatch` porównuje masę wpisu z sumą przypisanych pozycji zużycia. `missingUsage` liczy wpisy z dodatnią masą bez przypisania. Oba wyniki wymagają oceny, szczególnie po migracji.
- `feederConflicts` i `materialConflicts` liczą konflikty zapisane przy zmianach podajników. `unassignedFeedEvents` wskazuje zmiany bez rozpoznanej szpuli.
- `unavailable` oznacza brak dostępnej, zgodnej bazy. Diagnostyka nie tworzy ani nie aktualizuje schematu.
