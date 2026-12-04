"""Synthetic HTML modelled on Météociel pages."""


PICTOS = {"Ciel clair": "soleil", "Mitigé": "mitige", "Peu nuageux": "peu_nuageux",
          "Couvert": "nuageux"}


def _picto(desc):
    stem = PICTOS.get(desc, "autre")
    if desc.startswith("NOALT:"):
        return f'<img src="https://static.meteociel.fr/prevision/test/picto/{desc[6:]}.gif">'
    return (f'<img src="https://static.meteociel.fr/prevision/test/picto/{stem}.gif" '
            f'alt="{desc}" title="{desc}">')


def _row(date_cell, hour, temp, feel, bearing, wind, gust, rain, hum, pres, desc):
    date_td = f'<td rowspan="4" align="center">{date_cell}</td>' if date_cell else ""
    return (
        f"<tr>{date_td}<td>{hour}</td><td>{temp}&nbsp;°C</td><td>{feel}</td>"
        f'<td><img src="/v.gif" alt="Sud-Sud-Ouest : {bearing} °"></td>'
        f"<td>{wind}</td><td>{gust}</td><td>{rain}</td><td>{hum} %</td>"
        f'<td>{pres} hPa</td><td>{_picto(desc)}</td></tr>'
    )


def forecast_page(days):
    """days = [(label, [(hour, temp, rain, desc), ...]), ...]"""
    rows = []
    for label, hours in days:
        for i, (hour, temp, rain, desc) in enumerate(hours):
            rows.append(
                _row(label if i == 0 else None, hour, temp, temp - 1, 206, 10, 25,
                     rain, 80, 1015, desc)
            )
    return (
        "<html><body><table><tr><td>menu</td></tr></table>"
        '<table style="border-collapse: collapse;" border="1" cellpadding="2" '
        'cellspacing="0" bordercolor="#a0a0b0">'
        "<tr><td>Jour</td><td>Heure</td><td>Temp.</td><td>Temp. ressen.</td>"
        '<td colspan="3">Vent km/h</td><td>Pluie</td><td>Humidité</td>'
        "<td>Pression</td><td>Temps</td></tr>"
        "<tr><td>dir.</td><td>moy.</td><td>raf.</td></tr>"
        + "".join(rows)
        + "</table></body></html>"
    )


REDIRECT_PAGE = (
    "<html><script lang=javascript>location.href='/previsions/10979/toulouse.htm'"
    "</script></html>"
)

LIST_PAGE = (
    '<html><table border="0" width="300px"><tr><td><ul>'
    '<li> <a href="/previsions/12345/saint_martin.htm">Saint-Martin&nbsp;(&nbsp;06000&nbsp;)'
    " </a>  </li>"
    '<li> <a href="/previsions/23456/saint_martin.htm">Saint-Martin&nbsp;(&nbsp;65000&nbsp;)'
    " </a>  </li>"
    "</ul></td></tr></table></html>"
)
