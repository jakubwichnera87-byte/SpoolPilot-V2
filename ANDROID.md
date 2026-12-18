# SpoolPilot V2 dla Androida

Minimalny poziom API to 26 (Android 8). Wersję samodzielną sprawdzono na emulatorze Androida 14. Wymaga aktualnego Android System WebView. Osobny identyfikator `dev.spoolpilot.v2.preview` izoluje ją od innych wydań. Uprawnienie INTERNET służy połączeniu TLS z wybranym serwerem. Widok ładuje zasoby z APK, a prywatny interfejs uruchamia operacje na bazie SQLite w procesie aplikacji.

## Zakres prób

Dodaj szpulę, oszacuj serię i rozlicz wydruk. Zamknij aplikację, uruchom ją ponownie i sprawdź stan oraz historię. Eksport CSV korzysta z systemowego okna zapisu. Plik CSV obejmuje wybrane wydruki. Nie zawiera pełnej kopii bazy.

APK z CI ma podpis debugowania generowany na maszynie wykonującej kompilację. Kolejne kompilacje mogą mieć inny klucz. Do czasu wdrożenia trwałego podpisu używaj wyłącznie danych testowych. Odinstalowanie usuwa bazę. W tej wersji nie ma jeszcze pełnej synchronizacji. W planerze wybierz G-code lub pocięty 3MF przez systemowy selektor. Android odczytuje plik do 64 MiB w osobnym wątku. Na czas analizy tworzy jego kopię w prywatnej pamięci podręcznej i usuwa ją po odczycie. Po ponownym otwarciu aplikacji wybierz plik ponownie.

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

Użyj prywatnego IPv4 komputera lub Pi. Nie udostępniaj portu 8443 w internecie. Przeglądarkę administracyjną otwórz lokalnie. W ustawieniach, w sekcji „Parowanie telefonu”, wybierz „Utwórz link”. Przekaż go prywatnie na telefon. W ustawieniach aplikacji rozwiń „Magazyn serwera”, wklej link i wybierz „Połącz”. Link zawiera odcisk certyfikatu i jednorazowy sekret, wygasa po pięciu minutach. Każdy nowy link unieważnia poprzedni niewykorzystany link.

„Odśwież” pobiera aktualny stan aktywnych szpul. Zmiany lokalne telefonu pozostają w oddzielnej bazie. „Zapomnij” usuwa zapisany dostęp na telefonie. „Cofnij wszystkie dostępy” w panelu komputera lub restart serwera unieważnia sesje po stronie serwera. Na telefonie pozostaje prywatna kopia ostatnio odebranych danych do pracy bez połączenia. Cofnięcie dostępu nie usuwa tej kopii. Użyj „Zapomnij”, aby usunąć ją z telefonu.

## Lokalizacja, notatka i ważenie bez połączenia

Domyślnie link pozwala tylko przeglądać stan magazynu. Aby upoważnić telefon do zmian lokalizacji, przed utworzeniem nowego linku zaznacz „Zezwól na zmianę lokalizacji szpul”. Telefon zapisuje ostatni odczyt i kolejkę w prywatnym katalogu aplikacji.

1. W sekcji „Magazyn serwera” wpisz nową lokalizację przy wybranej szpuli i naciśnij „Do kolejki”. Dla jednej szpuli możesz zapisać jednocześnie jedną lokalizację, jedną notatkę i jedno ważenie. Wymaga to odpowiednich uprawnień i aktualnego serwera. Każdy wpis można odrzucić oddzielnie.
2. Po odzyskaniu połączenia wybierz „Synchronizuj”. Po restarcie serwera wygeneruj nowy link z uprawnieniami i sparuj ten sam serwer. Adres, certyfikat i identyfikator bazy muszą się zgadzać, gdy kolejka zawiera wpisy.
3. Po utracie odpowiedzi ponów synchronizację. Serwer zapamiętuje wykonane operacje. Edycja innego pola na komputerze nie powoduje nadpisania tego pola.
4. Przy konflikcie porównaj planowaną lokalizację z ostatnim odczytem. Aby zachować dane serwera, odrzuć oczekującą zmianę. Aby ponowić zmianę z telefonu, wybierz „Zachowaj lokalizację z telefonu”, sprawdź różnicę, potwierdź i ponownie uruchom synchronizację. Kolejna zmiana lokalizacji na serwerze może ponownie wywołać konflikt. Wpisy dotyczące usuniętych lub zarchiwizowanych szpul zostają w kolejce z informacją o odrzuceniu.

„Wynik ostatniej synchronizacji” pokazuje czas próby na telefonie, numer szpuli, rodzaj i wynik każdej podjętej operacji. Po przerwaniu połączenia pokazuje też liczbę wpisów, których wysyłka jeszcze się nie rozpoczęła. „Brak potwierdzenia” oznacza, że zapis mógł dotrzeć do serwera. Ponów synchronizację bez wpisywania danych od nowa. Jeżeli serwer potwierdził zapisy, ale nie udało się odczytać magazynu, użyj „Odśwież”. Do tego czasu widzisz starszą kopię. Raport nie zawiera treści notatek, lokalizacji ani masy. Aplikacja zachowuje go do następnej próby wysłania zmian, ponownego parowania lub usunięcia połączenia.

Notatki są domyślnie prywatne. Zaznacz „Zezwól na odczyt i zmianę notatek aktywnych szpul” tylko dla zaufanego telefonu. Telefon otrzyma notatki wszystkich aktywnych szpul i zachowa je w lokalnej kopii. Wybierz „Notatka SP-…”, wpisz tekst do 1000 znaków i naciśnij „Dodaj notatkę do kolejki”. Wysłanie pustego pola usuwa treść. Po konflikcie porównaj tekst z ostatnim odczytem i odrzuć oczekującą zmianę albo wybierz „Zachowaj notatkę z telefonu”, potwierdź i ponownie zsynchronizuj. Ponowne parowanie bez tego uprawnienia ukrywa treść notatki w kolejce. Nadal można ją odrzucić. Do wysłania potrzebne jest ponowne parowanie z dostępem do notatek. Zmiana uprawnień nie usuwa już pobranych danych z urządzenia. „Zapomnij” usuwa także niewysłane wpisy.

Uprawnienie „Zezwól na zapisywanie ważeń szpul” działa niezależnie od edycji lokalizacji. Włącz je przy tworzeniu linku, aby udostępnić także tarę i wersję szpuli. Wpisz masę brutto przy aktywnej szpuli i naciśnij „Dodaj ważenie”. Porównaj stan netto z wynikiem pomiaru, zatwierdź i zsynchronizuj przed ponownym użyciem szpuli. Telefon szacuje czas potwierdzenia pomiaru na podstawie ostatniego odczytu czasu serwera i czasu, który upłynął na urządzeniu. Opóźnienie odpowiedzi sieciowej może obniżyć dokładność. Gdy pomiar i zakończenie wydruku następują w bliskim odstępie, sprawdź rozliczenie. Serwer odrzuca czas z przyszłości i starszy od poprzedniego pomiaru V2 tej szpuli. Po zmianie zegara lub restarcie telefonu odśwież dane przed nowym ważeniem. Oczekujące wpisy ze starszej wersji bez daty używają chwili synchronizacji. Nowe ważenie wymaga serwera zwracającego czas przy odświeżaniu.

Zmiana samej lokalizacji lub notatki pozostawia ważenie aktualne. Zmiana masy, tary lub nowsze ważenie, nawet z identycznym wynikiem, unieważnia stary pomiar. Jeżeli tylko lokalizacja jest sporna, serwer może przyjąć ważenie i pozostawić w kolejce wyłącznie lokalizację. Starsze wpisy bez identyfikatora stanu pomiaru wymagają zgodności pełnej wersji szpuli. Sprawdź najnowszy stan, odrzuć konflikt i wykonaj nowe ważenie. Serwer odrzuca pomiary podczas suszenia i w archiwum. Po utracie odpowiedzi najpierw ponów synchronizację, aby odebrać potwierdzenie już wykonanego zapisu. Użycie „Zapomnij” usuwa także kolejkę po potwierdzeniu.

Możesz wkleić link, wybrać zdjęcie prywatnego kodu QR lub nacisnąć „Skanuj aparatem” w panelu parowania. Odczyt kodu uzupełnia pole linku. Sprawdź adres i naciśnij „Połącz”. Zdjęcie traktuj jak jednorazowe hasło. Nie publikuj go i usuń po użyciu. Zdjęcia etykiet szpul odczytuj w osobnej sekcji magazynu. Wybór zdjęcia korzysta z systemowego selektora plików.

## Widżety ekranu głównego

Na komputerze lub Pi uruchom monitor LAN oraz serwer parowania. Przed utworzeniem linku włącz „Udostępnij stan drukarki i AMS dla widżetów”. To osobna zgoda, którą możesz połączyć z wybranymi uprawnieniami magazynu. Sparuj telefon nowym linkiem. Na ekranie głównym wybierz jeden z czterech widżetów SpoolPilot.

- **Drukarka** pokazuje postęp, warstwy, pozostały czas, temperatury i aktywny podajnik. Skrót z aparatem otwiera panel etykiet. Naciśnij „Skanuj aparatem” i zezwól na dostęp do aparatu albo wybierz zdjęcie.
- **Postęp** pokazuje pasek, warstwę i czas.
- **Stan** zajmuje jeden wiersz.
- **AMS** pokazuje cztery pozycje aktywnego modułu. Przy braku informacji o module wyświetla moduł A.

Widżety pokazują ostatni odczyt serwera z datą i godziną. Użyj przycisku odświeżania, aby pobrać nowy odczyt. Android planuje aktualizację co 30 minut i może opóźniać ją w trybie oszczędzania baterii. Po odświeżeniu magazynu serwera w aplikacji widżety także dostają nowy odczyt. Poza stanem pracy, postępem, warstwami, czasem, temperaturami i podajnikami telefon może odczytywać dane magazynu w zakresie linku. Widżety nie pobierają tytułu wydruku, numeru seryjnego ani identyfikatorów RFID. Nie wysyłają poleceń do drukarki. Użyj „Zapomnij”, aby usunąć dostęp i wyczyścić informacje widżetów.

## Bezpośredni odczyt Bambu LAN

1. Połącz telefon z zaufaną siecią lokalną drukarki. W Ustawieniach otwórz „Połączenie Bambu LAN i Cloud”.
2. Podaj prywatny adres IPv4, numer seryjny i kod LAN. Aplikacja pobierze certyfikat automatycznie. Możesz też wskazać publiczny certyfikat PEM. Zaznacz „Zapamiętaj na tym urządzeniu”, aby zachować profil po udanej subskrypcji MQTT. Porównaj odcisk SHA-256 z zaufanym źródłem przed pierwszym połączeniem. Aplikacja sprawdza certyfikat przy każdej próbie połączenia.
3. Wybierz „Połącz przez LAN”. W Magazynie sprawdź stan, temperatury i AMS. Propozycje RFID wymagają potwierdzenia. W Historii sprawdź rozpoznane zadania i zmiany podajników. Zatwierdzaj zużycie w odpowiednim magazynie, żeby nie rozliczyć zadania ponownie na serwerze.
4. W Ustawieniach wybierz „Rozłącz drukarkę”. Zapisany profil jest szyfrowany kluczem z Android Keystore i nie trafia do kopii JSON. Po restarcie wybierz „Połącz zapisaną drukarkę”. Profil usuniesz przyciskiem „Usuń zapisane połączenie”. Bez zgody na zapis trzeba wprowadzić dane ponownie.

Połączenie korzysta z MQTT przez TLS na porcie 8883, obsługuje jedną drukarkę i zapisuje obserwacje w bazie telefonu. Android może przerwać połączenie w tle. Sprawdź lukę w raportach przed rozliczeniem. Po połączeniu wybierz „Monitoruj w tle”, aby włączyć usługę z powiadomieniem. Na Androidzie 13 i nowszych aplikacja poprosi o dostęp do powiadomień. Usługa używa typu Android `connectedDevice`, który wymaga deklaracji uprawnienia sieciowego `CHANGE_NETWORK_STATE`. Aplikacja nie przełącza sieci. Co 10 sekund odświeża powiadomienie i widżety danymi drukarki LAN bez tytułu zadania. Widżety oznaczone „LAN” lub „Cloud” zastępują odczyt sparowanego serwera. Opcja „Wyłącz monitorowanie w tle” wyłącza usługę i czyści jej odczyty. Użyj odświeżania na widżecie, aby wrócić do danych serwera. Rozłączenie drukarki wyłącza usługę. Po wymuszonym zatrzymaniu procesu ekran główny może zachować ostatnią wartość, dlatego sprawdź czas pomiaru. Testy z symulatorem wymagają potwierdzenia na urządzeniu.

### Sygnał zakończenia w połączeniu bezpośrednim

W Ustawieniach po połączeniu LAN zaznacz **Powiadom o zakończeniu lub przerwaniu druku** i uruchom **Monitoruj w tle**. Opcja jest domyślnie wyłączona. Android ma osobne kanały dla stałego podglądu i dla wyniku zadania. W ustawieniach systemowych kanału **Zakończenie wydruku LAN** wybierz dźwięk. Sprawdź tryb Nie przeszkadzać i głośność powiadomień.

Aplikacja reaguje na FINISH lub FAILED po zaobserwowaniu drukowania albo pauzy z tym samym identyfikatorem zadania. Ostatni sygnał czeka do następnego odświeżenia usługi, zwykle do 10 sekund. Krótkie przejście do stanu bezczynności nie gubi wyniku. Powiadomienie nie zawiera tytułu, identyfikatora ani danych sieciowych. Brak jednoznacznego zadania, utrata raportu, zamknięcie procesu lub wyłączenie monitorowania mogą uniemożliwić sygnał. Opcja dotyczy sesji bezpośredniej telefonu. Sam widżet sparowanego serwera nie włącza alarmów.

## Zapas po wyłączeniu PC

1. Przy parowaniu zezwól na udostępnienie stanu drukarki. Połącz też telefon bezpośrednio z drukarką przez LAN lub z kontem Bambu Cloud. Jeśli wychodzisz z domu i drukarka korzysta z Cloud, wybierz obserwowanie przez Cloud. Włącz monitorowanie w tle i powiadomienia.
2. Przed wyłączeniem komputera sprawdź komunikat „Plan z serwera zapisany na telefonie” przy właściwym podajniku. Telefon w trakcie monitorowania podejmuje do sześciu prób odczytu prognozy w sieci serwera. Pobiera ją dla tej samej drukarki i zadania, jeśli nie ma zmian oczekujących na wysłanie. Nie wysyła kolejki ani nie nadpisuje lokalnego magazynu. Możesz też ręcznie odświeżyć „Magazyn serwera”. Jeżeli plan jeszcze nie dotarł, nie zakładaj, że urządzenie go zna.
3. Po otrzymaniu FINISH telefon może pokazać w powiadomieniu prognozę z PC, np. „A2 ok. 728,13 g wg planu PC”. Aplikacja porównuje drukarkę i zadanie za pomocą kodu ważnego dla tej pary urządzeń. Brak potwierdzenia, inny podajnik, rozpoznane pominięcie obiektu, zmiana szpuli, oczekujące ważenie lub kopia starsza niż siedem dni wykluczają takie potwierdzenie. Jeśli na telefon dotrze sprzeczny plan z Cloud albo z pliku drukarki, V2 wycofa prognozę z PC. Telefon pamięta też zmianę materiału, koloru, znacznika RFID lub pusty aktywny slot w czasie druku. Jeśli w A2 podasz PETG z suszarki i drukarka cały czas zgłasza PLA, aplikacja sama nie wykryje podmiany. Sprawdź wtedy szpulę ręcznie. Przy przerwaniu sprawdź częściowe zużycie.
4. W sekcji „Magazyn serwera” po odświeżeniu bez połączenia z PC przy odpowiedniej szpuli zobaczysz osobno prognozę po zakończeniu i ostatni zapis serwera. Kopia serwera pokazuje datę ostatniego odczytu. Prognoza nie zmienia zapasów na wyłączonym komputerze ani w niezależnej bazie telefonu. Przywróć połączenie z serwerem, rozlicz zadanie w jednym magazynie i odśwież dane na telefonie. Nie ma gwarancji powiadomienia po wymuszonym zatrzymaniu aplikacji lub utracie internetu.
