# Änderungen

## 0.2.3

- Versionshinweise erscheinen jetzt im Update-Dialog von Home Assistant.
- Versionsnummern ohne „v“ (0.2.3 statt v0.2.3).

## 0.2.2

- Logo auch rechts oben auf der Integrationsseite.

## 0.2.1

- Parkster-Logo als Symbol der Integration.

## 0.2.0

- An die echte Parkster-Antwort angepasst: gespeicherte Zonen heißen dort „favorites“.
- Neuer Sensor „Favorisierte Zonen“ mit Zonencode und Stadt.
- Neuer Diagnose-Sensor „Konto gesperrt“.
- „Parken starten“ findet Favoriten direkt über den Zonencode.
- Zahlungskonto wählbar über Typ: `private` oder `at_work`; Standard ist privat.

## 0.1.0

- Erste Version: Sensoren für Parkvorgang, Zone, Fahrzeug, Kosten, Restzeit, Langzeitparken und Fahrzeuge.
- Anmeldung mit E-Mail oder Telefonnummer und Passwort.
- Aktionen: Parken starten, verlängern, beenden, Kosten schätzen.
- Abfrage nur alle 15 Minuten und kurz nach Parkende; Restzeit zählt lokal.
