# SpoolPilot V2 · sprawdzenie pakietów testowych

Wersja rozwojowa. Testy automatyczne obejmują Windows Server 2022, Ubuntu x64 i ARM64, emulator Androida 14 oraz symulatory usług. Poniższe próby na urządzeniach pozostają otwarte. Pełny zakres braków zawiera [PARITY.md](PARITY.md).

## Przygotowanie

1. Rozpakuj zestaw do nowego katalogu. Zapisz identyfikator commitu i link z BUILD.txt. Weryfikuj sumy przed uruchomieniem. W systemie Linux wykonaj `sha256sum --strict -c SHA256SUMS.txt`. W PowerShell w katalogu zestawu wykonaj poniższy skrypt.
2. Zachowaj instalację 20.0.3 oraz prywatną kopię JSON i SQLite. Wyłącz automatyczne rozliczanie równoległych instalacji na czas próby. Pracuj na odrębnej bazie testowej. Do testów sieciowych używaj tylko własnej drukarki i konta.
3. Windows ma instalator bez podpisu wydawcy. APK ma tymczasowy podpis debugowania. Instalacja kolejnego APK z innym podpisem może być niemożliwa bez odinstalowania aplikacji. Odinstalowanie usuwa jej lokalne dane.

```powershell
$entries = Get-Content -LiteralPath .\SHA256SUMS.txt
foreach ($entry in $entries) {
    if ($entry -notmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_.-]+)$') { throw 'Błędny wpis sumy' }
    $expected = $Matches[1]
    $file = $Matches[2]
    $actual = Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop
    if ($actual.Hash -ne $expected) { throw "Niezgodna suma pliku $file" }
    Write-Output "OK $file"
}
```

Porównanie z manifestem wykrywa uszkodzenie plików. Autentyczność źródła sprawdzaj w repozytorium i przebiegu Actions. W pojedynczym artefakcie platformy manifest obejmuje jeden pakiet.

## Scenariusze do wykonania

| Środowisko | Próba | Oczekiwany wynik |
|---|---|---|
| Aparat Android | Odrzuć dostęp, wybierz zdjęcie, potem przyznaj dostęp i zeskanuj wydrukowaną etykietę. Otwórz skaner ponownie i przejdź do innej aplikacji. | Zadziała odczyt z pliku i z aparatu. Filtr pokaże tylko wskazaną szpulę. Po odczycie i w tle aparat zostaje zwolniony. |
| Windows 10 i 11 x64 | Zainstaluj w profilu testowym z WebView2. Zapisz szpulę, zamknij okno i uruchom ponownie. Powtórz po aktualizacji z poprzedniej kompilacji V2. | Dane i historia pozostają zgodne. Po zamknięciu okna proces serwera kończy pracę. |
| Raspberry Pi OS 64-bit | Wykonaj instrukcję z README. Wprowadź szpulę, uruchom serwer ponownie i sprawdź stan z przeglądarki. | Lokalna baza zachowuje wpis. Dostęp przez tunel SSH działa bez publicznego portu magazynu. |
| Android ARM, w tym 8 i bieżący system | Dodaj szpulę i zapisz pomiar. Zamknij i uruchom aplikację. Wykonaj kopię oraz odtworzenie w pustej instalacji testowej. | Masa, historia i podajniki są zgodne. Wybór plików działa. |
| Android sparowany | Sparuj przez TLS. Przerwij dostęp do serwera, zapisz zmianę półki, notatkę i ważenie tej samej szpuli. Wznów połączenie i zsynchronizuj dwukrotnie. Powtórz z konfliktem i dostępem tylko do odczytu. | Jeden pomiar, jedna notatka i jedna zmiana półki. Bez uprawnienia do notatek serwer nie przesyła ich treści. Konflikt wymaga decyzji. Odczyt nie daje prawa zapisu. |
| Bambu LAN i AMS | Sprawdź odcisk certyfikatu. Porównaj stan, temperatury i pozycje z panelem urządzenia. Obserwuj istniejący wydruk z wymianą szpuli i przerwą sieci. | Po powrocie sieci widać aktualne dane. Zmiany podajników odpowiadają rzeczywistości. Zapis zadania odejmuje masę raz. |
| Utrata połączenia | Podczas istniejącego druku przerwij połączenie aplikacji, uruchom ją ponownie i sprawdź podgląd odtwarzania. Po zakończeniu połącz tę samą drukarkę i ponów podgląd. | Przy braku potwierdzenia podgląd informuje o blokadzie. Raport z innego urządzenia nie usuwa jej. Po potwierdzeniu końca i zamknięciu zarejestrowanych przebiegów blokada druku znika. |
| Telefon i drukarka LAN | Włącz usługę w tle, widżety i oszczędzanie energii. Sprawdź po zablokowaniu ekranu, utracie Wi-Fi oraz po rozłączeniu. | Odczyt ma aktualny czas, utrata łączności jest widoczna, rozłączenie zatrzymuje usługę. |
| Odczyt podczas druku | Po pierwszym błędzie transferu udostępnij plik właściwej płyty. Po udanym odczycie poczekaj na raport urządzenia i uruchom aplikację ponownie. | Zapisany plan odpowiada płycie. Po wznowieniu sesji LAN i potwierdzeniu rozliczenia zapas maleje tylko raz. |
| Skrypt slicera | Ustaw skrypt w Bambu Studio, potnij próbną płytę na jeden materiał, sprawdź zgodność pliku przed i po wywołaniu. Porównaj też dwa różne pliki o tej samej nazwie i liczbie warstw. | Oryginał zachowuje zawartość. Przy niejednoznacznych danych brak podpowiedzi. |
| FTPS | Otwórz wcześniej pocięty projekt wielopłytowy z pamięci drukarki. Porównaj płytę, warstwę i gramy ze slicerem. | Właściwa płyta i masy. Zamykanie kopii nie usuwa pliku z drukarki. |
| Bambu Cloud | Wybierz właściwy region, zaloguj się i przejdź weryfikację. Wybierz drukarkę po numerze seryjnym. Porównaj aktywne i zakończone zadania. Sprawdź ponowny import tego samego zadania po LAN. | Podgląd nie zmienia stanu. Po zatwierdzeniu brak drugiego obciążenia. Zakończenie sesji usuwa lokalny dostęp. |
| Migracja 20.0.3 | Otwórz podgląd prywatnego eksportu. Porównaj sumy, braki, aktywne i archiwalne szpule, przypisania, ceny, zakupy, suszenie, serwis i historię. Odtwórz kopię V2 w oddzielnej bazie. | Zachowany stan netto, rozróżnienie braku kosztu od zera, brak ponownego odjęcia zużycia. Udokumentuj każdą nieprzeniesioną informację. |

## Kontrola liczb

Na nowej bazie dodaj dwie szpule po 500 g. Rozlicz po 30 g i 15 g w jednym zadaniu. Sprawdź 470 g i 485 g. Zważ pierwszą szpulę i zapisz 471 g netto. Skoryguj zużycie do 32 g oraz 12 g. Oczekiwany wynik to 471 g i 488 g oraz 44 g w historii. Sprawdź te same liczby po restarcie i odtworzeniu kopii.

## Zapis wyniku

Dla każdej próby zapisz datę, commit, system, architekturę, model i wersję firmware, oczekiwany oraz rzeczywisty wynik i status. Rozróżnij próby zaliczone, nieudane oraz niewykonane. Usuń z dowodów dane konta, numery seryjne, kody, certyfikaty, prywatne nazwy i linki. Nie publikuj kopii magazynu. Zaliczenie tej listy nadal wymaga zestawienia funkcji z 20.0.3 przed wydaniem.

## Symulacja ciągłości zapisu V2

`python check_continuity.py` odtwarza powtarzane raporty, zerwanie łączności, pauzę, zmianę szpuli między dwoma materiałami i ponowny zapis po zamknięciu. `python check_continuity.py --cycles 30 --interval 14.85` rozkłada te same próby na około 7 godzin i 55 minut.

`python check_plate_session.py` na Linuksie z OpenSSL tworzy lokalny serwer FTPS i certyfikat na czas testu. Przerywa pierwsze pobranie, sprawdza ponowienie po upływie czasu, wybór drugiej płyty, rozłączenie, pauzę i powtarzane zakończenie. Co cztery scenariusze sprawdza pełny druk, pominięcie obiektu, sprzeczną masę z ponownego pobrania oraz przerwanie druku. Po każdym rozliczeniu odtwarza kopię i porównuje historię oraz obie szpule. Domyślnie zegar testowy przyspiesza ponowienia. Opcja `--cycles 60 --interval 15` sprawdza prawdziwe odstępy przez około 7 godzin i 30 minut.

Oba testy używają tymczasowych baz i fikcyjnych danych. Raporty trafiają do monitora bez rzeczywistej drukarki. Transport MQTT jest testowany oddzielnie w `check_lan.py`.

### Utrata połączenia podczas druku z AMS Lite

`python check_cloud_session.py` uruchamia lokalny serwer MQTT z TLS i dwie osobne próby po 225 warstw. Weryfikuje subskrypcję, odrzucenie zapamiętanego wyniku, pauzę, wznowienie transmisji przy warstwie 113 i chłodzenie przy 95%. Po trzech FINISH symuluje zatwierdzenie masy z REST, powtórne rozliczenie i odtworzenie kopii. Oba obiekty mają ten sam tytuł. Pierwszy korzysta z PLA w A2, drugi z PETG w A3. Opcje `--cycles` i `--interval` regulują liczbę prób i odstęp między warstwami w sekundach.

W drugim scenariuszu `python smoke.py` pomija końcowy raport MQTT. Potwierdzenie w interfejsie łączy wynik z symulowanego konta Cloud z otwartym wpisem. Przy późniejszym FINISH pozostaje jedno rozliczenie i 728,13 g z początkowych 924 g. Przed próbą na własnym urządzeniu zabezpiecz kopię magazynu.

### Telefon z kopią planu

W `python check_pairing.py` lokalny serwer TLS przekazuje prognozę A2 wyłącznie sparowanemu telefonowi z uprawnieniami do stanu drukarki. Po zatrzymaniu serwera niezależny rejestr na telefonie otrzymuje wynik. Próba obejmuje obcy numer drukarki, opóźniony FINISH, dwa identyczne raporty zakończenia i szybkie IDLE przed powiadomieniem, anulowanie, pominięcie obiektu i zmianę podajnika. Powiadomienie wolno wypełnić tylko przy zgodności zapisów. Żadna z tych operacji nie może zmienić stanu magazynu.

### Cały cykl z wyłączeniem komputera

`python check_handoff.py` wykonuje piętnaście przyspieszonych prób. PC odczytuje przez lokalny serwer FTPS drugą płytę z pliku 3MF. Pierwsza waży 67 g, a druga 195,87 g. Telefon jest sparowany przed pojawieniem się planu. Usługa monitorowania pobiera prognozę przez TLS. Przy warstwie 4 z 225 i postępie 23% serwer PC zostaje wyłączony. Dalsze raporty testowe trafiają tylko do modułu telefonu. Scenariusze obejmują zakończenie, przerwanie, pominięcie obiektu, zmianę A2 na A3, utratę połączenia i ponowne zakończenie. Kolejne próby sprawdzają krótkotrwałą zmianę PLA na PETG w tym samym slocie, pustą pozycję A2, wymianę RFID, zmianę koloru i pierwsze odczyty zgodnego lub obcego RFID. Testy obejmują też różnicę między planem z PC i masą z Cloud oraz sprzeczny materiał odebrany tuż przed potwierdzeniem końca. Scenariusz `studio` symuluje odmowę FTPS, przekazanie pociętego pliku przez lokalny skrypt Studio oraz przejęcie prognozy przez telefon. Puste pozycje są raportowane samym indeksem. W każdej próbie sprawdzana jest liczba powiadomień i brak nieautoryzowanych rozliczeń. Parametr `--seconds 9300` rozkłada jeden kompletny druk na 2 h 35 min, z raportami co najwyżej co 15 sekund. Jest to syntetyczna oś czasu.

### Sprawdzanie kolejnych raportów AMS Lite

Uruchom `python check_handoff.py --virtual --trace frames.csv` w katalogu projektu. Wybierz nową nazwę pliku przy kolejnej próbie. Test wykorzystuje wirtualny zegar monitora i przekazuje stan co 15 sekund lub częściej przy zmianach warstwy. Sieć testowa TLS, FTPS i lokalne bazy nadal działają w czasie rzeczywistym. Parametr `--seconds 9300` bez opcji `--virtual` pozwala sprawdzić przebieg w naturalnym tempie.

W pliku CSV kolumna `pc_online` pokazuje dostępność komputera. `paired_after_g` zawiera prognozę pozostałej masy po zakończeniu, gdy telefon ma wiarygodne przypisanie. Puste pole oznacza brak prognozy. W scenariuszu `material` jeden raport na warstwie 129 zawiera PETG. Od tej chwili prognoza ma pozostać pusta mimo późniejszych odczytów PLA. W wierszach chłodzenia `cooling` ma wartość 1. Końcowe powiadomienie jest sprawdzane oddzielnie po trzech komunikatach końcowych i przejściu do stanu bezczynności. Raporty CI są syntetyczne i nie zawierają danych konta ani identyfikatorów urządzeń.

Test `python check_plate_session.py` sprawdza także pojedynczy komunikat o pominięciu obiektu tuż przed rozłączeniem. Po wznowieniu wcześniejsza zgoda na automatyczne odjęcie całej masy powinna być wycofana.

### Dwie czarne szpule i odwrócona kolejność w Cloud

Uruchom `python check_ams_lite.py` dla dwóch szybkich prób lub `python check_ams_lite.py --cycles 12 --interval 15.5` dla długiej serii. W tym osobnym przykładzie testowym A2 zawiera czarne PLA, A3 czarne PETG. Każda z 225 warstw jest zgłaszana dwukrotnie. Obserwator ponownie otwiera bazę na warstwach 4, 113 i 224. Wydruk zaczyna od A2, na warstwie 80 przechodzi na A3 i na warstwie 145 wraca do A2. Symulowane wskaźniki 0 i 100 z AMS Lite nie sterują gramaturą.

Raport Cloud podaje najpierw A3. Test celowo zamienia ilości między materiałami i wymaga odrzucenia takiego zapisu. Następnie zatwierdza poprawne rozliczenie, próbuje je powtórzyć, odtwarza kopię w oddzielnej bazie i sprawdza obie masy oraz historię. W pierwszej próbie osobny plan wielomateriałowy dzieli 195,87 g na 150,15 g PLA i 45,72 g PETG. To inny scenariusz niż próba z całą płytą na A2.
