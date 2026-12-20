LIVE CONTROL DLA vMIX
=====================
Aplikacja tworzy okna transmisji YouTube na podstawie agendy ze strony,
dodaje miniatury i pozwala wystartować / zatrzymać transmisję. vMix nadaje
cały czas na JEDEN stały klucz.

Działa lokalnie na komputerze z vMixem (Windows), w przeglądarce:
http://127.0.0.1:8765


1. INSTALACJA (raz)
-------------------
a) Pobierz LiveControl-windows.zip z wydań programu na GitHub
   (github.com/ValuVision/live-control → Releases) i rozpakuj np. do
   C:\LiveControl. Python NIE jest potrzebny.
b) Uruchom LiveControl.exe. Windows może pokazać „System Windows ochronił
   ten komputer” (program nie ma płatnego podpisu) → „Więcej informacji” →
   „Uruchom mimo to”.
c) Nie umieszczaj programu w „Program Files” – aktualizacje muszą móc
   podmienić jego pliki.
d) Wypróbowanie bez logowania: LiveControl.exe --demo

AKTUALIZACJE
Przy każdym uruchomieniu program sprawdza, czy jest nowsza wersja. Jeśli tak,
pokazuje pasek „Dostępna nowa wersja – Zaktualizuj teraz / Później”.
Aktualizacja trwa kilka sekund, program sam się uruchamia ponownie.
Agenda, okna transmisji, logowania i klucz Google zostają – są trzymane
osobno, w folderze %LOCALAPPDATA%\LiveControl. W trakcie transmisji na żywo
program odradza aktualizację.
Przy pierwszym uruchomieniu wersji .exe dane ze starej wersji (folder
z start.bat) są przenoszone automatycznie, jeśli leżała w C:\LiveControl,
na Pulpicie, w Pobranych lub w Dokumentach.


2. KLUCZ DO API YOUTUBE – plik client_secret.json (raz, ok. 15 min)
-------------------------------------------------------------------
Zaloguj się kontem Google, które zarządza kanałem.
1. https://console.cloud.google.com → wybór projektu u góry → "Nowy projekt",
   nazwa np. "Live Control" → Utwórz.
2. Menu → "Interfejsy API i usługi" → "Biblioteka" → wyszukaj
   "YouTube Data API v3" → Włącz.
3. Menu → "Google Auth Platform" (dawniej "Ekran zgody OAuth") → Rozpocznij:
   nazwa aplikacji, Twój e-mail, Odbiorcy: "Zewnętrzni", e-mail kontaktowy → Utwórz.
4. "Odbiorcy" → "Użytkownicy testowi" → dodaj adresy Gmail, którymi
   będziesz się logować (właściciele kanałów).
5. "Klienci" → "Utwórz klienta" → typ: "Aplikacja komputerowa" → Utwórz →
   "Pobierz JSON". W programie, w zakładce Połączenie, kliknij
   "Wybierz plik JSON…" i wskaż pobrany plik.
   Tego pliku NIKOMU nie wysyłaj.

Uwaga: dopóki projekt ma status "Testowanie", logowanie wygasa po 7 dniach
– aplikacja poprosi wtedy o ponowne zalogowanie (jedno kliknięcie).
Aby tego uniknąć: "Odbiorcy" → "Opublikuj aplikację". Przy logowaniu pojawi
się ekran "Google nie zweryfikował tej aplikacji" → "Zaawansowane" →
"Przejdź do Live Control" (to Twoja własna aplikacja).


3. URUCHOMIENIE
---------------
Dwuklik: LiveControl.exe. Czarne okno musi być otwarte, dopóki pracujesz
(zamknięcie go wyłącza program). Aplikacja otworzy się
w przeglądarce.

Zakładka 1. Połączenie
 - "Dodaj / zaloguj kanał" → logowanie Google. Jeśli kanał jest na KONCIE
   MARKI, wybierz je na ekranie wyboru kanału. Można dodać kilka kanałów
   i przełączać je w prawym górnym rogu.
 - "Utwórz nowy stały klucz" (albo wybierz istniejący) → skopiuj URL i klucz
   do vMix: Settings → Stream → Destination: Custom RTMP Server → Save.

Zakładka 2. Agenda
 - "Odśwież agendę ze strony". Za pierwszym razem aplikacja otwiera stronę
   w niewidocznej przeglądarce i sama znajduje dane agendy (do minuty).
 - Sprawdź listę: nowe / zmienione / usunięte ze strony punkty są oznaczone.
   Odznacz punkty, których nie transmitujesz, popraw tytuły i godziny.
 - Zaznacz "Sprawdziłem – agenda jest aktualna" → "Zatwierdź agendę".
 - "Utwórz / zaktualizuj okna" – tworzy transmisje na YouTube, podpina je
   pod stały klucz i wysyła miniatury. Po kolejnym odświeżeniu agendy ten sam
   przycisk zaktualizuje zmienione godziny i tytuły.
 - Punkty, które zniknęły ze strony, NIE są usuwane z YouTube bez Twojej
   decyzji (link "usuń okno").

Zakładka 3. Sterowanie
 - Wybierz transmisję → "Uruchom podgląd". W vMix musi być włączony Stream.
 - Gdy YouTube odbierze sygnał, pojawi się podgląd i ODBLOKUJE SIĘ START.
   Jakość (Dobra / OK / Zła) i uwagi YouTube są tylko informacją – nie
   blokują startu ani zatrzymania.
 - START → transmisja na żywo. STOP → koniec (nie da się jej wznowić).
 - Następną transmisję: zatrzymaj bieżącą, wybierz kolejną, uruchom podgląd,
   START. vMix nadaje cały czas na ten sam klucz.


4. MINIATURY
------------
Folder Dokumenty\Live Control\grafiki (można zmienić w ustawieniach):
 - Bez grafik aplikacja generuje miniaturę z datą, godziną, tytułem i salą.
 - Plik  szablon.jpg  (1280×720) = tło, na które nakładany jest tytuł.
 - Własna grafika dla punktu: nazwa zaczynająca się od numeru punktu
   (01_otwarcie.jpg, 02_panel.png…) albo zawierająca tytuł – dopasuje się sama;
   można też wybrać plik ręcznie w tabeli agendy.
 - Aplikacja sama skaluje do 1280×720 i kompresuje poniżej 2 MB.


5. LIMIT API YOUTUBE
--------------------
Dzienny limit to 10 000 jednostek. Utworzenie okna z miniaturą ≈ 150,
jedno sprawdzenie podglądu ≈ 2. Przy dużej agendzie twórz okna dzień
wcześniej. Większy limit (bezpłatnie): Google Cloud → YouTube Data API v3 →
Limity → wniosek o zwiększenie.


6. GDY COŚ NIE DZIAŁA
---------------------
 - Agenda się nie wczytuje / pola są źle odczytane: wyślij plik
   agenda_surowe.json (folder %LOCALAPPDATA%\LiveControl) – dopasuję odczyt.
 - "Logowanie wygasło": zakładka Połączenie → dodaj kanał ponownie.
 - Podgląd się nie pojawia: sprawdź, czy vMix nadaje (Stream włączony)
   na URL i klucz z zakładki Połączenie.
 - Dane: %LOCALAPPDATA%\LiveControl – stan.json (agenda i okna), konta\
   (logowania kanałów), client_secret.json. Folder konta\ i client_secret.json
   dają dostęp do kanałów – nie udostępniaj ich.
 - Agenda czytana jest przez Microsoft Edge (jest w każdym Windowsie).
