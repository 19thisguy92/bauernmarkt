# bauernmarkt
Bauernmarkt Menü auslesen

Der Workflow fragt die Marktseite freitags ab. Bei vorübergehenden HTTP- und
Netzwerkfehlern versucht er es bis zu zweimal erneut. Wenn kein neues Menü
bestätigt werden kann, bleibt das zuletzt gespeicherte Menü mit Datum erhalten;
der Lauf notiert eine Warnung und speichert den letzten Prüfzeitpunkt.

`valid_on` ist der einzige Gültigkeitstag (ISO-Datum in Europe/Vienna). Beim
Lesen muss dieses Feld mit dem gewünschten Freitag verglichen werden. Das alte
Feld `current` entfällt, weil es in einer statisch gespeicherten Datei nach
Mitternacht irreführend wird. `updated` ist die letzte bestätigte Übernahme;
`checked_at` der letzte Versuch. `status: unconfirmed` bedeutet, dass der Abruf kein
verwertbares Ergebnis geliefert hat; bei `past_menu` zeigte die Website nur
ein bereits abgelaufenes Menü. Der Parser unterstützt beide Slider-Formate.

Tests: `python -m unittest -v test_menu`.
